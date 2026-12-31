"""
Name tables and arrangement helpers for the Advanced SIMD decoders.

Integer three-same operations are keyed by the U bit and the opcode field. The
logical operations are selected by the size field, and the floating point ones by
the opcode together with the a bit (bit 23) and the U bit.
"""

ARRANGEMENTS = (('8b', '4h', '2s', '1d'), ('16b', '8h', '4s', '2d'))
ELEMENT_LETTERS = ('b', 'h', 's', 'd')
LONG_ARRANGEMENTS = {'8b': '4h', '16b': '8h', '4h': '2s', '8h': '4s', '2s': '1d', '4s': '2d'}
THREE_SAME_SIGNED = {
    0b00000: 'shadd',
    0b00001: 'sqadd',
    0b00010: 'srhadd',
    0b00100: 'shsub',
    0b00101: 'sqsub',
    0b00110: 'cmgt',
    0b00111: 'cmge',
    0b01000: 'sshl',
    0b01001: 'sqshl',
    0b01010: 'srshl',
    0b01011: 'sqrshl',
    0b01100: 'smax',
    0b01101: 'smin',
    0b01110: 'sabd',
    0b01111: 'saba',
    0b10000: 'add',
    0b10001: 'cmtst',
    0b10010: 'mla',
    0b10011: 'mul',
    0b10100: 'smaxp',
    0b10101: 'sminp',
    0b10110: 'sqdmulh',
    0b10111: 'addp',
}
THREE_SAME_UNSIGNED = {
    0b00000: 'uhadd',
    0b00001: 'uqadd',
    0b00010: 'urhadd',
    0b00100: 'uhsub',
    0b00101: 'uqsub',
    0b00110: 'cmhi',
    0b00111: 'cmhs',
    0b01000: 'ushl',
    0b01001: 'uqshl',
    0b01010: 'urshl',
    0b01011: 'uqrshl',
    0b01100: 'umax',
    0b01101: 'umin',
    0b01110: 'uabd',
    0b01111: 'uaba',
    0b10000: 'sub',
    0b10001: 'cmeq',
    0b10010: 'mls',
    0b10011: 'pmul',
    0b10100: 'umaxp',
    0b10101: 'uminp',
    0b10110: 'sqrdmulh',
}
LOGICAL_SIGNED = ('and', 'bic', 'orr', 'orn')
LOGICAL_UNSIGNED = ('eor', 'bsl', 'bit', 'bif')
FLOAT_THREE_SAME = {
    (0, 0b11000, 0): 'fmaxnm',
    (0, 0b11000, 1): 'fminnm',
    (0, 0b11001, 0): 'fmla',
    (0, 0b11001, 1): 'fmls',
    (0, 0b11010, 0): 'fadd',
    (0, 0b11010, 1): 'fsub',
    (0, 0b11011, 0): 'fmulx',
    (0, 0b11100, 0): 'fcmeq',
    (0, 0b11110, 0): 'fmax',
    (0, 0b11110, 1): 'fmin',
    (0, 0b11111, 0): 'frecps',
    (0, 0b11111, 1): 'frsqrts',
    (1, 0b11000, 0): 'fmaxnmp',
    (1, 0b11000, 1): 'fminnmp',
    (1, 0b11010, 1): 'fabd',
    (1, 0b11011, 0): 'fmul',
    (1, 0b11100, 0): 'fcmge',
    (1, 0b11100, 1): 'fcmgt',
    (1, 0b11101, 0): 'facge',
    (1, 0b11101, 1): 'facgt',
    (1, 0b11110, 0): 'fmaxp',
    (1, 0b11110, 1): 'fminp',
    (1, 0b11111, 0): 'fdiv',
}
TWO_MISC_UNSIGNED_ZERO = {
    0b01000: 'cmge',
    0b01001: 'cmle',
}
TWO_MISC_SIGNED = {
    0b00000: 'rev64',
    0b00010: 'saddlp',
    0b00011: 'suqadd',
    0b00100: 'cls',
    0b00110: 'sadalp',
    0b00111: 'sqabs',
    0b01000: 'cmgt',
    0b01001: 'cmeq',
    0b01010: 'cmlt',
    0b01011: 'abs',
    0b10010: 'xtn',
    0b10100: 'sqxtn',
}
TWO_MISC_UNSIGNED = {
    0b00000: 'rev32',
    0b00010: 'uaddlp',
    0b00011: 'usqadd',
    0b00100: 'clz',
    0b00110: 'uadalp',
    0b00111: 'sqneg',
    0b01000: 'cmge',
    0b01001: 'cmle',
    0b01011: 'neg',
    0b10010: 'sqxtun',
    0b10100: 'uqxtn',
}
TWO_MISC_LONG = frozenset([0b00010, 0b00110])
ACROSS_LANES = {
    (0, 0b00011): 'saddlv',
    (1, 0b00011): 'uaddlv',
    (0, 0b01010): 'smaxv',
    (1, 0b01010): 'umaxv',
    (0, 0b11010): 'sminv',
    (1, 0b11010): 'uminv',
    (0, 0b11011): 'addv',
}
PERMUTE_NAMES = {
    0b001: 'uzp1',
    0b010: 'trn1',
    0b011: 'zip1',
    0b101: 'uzp2',
    0b110: 'trn2',
    0b111: 'zip2',
}
SHIFT_RIGHT_SIGNED = {0b00000: 'sshr', 0b00010: 'ssra', 0b00100: 'srshr', 0b00110: 'srsra'}
SHIFT_RIGHT_UNSIGNED = {0b00000: 'ushr', 0b00010: 'usra', 0b00100: 'urshr', 0b00110: 'ursra', 0b01000: 'sri'}
SHIFT_LEFT = {0b01010: 'shl', 0b01110: 'sqshl', 0b01100: 'sqshlu'}
SHIFT_LEFT_UNSIGNED = {0b01010: 'sli', 0b01110: 'uqshl', 0b01100: 'sqshlu'}
ELEMENT_FLOAT = {
    (0, 0b0001): 'fmla',
    (0, 0b0101): 'fmls',
    (0, 0b1001): 'fmul',
    (1, 0b1001): 'fmulx',
}
ELEMENT_INTEGER = {
    (0, 0b1000): 'mul',
    (1, 0b0000): 'mla',
    (1, 0b0100): 'mls',
}
WIDE_ONLY_MULTIPLY = frozenset(['mul', 'mla', 'mls', 'pmul'])
HALF_OR_WORD_ONLY = frozenset(['sqdmulh', 'sqrdmulh'])
SCALAR_ANY_SIZE = frozenset(
    ['sqadd', 'uqadd', 'sqsub', 'uqsub', 'sqshl', 'uqshl', 'sqrshl', 'uqrshl', 'srshl', 'urshl']
)
SCALAR_DOUBLE_ONLY = frozenset(
    ['add', 'sub', 'cmeq', 'cmge', 'cmgt', 'cmhi', 'cmhs', 'cmtst', 'sshl', 'ushl']
)
NON_SATURATING_SHIFTS = frozenset(
    ['sshr', 'ssra', 'srshr', 'srsra', 'ushr', 'usra', 'urshr', 'ursra', 'shl', 'sri', 'sli']
)
