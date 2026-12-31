"""
Find the modules of webpack and rspack bundles.

Both bundlers keep modules in an object literal from module id to a factory
function `(module, exports, require)`. The object turns up in three places:

* a chunk for Node: `exports.ids=[601],exports.modules={...}`;
* a chunk for the web: `(self.webpackChunkx=...||[]).push([[ids],{...}])`;
* the runtime of an entry: `var n={71645(e,t,r){...},...}`;
* an ES module chunk of rspack: `export const __webpack_modules__={Liys:(function(e,t){...})}`.

An entry is a key followed by a method (`id(e,t,r){`), a function
(`id:function(e,t,r){`) or an arrow (`id:(e,t,r)=>{`, `id:e=>{`), and the
function or arrow may sit in parentheses. Ids are numbers in production
builds and paths in development builds. Identifier keys, such as the short
hashes rspack uses, are only accepted where the code names the object as the
module map, because elsewhere they would match ordinary objects.
"""

import re

from .errors import ArchiveError
from .scanner import match_bracket, skip_comment, skip_string

PARAMETERS = r'[\w$]*(?:\s*,\s*[\w$]+){0,2}'
KEY = r'(?:\d+|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\')'
NAMED_KEY = r'(?:\d+|[A-Za-z_$][\w$]*|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\')'
FORM = (
    r'(?:\(\s*' + PARAMETERS + r'\s*\)\s*\{'
    r'|:\s*(\(\s*)?(?:function\b\s*[\w$]*\s*\(\s*' + PARAMETERS + r'\s*\)'
    r'|\(\s*' + PARAMETERS + r'\s*\)\s*=>'
    r'|[\w$]+\s*=>)\s*\{)'
)
ENTRY = re.compile(r'\s*(' + KEY + r')\s*(' + FORM + r')')
NAMED_ENTRY = re.compile(r'\s*(' + NAMED_KEY + r')\s*(' + FORM + r')')
NAMED_PREFIX = re.compile(r'^(?:exports\.modules|\.push|(?:export\s+(?:const|let|var)\s+)?__webpack_modules__)')
MAP_START = re.compile(
    r'(exports\.modules\s*=\s*|\.push\(\s*\[\s*\[[^\]]*\]\s*,\s*'
    r'|(?:export\s+(?:const|let|var)\s+)?__webpack_modules__\s*=\s*|[\w$]+\s*=\s*)\{'
    r'(?=' + ENTRY.pattern + r'|' + NAMED_ENTRY.pattern + r')'
)
PARAMETER_LIST = re.compile(r'\(\s*(' + PARAMETERS + r')\s*\)|([\w$]+)\s*=>')
LOOSE_MINIMUM = 3
CHUNK_IDS = re.compile(r'(?:exports\.ids|__rspack_esm_ids)\s*=\s*\[([^\]]*)\]|\.push\(\s*\[\s*\[([^\]]*)\]')


class Module(object):
    """
    One module factory of a bundle.
    """

    def __init__(self, key, parameters, start, body_start, body_end, end):
        """
        Hold where a module sits in its chunk.

        Args:
            key (str): Module id, without quotes.
            parameters (list): Names of the factory's parameters.
            start (int): Index of the entry's key.
            body_start (int): Index of the body's `{`.
            body_end (int): Index after the body's `}`.
            end (int): Index after the entry.
        """
        self.key = key
        self.parameters = parameters
        self.start = start
        self.body_start = body_start
        self.body_end = body_end
        self.end = end


class ModuleMap(object):
    """
    One object literal of module factories.
    """

    def __init__(self, start, end, modules, form):
        """
        Hold a map.

        Args:
            start (int): Index of the `{`.
            end (int): Index after the `}`.
            modules (list): The modules in order.
            form (str): `node chunk`, `web chunk`, `module chunk` or `runtime`.
        """
        self.start = start
        self.end = end
        self.modules = modules
        self.form = form


