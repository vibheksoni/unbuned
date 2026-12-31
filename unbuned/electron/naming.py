"""
Name bundled modules from evidence in their own code.

A module of a production bundle keeps no file name, so a name is only given
when the code itself says something. In order of trust: a licence banner, a
fingerprint of a known package, a class or error name it sets, a logger or
channel name, exported names long enough not to be minified, the message ids
of its translated strings (whose first part also groups modules into a
feature folder), and finally a key-like string that no other module of the
bundle uses. Each guess comes with the text that supports it, and a module
with no evidence keeps its id.
"""

import collections
import re

BANNER = re.compile(r'/\*[*!]\s*(?:@license\s+)?(@?[A-Za-z][\w.-]*(?:/[\w.-]+)?)\s+v?(\d+\.\d+[\w.-]*)')
LICENSE_NAME = re.compile(r'@license\s+(@?[A-Za-z][\w.-]*(?:/[\w.-]+)?)')
SET_NAME = re.compile(r'\b(?:this\.name|\.displayName)\s*=\s*"([A-Za-z][\w$]{2,60})"')
CLASS_NAME = re.compile(r'\bname\s*:\s*"([A-Z][A-Za-z0-9]{3,60}(?:Error|Exception))"')
LOGGER_NAME = re.compile(
    r'\b(?:createLogger|getLogger|createScopedLogger|scopedLogger|makeLogger|useLogger|debugLogger)\(\s*["\']([\w:./ -]{3,60})["\']'
)
CHANNEL_NAME = re.compile(r'\b(?:ipcMain|ipcRenderer)\.(?:handle|on|once|invoke|send)\(\s*["\']([\w:./-]{3,60})["\']')
EVENT_NAME = re.compile(r'\b(?:track|trackEvent|logEvent|emitEvent|sendEvent|recordEvent)\(\s*["\']([a-z][\w:.-]{3,60})["\']')
EXPORTS = re.compile(r'\b[\w$]+\.d\(\s*[\w$]+\s*,\s*\{([^{}]{0,4000})\}')
EXPORT_NAME = re.compile(r'(?:^|,)\s*([A-Za-z_$][\w$]*)\s*:\s*(?:\(\)\s*=>|function)')
MINIFIED_NAME = re.compile(r'^[A-Za-z_$][\w$]?$')
SLUG_SPLIT = re.compile(r'[^A-Za-z0-9]+')
CAMEL_SPLIT = re.compile(r'(?<=[a-z0-9])(?=[A-Z])')
MESSAGE_ID = re.compile(r'\bid:\s*"([A-Za-z][\w-]*)\.([\w-]+)(?:\.[\w.-]+)?"')
KEY_STRING = re.compile(r'"([a-z][a-z0-9]*(?:(?:[-_:./][a-z0-9]+)|(?:[A-Z][a-z0-9]+)){1,6})"')
ASSET = re.compile(r'(?:^|/)[\w-]+\.(svg|png|jpe?g|gif|webp|woff2?|ttf|mp3|wav|wasm)$')
SAFE_ID = re.compile(r'[\w$-]{1,64}')
SHORT_PART = 2
SLUG_LIMIT = 48
EXPORT_LIMIT = 3

FINGERPRINTS = (
    ('react-dom', 'https://reactjs.org/docs/error-decoder.html'),
    ('react-dom', 'https://react.dev/errors/'),
    ('lodash', '__lodash_hash_undefined__'),
    ('sentry', '__SENTRY__'),
    ('rxjs', 'object unsubscribed'),
    ('immer', '[Immer] '),
    ('katex', 'KaTeX parse error'),
    ('yjs', 'Yjs was already imported'),
    ('ws', 'WebSocket was closed before the connection was established'),
)

Evidence = collections.namedtuple('Evidence', ['kind', 'name', 'proof'])


def slug(text):
    """
    Turn a name into a lowercase file name part.

    Args:
        text (str): The name.

    Returns:
        str: Lowercase words joined by hyphens, at most `SLUG_LIMIT` characters, or an empty string.
    """
    spaced = CAMEL_SPLIT.sub('-', text.lstrip('@'))
    words = [word.lower() for word in SLUG_SPLIT.split(spaced) if word]
    return '-'.join(words)[:SLUG_LIMIT].strip('-')


def library_of(body):
    """
    The package a module belongs to, from a banner or a fingerprint.

    A `node_modules/<name>/` path in the code is not used: application code
    names such paths too, when it resolves or ignores them.

    Args:
        body (str): Source text of the module.

    Returns:
        Evidence: The package, or None.
    """
    banner = BANNER.search(body)
    if banner:
        return Evidence('library', banner.group(1), banner.group(0)[:80])
    named = LICENSE_NAME.search(body)
    if named:
        return Evidence('library', named.group(1), named.group(0)[:80])
    for name, mark in FINGERPRINTS:
        if mark in body:
            return Evidence('library', name, mark)
    return None


def exported_names(body):
    """
    Export names a module defines that a minifier left readable.

    Args:
        body (str): Source text of the module.

    Returns:
        list: The names, in the order they are defined.
    """
    names = []
    for block in EXPORTS.finditer(body):
        for found in EXPORT_NAME.finditer(block.group(1)):
            name = found.group(1)
            if not MINIFIED_NAME.match(name) and name not in names:
                names.append(name)
    return names


