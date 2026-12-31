"""
Static unpacking of Dean Edwards' packer.

Packed code is `eval(function(p,a,c,k,e,d){...}('payload',62,120,'w0|w1|...'.split('|'),0,{}))`.
The function replaces every word of the payload by the dictionary entry its
base-`a` value names. The same is done here without running the function.
"""

import re

ALPHABET = '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'
WORD = re.compile(r'\b\w+\b', re.ASCII)
PACKER_PARAMS = (('p', 'a', 'c', 'k', 'e', 'd'), ('p', 'a', 'c', 'k', 'e', 'r'))
DEFAULT_RADIX = 62


def unbase(word, radix):
    """
    Value of a word written in the packer's base.

    Args:
        word (str): The word.
        radix (int): The base, at most 62.

    Returns:
        int: The value, or None when the word has a digit outside the base.
    """
    value = 0
    for character in word:
        digit = ALPHABET.find(character)
        if digit < 0 or digit >= radix:
            return None
        value = value * radix + digit
    return value


def unpack(payload, radix, count, words):
    """
    Undo the packer's word substitution.

    Args:
        payload (str): The packed source.
        radix (int): The base words are written in.
        count (int): Number of dictionary entries.
        words (list): The dictionary.

    Returns:
        str: The unpacked source, or None when the dictionary does not fit.
    """
    if radix < 2 or radix > len(ALPHABET) or len(words) < count:
        return None

    def replace(found):
        """
        Dictionary entry for one word.

        Args:
            found (Match): The word.

        Returns:
            str: Its entry, or the word itself.
        """
        word = found.group(0)
        index = unbase(word, radix)
        if index is None or index >= len(words) or not words[index]:
            return word
        return words[index]

    return WORD.sub(replace, payload)


def is_packer(function):
    """
    Whether a function expression is the packer's unpacking function.

    Args:
        function (dict): The callee node.

    Returns:
        bool: True for `function(p,a,c,k,e,d)` or `function(p,a,c,k,e,r)`.
    """
    if function['type'] != 'FunctionExpression':
        return False
    names = tuple(param['name'] for param in function['params'] if param['type'] == 'Identifier')
    return names in PACKER_PARAMS and len(function['params']) == 6


def packed_source(node, constants):
    """
    The source a packer call produces.

    Args:
        node (dict): The CallExpression of the packer function.
        constants (Constants): Constant evaluator.

    Returns:
        str: The unpacked source, or None when the call is not a packer call.
    """
    if node['type'] != 'CallExpression' or not is_packer(node['callee']) or len(node['arguments']) < 4:
        return None
    payload_node, radix_node, count_node, words_node = node['arguments'][:4]
    payload = constants.string(payload_node)
    if payload is None:
        return None
    if radix_node['type'] == 'ArrayExpression' and not radix_node['elements']:
        radix = DEFAULT_RADIX
    else:
        known, radix = constants.value(radix_node)
        if not known or not isinstance(radix, int):
            return None
    known, count = constants.value(count_node)
    if not known or not isinstance(count, int):
        return None
    words = split_words(words_node, constants)
    if words is None:
        return None
    return unpack(payload, radix, count, words)


def split_words(node, constants):
    """
    The dictionary of a packer call: `'a|b|c'.split('|')`.

    Args:
        node (dict): The fourth argument.
        constants (Constants): Constant evaluator.

    Returns:
        list: The words, or None.
    """
    if node['type'] != 'CallExpression' or node['callee']['type'] != 'MemberExpression':
        return None
    callee = node['callee']
    if callee['computed'] or callee['property']['name'] != 'split' or len(node['arguments']) != 1:
        return None
    separator = constants.string(node['arguments'][0])
    text = constants.string(callee['object'])
    if not separator or text is None:
        return None
    return text.split(separator)