def unquote(key):
    """
    Module id of a key.

    Args:
        key (str): Key text, a number or a quoted string.

    Returns:
        str: The id.
    """
    if key[:1] in '"\'':
        return key[1:-1].replace('\\/', '/')
    return key


def skip_space(text, index):
    """
    Index of the next character that is neither space nor comment.

    Args:
        text (str): Source text.
        index (int): Where to start.

    Returns:
        int: The index.
    """
    end = len(text)
    while index < end:
        character = text[index]
        if character in ' \t\r\n':
            index += 1
            continue
        if character == '/':
            after = skip_comment(text, index)
            if after is not None:
                index = after
                continue
        break
    return index


def read_map(text, start, named=False):
    """
    Read the module entries of an object literal.

    Args:
        text (str): Source text.
        start (int): Index of the `{`.
        named (bool): Whether identifier keys are accepted, for objects the code names as the module map.

    Returns:
        tuple: (list of Module, index after the `}`), or None when an entry is not a module factory.
    """
    pattern = NAMED_ENTRY if named else ENTRY
    modules = []
    index = start + 1
    while True:
        index = skip_space(text, index)
        if index >= len(text):
            return None
        if text[index] == '}':
            return modules, index + 1
        entry = pattern.match(text, index)
        if entry is None:
            return None
        key_start = entry.start(1)
        form = entry.group(2)
        body_start = entry.end() - 1
        listed = PARAMETER_LIST.search(form[1:] if form.startswith(':') else form)
        names = listed.group(1) if listed and listed.group(1) is not None else (listed.group(2) if listed else '')
        parameters = [name.strip() for name in names.split(',') if name.strip()]
        body_end = match_bracket(text, body_start)
        after = skip_space(text, body_end)
        if entry.group(3) is not None:
            if after >= len(text) or text[after] != ')':
                return None
            after = skip_space(text, after + 1)
        if after < len(text) and text[after] == ',':
            after += 1
        modules.append(Module(unquote(entry.group(1)), parameters, key_start, body_start, body_end, after))
        index = after


def form_of(prefix):
    """
    Name the place a map was found in.

    Args:
        prefix (str): Text matched before the `{`.

    Returns:
        str: `node chunk`, `web chunk`, `module chunk` or `runtime`.
    """
    if prefix.startswith('exports.modules'):
        return 'node chunk'
    if prefix.startswith('.push'):
        return 'web chunk'
    if '__webpack_modules__' in prefix:
        return 'module chunk'
    return 'runtime'


def find_module_maps(text):
    """
    Find every module map of a bundle.

    Args:
        text (str): Source text of one chunk.

    Returns:
        list: ModuleMap objects in order. Maps inside other maps are not listed.
    """
    maps = []
    index = 0
    while True:
        found = MAP_START.search(text, index)
        if found is None:
            return maps
        start = found.end() - 1
        try:
            read = read_map(text, start, NAMED_PREFIX.match(found.group(1)) is not None)
        except ArchiveError:
            read = None
        form = form_of(found.group(1))
        if read is None or not read[0] or (form == 'runtime' and len(read[0]) < LOOSE_MINIMUM):
            index = found.end()
            continue
        modules, end = read
        maps.append(ModuleMap(start, end, modules, form))
        index = end


def chunk_ids(text):
    """
    Chunk ids a chunk declares.

    Args:
        text (str): Source text of one chunk.

    Returns:
        list: The ids as strings, empty for an entry or a file that declares none.
    """
    found = CHUNK_IDS.search(text)
    if found is None:
        return []
    listed = found.group(1) if found.group(1) is not None else found.group(2)
    return [unquote(part.strip()) for part in listed.split(',') if part.strip()]


def is_string_start(text, index):
    """
    Whether a quote at an index opens a string, for callers that scan keys.

    Args:
        text (str): Source text.
        index (int): Index of the character.

    Returns:
        bool: True for a quote that a string can be skipped from.
    """
    try:
        skip_string(text, index)
    except (ArchiveError, IndexError):
        return False
    return True
