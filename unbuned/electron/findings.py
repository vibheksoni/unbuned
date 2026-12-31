"""
Report what readable output says about an app: prompts, feature flags and URLs.

The report is built from the formatted files that were written, so every
finding points at a file and line a reader can open. Nothing is guessed: a
prompt is a string literal that reads as instructions to a model, a feature
flag is the literal name passed to a known flag call, and a URL is any
absolute http, https, ws or wss address in the text.
"""

import collections
import json
import os
import re

from .scanner import string_literals

URL = re.compile(r'\b(?:https?|wss?)://[^\s"\'`<>\\()\[\]{}|^]+')
URL_TRAIL = '.,;:!?*$'
TEMPLATE_HOLE = '${'
FLAG_CALL = re.compile(
    r'\b(checkGate|getFeatureGate|getGate|useGate|useFeatureGate|getExperiment|useExperiment|getLayer|useLayer'
    r'|getDynamicConfig|useDynamicConfig|getDefaultFeatureOverride|isFeatureEnabled|useFeatureFlag|getFeatureFlag'
    r'|isFeatureFlagEnabled|getFlag|useFlag)\)?\(\s*["\'`]([^"\'`\n]{1,120})["\'`]')
PROMPT_OPENING = re.compile(r'^\s*(?:#+\s*\w|<\w[\w-]*>\s*)?(?:You are|You\'re|Your (?:task|job|role|goal) is|Act as)\b')
PROMPT_MARKER = re.compile(
    r'\b(?:You are|You must|You should|You will|You can|Do not|Don\'t|Never|Always|Respond|Reply|Return only'
    r'|instructions?|assistant|the user|tool calls?|system prompt|Output only)\b')
NOT_PROMPT = re.compile(r'Permission is hereby granted|THE SOFTWARE IS PROVIDED|Licensed under|Copyright \(c\)', re.I)
WORD = re.compile(r'[A-Za-z]{2,}')
PROMPT_MINIMUM = 120
PROMPT_WORDS = 20
PROMPT_MARKERS = 3
PREVIEW = 160
LOCATIONS_KEPT = 20
SCRIPT_EXTENSIONS = ('.js', '.mjs', '.cjs')
REPORT_JSON = 'findings.json'
REPORT_MARKDOWN = 'findings.md'


class LineIndex(object):
    """
    Line numbers for offsets of one text.
    """

    def __init__(self, text):
        """
        Find where each line starts.

        Args:
            text (str): The text.
        """
        self.starts = [0]
        position = text.find('\n')
        while position >= 0:
            self.starts.append(position + 1)
            position = text.find('\n', position + 1)

    def line(self, offset):
        """
        The 1-based line of an offset.

        Args:
            offset (int): Index into the text.

        Returns:
            int: The line number.
        """
        low, high = 0, len(self.starts)
        while low < high:
            middle = (low + high) // 2
            if self.starts[middle] <= offset:
                low = middle + 1
            else:
                high = middle
        return low


def clean_url(url):
    """
    Cut template holes and trailing punctuation off a found URL.

    Args:
        url (str): The match.

    Returns:
        str: The URL, or an empty string when nothing but the scheme is left.
    """
    hole = url.find(TEMPLATE_HOLE)
    if hole >= 0:
        url = url[:hole]
    url = url.rstrip(URL_TRAIL)
    if url.endswith('://'):
        return ''
    return url


def is_prompt(body):
    """
    Whether a string literal's text reads as instructions to a model.

    Args:
        body (str): Text between the quotes.

    Returns:
        bool: True for a prompt.
    """
    if len(body) < PROMPT_MINIMUM or NOT_PROMPT.search(body):
        return False
    if len(WORD.findall(body)) < PROMPT_WORDS:
        return False
    if PROMPT_OPENING.search(body):
        return True
    return len(set(match.lower() for match in PROMPT_MARKER.findall(body))) >= PROMPT_MARKERS


def preview(body):
    """
    One-line preview of a prompt.

    Args:
        body (str): The prompt text.

    Returns:
        str: Its start with white space collapsed.
    """
    text = ' '.join(body.split())
    return text if len(text) <= PREVIEW else text[:PREVIEW - 3] + '...'