def first_match(pattern, body):
    """
    Most frequent capture of a pattern, the first one on ties.

    Args:
        pattern (Pattern): Compiled pattern with one group.
        body (str): Source text.

    Returns:
        tuple: (name, proof text), or None.
    """
    counts = collections.Counter()
    proof = {}
    for found in pattern.finditer(body):
        name = found.group(1)
        counts[name] += 1
        proof.setdefault(name, found.group(0)[:80])
    if not counts:
        return None
    best = max(counts, key=lambda name: (counts[name], -list(proof).index(name)))
    return best, proof[best]


def evidence_of(body):
    """
    The best evidence for a module's name.

    Args:
        body (str): Source text of the module.

    Returns:
        Evidence: The evidence, or None when the code says nothing.
    """
    library = library_of(body)
    if library is not None:
        return library
    for kind, pattern in (('class', SET_NAME), ('error', CLASS_NAME), ('logger', LOGGER_NAME),
                          ('channel', CHANNEL_NAME), ('event', EVENT_NAME)):
        found = first_match(pattern, body)
        if found is not None:
            return Evidence(kind, found[0], found[1])
    names = exported_names(body)
    if names:
        return Evidence('exports', '-'.join(names[:EXPORT_LIMIT]), 'exports ' + ', '.join(names[:EXPORT_LIMIT]))
    return None


def message_ids_of(body):
    """
    Feature and name from the message ids of a module's translated strings.

    Args:
        body (str): Source text of the module.

    Returns:
        Evidence: Evidence whose name is `feature.part`, or None.
    """
    found = MESSAGE_ID.findall(body)
    if not found:
        return None
    feature = collections.Counter(prefix for prefix, _ in found).most_common(1)[0][0]
    part = collections.Counter(rest for prefix, rest in found if prefix == feature).most_common(1)[0][0]
    example = next('{}.{}'.format(prefix, rest) for prefix, rest in found if prefix == feature and rest == part)
    return Evidence('messages', '{}.{}'.format(feature, part), 'message id ' + example)


def key_strings(body):
    """
    Key-like strings of a module: names of several words in camel, kebab or snake case, and asset paths.

    Args:
        body (str): Source text of the module.

    Returns:
        set: The strings.
    """
    return set(KEY_STRING.findall(body))


def readable_key(text):
    """
    Whether a key-like string reads as words rather than a hash.

    Args:
        text (str): The string.

    Returns:
        bool: False when a part mixes letters and digits or more than one part is very short.
    """
    parts = [part for part in SLUG_SPLIT.split(CAMEL_SPLIT.sub('-', text)) if part]
    if any(not part.isalpha() and not part.isdigit() for part in parts):
        return False
    return sum(1 for part in parts if len(part) <= SHORT_PART) <= 1


class Namer(object):
    """
    Names the modules of one bundle, using what sets each apart from the others.
    """

    def __init__(self, bodies):
        """
        Count in how many modules each key-like string occurs.

        Args:
            bodies (dict): Module id to source text.
        """
        self.strings = {key: key_strings(body) for key, body in bodies.items()}
        self.frequency = collections.Counter()
        for strings in self.strings.values():
            self.frequency.update(strings)

    def evidence(self, key, body):
        """
        The best evidence for one module's name.

        Args:
            key (str): Module id.
            body (str): Source text of the module.

        Returns:
            Evidence: The evidence, or None.
        """
        found = evidence_of(body) or message_ids_of(body)
        if found is not None:
            return found
        unique = [text for text in self.strings.get(key, ()) if self.frequency[text] == 1]
        if not unique:
            return None
        assets = [text for text in unique if ASSET.search(text)]
        if assets:
            asset = min(assets)
            return Evidence('asset', ASSET.search(asset).group(1) + '-asset', 'string "{}"'.format(asset))
        names = [text for text in unique if '/' not in text and '.' not in text and readable_key(text)]
        if not names:
            return None
        best = max(names, key=lambda text: (len(SLUG_SPLIT.split(CAMEL_SPLIT.sub('-', text))), len(text), text))
        return Evidence('string', best, 'string "{}" used by no other module'.format(best))


def module_path(key, evidence):
    """
    Relative file path of a module inside its chunk folder.

    Libraries go under `vendor/<package>/`, modules with translated strings
    under `modules/<feature>/`, other named modules under `modules/` and
    modules without evidence under `modules/unnamed/`. The id always ends the
    file name, so every file still maps back to its module.

    Args:
        key (str): Module id.
        evidence (Evidence|None): What names it.

    Returns:
        str: The path, with forward slashes.
    """
    ident = key if SAFE_ID.fullmatch(key) else (slug(key) or 'module')
    if evidence is None:
        return 'modules/unnamed/{}.js'.format(ident)
    name = slug(evidence.name)
    if not name:
        return 'modules/unnamed/{}.js'.format(ident)
    if evidence.kind == 'library':
        return 'vendor/{}/{}.js'.format(name, ident)
    if evidence.kind == 'messages':
        feature, part = evidence.name.split('.', 1)
        return 'modules/{}/{}-{}.js'.format(slug(feature) or 'messages', slug(part) or 'module', ident)
    return 'modules/{}-{}.js'.format(name, ident)