def scan_text(text, relative, found):
    """
    Add the findings of one file.

    Args:
        text (str): File contents.
        relative (str): Path shown in the report.
        found (dict): Report being built, with `prompts`, `flags` and `urls`.
    """
    lines = LineIndex(text)
    for start, end in string_literals(text):
        body = text[start + 1:end - 1]
        if is_prompt(body):
            found['prompts'].append({'file': relative, 'line': lines.line(start), 'length': len(body),
                                     'preview': preview(body), 'text': body})
    for match in FLAG_CALL.finditer(text):
        found['flags'][(match.group(1), match.group(2))].append([relative, lines.line(match.start())])
    for match in URL.finditer(text):
        url = clean_url(match.group(0))
        if url:
            found['urls'][url].append([relative, lines.line(match.start())])


def script_files(root):
    """
    Formatted scripts under an output folder, in a stable order.

    Args:
        root (str): The folder.

    Yields:
        str: Absolute paths.
    """
    for folder, folders, files in os.walk(root):
        folders.sort()
        for name in sorted(files):
            if name.lower().endswith(SCRIPT_EXTENSIONS):
                yield os.path.join(folder, name)


def collect_findings(root):
    """
    Scan every formatted script under a folder.

    Args:
        root (str): Output folder of one archive.

    Returns:
        dict: `prompts` (list), `flags` and `urls` (lists of grouped locations), and `files` scanned.
    """
    found = {'prompts': [], 'flags': collections.defaultdict(list), 'urls': collections.defaultdict(list)}
    files = 0
    for path in script_files(root):
        with open(path, 'r', encoding='utf-8', errors='replace') as handle:
            text = handle.read()
        scan_text(text, os.path.relpath(path, root).replace(os.sep, '/'), found)
        files += 1
    flags = [{'call': call, 'name': name, 'count': len(places), 'locations': places[:LOCATIONS_KEPT]}
             for (call, name), places in sorted(found['flags'].items(), key=lambda item: (item[0][1], item[0][0]))]
    urls = [{'url': url, 'count': len(places), 'locations': places[:LOCATIONS_KEPT]}
            for url, places in sorted(found['urls'].items())]
    return {'files': files, 'prompts': found['prompts'], 'flags': flags, 'urls': urls}


def markdown_report(title, report):
    """
    Lay a report out as Markdown.

    Args:
        title (str): Heading of the report.
        report (dict): Result of `collect_findings`.

    Returns:
        str: The Markdown text.
    """
    out = ['# Findings: {}'.format(title), '',
           '{} scripts scanned: {} prompts, {} feature flags, {} distinct URLs.'.format(
               report['files'], len(report['prompts']), len(report['flags']), len(report['urls'])), '',
           'Full texts and every location are in `{}`.'.format(REPORT_JSON), '', '## Prompts', '']
    for prompt in report['prompts']:
        out.append('- `{}:{}` ({} chars): {}'.format(prompt['file'], prompt['line'], prompt['length'],
                                                    prompt['preview'].replace('`', "'")))
    out += ['', '## Feature flags', '', '| Flag | Call | Uses | First location |', '|---|---|---|---|']
    for flag in report['flags']:
        first = flag['locations'][0]
        out.append('| `{}` | {} | {} | `{}:{}` |'.format(flag['name'].replace('|', '\\|'), flag['call'], flag['count'],
                                                          first[0], first[1]))
    hosts = collections.defaultdict(list)
    for entry in report['urls']:
        hosts[entry['url'].split('/')[2]].append(entry)
    out += ['', '## URLs', '']
    for host in sorted(hosts, key=lambda name: (-sum(entry['count'] for entry in hosts[name]), name)):
        out.append('### {}'.format(host))
        out.append('')
        for entry in hosts[host]:
            first = entry['locations'][0]
            out.append('- {} ({}x, `{}:{}`)'.format(entry['url'], entry['count'], first[0], first[1]))
        out.append('')
    return '\n'.join(out).rstrip() + '\n'


def write_findings(root, title=None):
    """
    Scan an archive's output folder and write `findings.json` and `findings.md` into it.

    Args:
        root (str): Output folder of one archive.
        title (str|None): Heading of the Markdown report, the folder name when None.

    Returns:
        dict: The report.
    """
    report = collect_findings(root)
    with open(os.path.join(root, REPORT_JSON), 'w', encoding='utf-8', newline='\n') as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
        handle.write('\n')
    with open(os.path.join(root, REPORT_MARKDOWN), 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(markdown_report(title or os.path.basename(root), report))
    return report
