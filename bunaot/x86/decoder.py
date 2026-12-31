"""
Decode x86-64 machine code one instruction at a time, in 64-bit mode.

`decode` reads the instruction at an offset of a code buffer and `decode_range`
sweeps a span of it linearly. The legacy prefixes, REX, the VEX and EVEX
prefixes, ModRM and SIB bytes, and the immediates are read here, while the
meaning of each opcode comes from the tables in the opcode modules.
"""

from .errors import DecodeError
from .instruction import Instruction
from .opcodes import MAP_ONE_BYTE
from .opcodes_0f import MAP_0F
from .opcodes_sse import MAP_0F38, MAP_0F3A
from .opcodes_vex import MAP_VEX_0F, MAP_VEX_0F38, MAP_VEX_0F3A
from .opcodes_x87 import MAP_X87
from .operand_builder import OperandBuilder
from .registers import GPR32_NAMES, GPR64_NAMES
from .tables import (
    FLAG_BRANCH,
    FLAG_COMPARE,
    FLAG_NOP90,
    FLAG_NOTRACK,
    FLAG_PREDICATE,
    FLAG_RETURN,
    FLAG_STRING,
    Group,
    Op,
    Prefixed,
    build_map,
)

MAX_LENGTH = 15
F2_PREFIX = 0xF2
F3_PREFIX = 0xF3
LEGACY_PREFIXES = frozenset([0x26, 0x2E, 0x36, 0x3E, 0x64, 0x65, 0x66, 0x67, 0xF0, 0xF2, 0xF3])
SEGMENT_PREFIXES = {0x26: 'es', 0x2E: 'cs', 0x36: 'ss', 0x3E: 'ds', 0x64: 'fs', 0x65: 'gs'}
FIXED_IMMEDIATES = {
    'b': (1, False),
    'sb': (1, True),
    'sbm': (1, True),
    'sw': (2, True),
    'w': (2, False),
    'sd': (4, True),
    'jb': (1, True),
    'jz': (4, True),
}
VEX_KEYS = (None, '66', 'f3', 'f2')
VEX_IMMEDIATE_OPCODES = frozenset([0x70, 0x71, 0x72, 0x73, 0xC2, 0xC4, 0xC5, 0xC6])

ONE_BYTE = list(MAP_ONE_BYTE)
for _opcode in range(0xD8, 0xE0):
    ONE_BYTE[_opcode] = MAP_X87[_opcode]
TWO_BYTE = MAP_0F
THREE_BYTE_38 = build_map(MAP_0F38)
THREE_BYTE_3A = build_map(MAP_0F3A)
VEX_MAPS = {
    1: build_map(MAP_VEX_0F),
    2: build_map(MAP_VEX_0F38),
    3: build_map(MAP_VEX_0F3A),
}


def decode(code, offset, address):
    """
    Decode the instruction that starts at an offset of a code buffer.

    Args:
        code (bytes): Buffer that holds the machine code.
        offset (int): Offset of the instruction's first byte in the buffer.
        address (int): Absolute address of that byte, used for relative targets.

    Returns:
        Instruction: The decoded instruction.

    Raises:
        DecodeError: When the bytes are not an instruction or run past the buffer.
    """
    try:
        return _Decoder(code, offset, address).run()
    except IndexError:
        raise DecodeError('instruction at offset {} runs past the buffer'.format(offset))


def decode_range(code, start, end, address_of_start):
    """
    Sweep the instructions of a span of code from its first byte to its end.

    Undecodable bytes become a `(bad)` instruction of one byte, and the sweep goes on.

    Args:
        code (bytes): Buffer that holds the machine code.
        start (int): Offset of the first byte of the span.
        end (int): Offset past the span; an instruction may run past it.
        address_of_start (int): Absolute address of the byte at `start`.

    Returns:
        list: The instructions in order.
    """
    instructions = []
    offset = start
    while offset < end:
        address = address_of_start + (offset - start)
        try:
            instruction = decode(code, offset, address)
        except DecodeError:
            instruction = Instruction(address, 1, '(bad)', (), code[offset:offset + 1])
        instructions.append(instruction)
        offset += instruction.size
    return instructions


class _Decoder(OperandBuilder):
    """
    Decodes one instruction. Fields not set by a prefix keep the class defaults below.
    """

    rex = 0
    rex_w = False
    rex_r = 0
    rex_x = 0
    rex_b = 0
    lock = False
    rep = 0
    segment = None
    notrack = False
    opsize16 = False
    addr32 = False
    opsize = 4
    stack = 8
    vex_map = 0
    prefix_name = None
    vex_l = False
    vvvv = 0
    opcode = 0
    mod = 0
    reg = 0
    rm = 0
    mem = None
    values = ()

    def __init__(self, code, offset, address):
        """
        Start decoding at an offset.

        Args:
            code (bytes): Buffer that holds the machine code.
            offset (int): Offset of the instruction's first byte.
            address (int): Absolute address of that byte.
        """
        self.code = code
        self.start = offset
        self.pos = offset
        self.address = address

    def run(self):
        """
        Decode the instruction and build its record.

        Returns:
            Instruction: The instruction at the decoder's offset.

        Raises:
            DecodeError: When the bytes are not an instruction the decoder accepts.
        """
        self._prefixes()
        entry, key = self._opcode()
        if entry.__class__ is Op:
            op = entry
            grouped = False
        else:
            try:
                op, grouped = self._resolve(entry, key)
            except DecodeError:
                if not self.vex_map:
                    raise
                return self._unknown_vector()
        self._sizes()
        if op.flags & FLAG_NOTRACK and self.segment == 'ds':
            self.notrack = True
            self.segment = None
        if op.modrm or grouped:
            self._modrm()
        if op.immediates:
            self._immediates(op)
        length = self.pos - self.start
        if length > MAX_LENGTH:
            raise DecodeError('instruction at offset {} is longer than 15 bytes'.format(self.start))
        if op.name.__class__ is str and not op.flags & FLAG_NOP90:
            name = op.name
            specs = op.specs
        else:
            name, specs = self._identity(op)
        operands = self._operands(specs) if specs else []
        if op.flags & FLAG_PREDICATE:
            name, operands = self._predicate(name, operands)
        if self.lock or self.rep or self.notrack:
            name = self._prefix_text(op) + name
        return Instruction(self.address, length, name, tuple(operands), self.code[self.start:self.pos])

    def _prefixes(self):
        """
        Read the legacy prefixes and the REX prefix in front of the opcode.

        Raises:
            DecodeError: When the prefixes run past the length limit.
        """
        code = self.code
        pos = self.start
        while True:
            byte = code[pos]
            if 0x40 <= byte <= 0x4F:
                self.rex = byte
            elif byte in LEGACY_PREFIXES:
                self.rex = 0
                if byte == 0xF0:
                    self.lock = True
                elif byte == F2_PREFIX or byte == F3_PREFIX:
                    self.rep = byte
                elif byte == 0x66:
                    self.opsize16 = True
                elif byte == 0x67:
                    self.addr32 = True
                else:
                    self.segment = SEGMENT_PREFIXES[byte]
            else:
                break
            pos += 1
            if pos - self.start >= MAX_LENGTH:
                raise DecodeError('too many prefixes at offset {}'.format(self.start))
        self.pos = pos

    def _opcode(self):
        """
        Read the opcode bytes, and the VEX or EVEX fields when a vector prefix leads them.

        Returns:
            tuple: The table entry of the opcode, or None, and the mandatory prefix key.
        """
        code = self.code
        pos = self.pos
        byte = code[pos]
        if byte == 0xC4 or byte == 0xC5:
            return self._vex(byte)
        if byte == 0x62:
            return self._evex()
        key = self._legacy_key()
        if byte == 0x0F:
            second = code[pos + 1]
            if second == 0x38 or second == 0x3A:
                self.opcode = code[pos + 2]
                self.pos = pos + 3
                table = THREE_BYTE_38 if second == 0x38 else THREE_BYTE_3A
                return table[self.opcode], key
            self.opcode = second
            self.pos = pos + 2
            return TWO_BYTE[second], key
        self.opcode = byte
        self.pos = pos + 1
        return ONE_BYTE[byte], key

    def _legacy_key(self):
        """
        Name the mandatory prefix of a legacy SSE instruction.

        Returns:
            str|None: `f3` or `f2` when such a prefix is present, else `66` when set, else None.
        """
        if self.rep == F3_PREFIX:
            return 'f3'
        if self.rep == F2_PREFIX:
            return 'f2'
        if self.opsize16:
            return '66'
        return None

    def _vex(self, lead):
        """
        Read a two-byte or three-byte VEX prefix and the opcode that follows it.

        Args:
            lead (int): 0xC5 for the two-byte form, 0xC4 for the three-byte form.

        Returns:
            tuple: The VEX table entry of the opcode, or None, and the mandatory prefix key.
        """
        code = self.code
        pos = self.pos
        first = code[pos + 1]
        if lead == 0xC5:
            rex_r = not first & 0x80
            rex_x = False
            rex_b = False
            rex_w = False
            vex_map = 1
            vvvv = (~first >> 3) & 0xF
            length_bit = (first >> 2) & 1
            pp = first & 3
            opcode_at = pos + 2
        else:
            second = code[pos + 2]
            rex_r = not first & 0x80
            rex_x = not first & 0x40
            rex_b = not first & 0x20
            vex_map = first & 0x1F
            rex_w = bool(second & 0x80)
            vvvv = (~second >> 3) & 0xF
            length_bit = (second >> 2) & 1
            pp = second & 3
            opcode_at = pos + 3
        return self._vector_prefix(vex_map, rex_r, rex_x, rex_b, rex_w, vvvv, length_bit, pp, opcode_at, 'vex')

    def _evex(self):
        """
        Read the four-byte EVEX prefix and the opcode that follows it.

        Returns:
            tuple: The VEX table entry of the opcode, or None, and the mandatory prefix key.
        """
        code = self.code
        pos = self.pos
        p0, p1, p2 = code[pos + 1], code[pos + 2], code[pos + 3]
        return self._vector_prefix(
            p0 & 3,
            not p0 & 0x80,
            not p0 & 0x40,
            not p0 & 0x20,
            bool(p1 & 0x80),
            (~p1 >> 3) & 0xF,
            (p2 >> 5) & 1,
            p1 & 3,
            pos + 4,
            'evex',
        )

    def _vector_prefix(self, vex_map, rex_r, rex_x, rex_b, rex_w, vvvv, length_bit, pp, opcode_at, name):
        """
        Store the fields of a VEX or EVEX prefix and look up its opcode.

        Args:
            vex_map (int): Opcode map: 1 for 0F, 2 for 0F 38, 3 for 0F 3A.
            rex_r (bool): Extension of the reg field.
            rex_x (bool): Extension of the SIB index field.
            rex_b (bool): Extension of the rm or base field.
            rex_w (bool): Operand size selector, as REX.W.
            vvvv (int): The non-destructive source register number.
            length_bit (int): VEX.L, selecting 256-bit vectors when set.
            pp (int): Mandatory prefix code: 0 none, 1 for 66, 2 for F3, 3 for F2.
            opcode_at (int): Offset of the opcode byte.
            name (str): Mnemonic family of the prefix, `vex` or `evex`.

        Returns:
            tuple: The table entry of the opcode, or None, and the mandatory prefix key.
        """
        self.rex = 0x40 | (8 if rex_w else 0) | (4 if rex_r else 0) | (2 if rex_x else 0) | (1 if rex_b else 0)
        self.vex_l = bool(length_bit)
        self.vvvv = vvvv
        self.vex_map = vex_map
        self.prefix_name = name
        self.opcode = self.code[opcode_at]
        self.pos = opcode_at + 1
        table = VEX_MAPS.get(vex_map)
        entry = table[self.opcode] if table is not None else None
        return entry, VEX_KEYS[pp]

    def _resolve(self, entry, key):
        """
        Follow groups and mandatory prefixes down to one instruction form.

        Args:
            entry (object): The table entry of the opcode.
            key (str|None): The mandatory prefix key of the instruction.

        Returns:
            tuple: The Op, and whether a group was passed, which means a ModRM byte follows.

        Raises:
            DecodeError: When the opcode, group or prefix combination is not valid.
        """
        code = self.code
        grouped = False
        while True:
            if entry is None:
                raise DecodeError('no instruction for opcode {:#x} at offset {}'.format(self.opcode, self.start))
            kind = entry.__class__
            if kind is Op:
                return entry, grouped
            if kind is Group:
                modrm = code[self.pos]
                chosen = entry.exact.get(modrm)
                if chosen is None:
                    chosen = entry.entries[(modrm >> 3) & 7]
                entry = chosen
                grouped = True
            elif kind is Prefixed:
                entry = entry.variants.get(key)
            else:
                raise DecodeError('unknown table entry at offset {}'.format(self.start))

    def _sizes(self):
        """
        Derive the REX bits, the operand size and the stack size from the prefixes.
        """
        self.rex_w = bool(self.rex & 8)
        self.rex_r = 8 if self.rex & 4 else 0
        self.rex_x = 8 if self.rex & 2 else 0
        self.rex_b = 8 if self.rex & 1 else 0
        if self.rex_w:
            self.opsize = 8
        else:
            self.opsize = 2 if self.opsize16 else 4
        self.stack = 2 if self.opsize16 else 8

    def _modrm(self):
        """
        Read the ModRM byte and, for a memory form, the SIB byte and the displacement.

        Raises:
            DecodeError: When the displacement runs past the buffer.
        """
        code = self.code
        modrm = code[self.pos]
        self.pos += 1
        self.mod = modrm >> 6
        self.reg = ((modrm >> 3) & 7) | self.rex_r
        self.rm = modrm & 7
        if self.mod == 3:
            return
        names = GPR32_NAMES if self.addr32 else GPR64_NAMES
        base = None
        index = None
        scale = 1
        rip = False
        if self.rm == 4:
            sib = code[self.pos]
            self.pos += 1
            scale_bits = sib >> 6
            index_bits = ((sib >> 3) & 7) | self.rex_x
            base_bits = sib & 7
            if index_bits != 4:
                index = names[index_bits]
                scale = 1 << scale_bits
            elif scale_bits or (base_bits != 4 and not (base_bits == 5 and self.mod == 0)):
                index = 'eiz' if self.addr32 else 'riz'
                scale = 1 << scale_bits
            if not (self.mod == 0 and base_bits == 5):
                base = names[base_bits | self.rex_b]
        elif self.mod == 0 and self.rm == 5:
            base = 'eip' if self.addr32 else 'rip'
            rip = True
        else:
            base = names[self.rm | self.rex_b]
        if self.mod == 1:
            displacement = self._signed(1)
        elif self.mod == 2 or base is None or rip:
            displacement = self._signed(4)
        else:
            displacement = 0
        self.mem = (base, index, scale, displacement, rip)

    def _signed(self, width):
        """
        Read a signed displacement at the decoder's position and move past it.

        Args:
            width (int): Width of the field in bytes, 1 or 4.

        Returns:
            int: The signed value.

        Raises:
            DecodeError: When the field runs past the buffer.
        """
        pos = self.pos
        if pos + width > len(self.code):
            raise DecodeError('displacement at offset {} runs past the buffer'.format(self.start))
        self.pos = pos + width
        return int.from_bytes(self.code[pos:pos + width], 'little', signed=True)

    def _immediates(self, op):
        """
        Read the immediates and branch offsets that follow the ModRM part.

        Args:
            op (Op): The instruction form, whose immediate specs give the widths.
        """
        self.values = [self._read(kind, size) for kind, size in op.immediates]

    def _read(self, kind, size):
        """
        Read one immediate, branch offset, moffs address or register byte.

        Args:
            kind (str): Spec kind: I immediate, J branch, O moffs address, L register byte.
            size (str): Spec size code.

        Returns:
            int: The value, sign-extended where the encoding sign-extends it.

        Raises:
            DecodeError: When the buffer ends inside the field.
        """
        if kind == 'L' or (kind == 'I' and size == 'b'):
            value = self.code[self.pos]
            self.pos += 1
            return value
        if kind == 'O':
            width, signed = (4 if self.addr32 else 8), False
        elif size == 'z' or size == 'mz':
            width, signed = (2 if self.opsize == 2 else 4), self.opsize == 8
        elif size == 'zs':
            width, signed = (2 if self.opsize16 else 4), True
        elif size == 'v':
            width, signed = self.opsize, False
        else:
            width, signed = FIXED_IMMEDIATES[size]
        pos = self.pos
        if pos + width > len(self.code):
            raise DecodeError('immediate at offset {} runs past the buffer'.format(self.start))
        self.pos = pos + width
        return int.from_bytes(self.code[pos:pos + width], 'little', signed=signed)

    def _prefix_text(self, op):
        """
        Spell the prefix words that capstone puts in front of the mnemonic.

        Args:
            op (Op): The instruction form.

        Returns:
            str: The prefix words, each followed by a space, or an empty string.
        """
        words = []
        if self.lock:
            words.append('lock')
        flags = op.flags
        if self.notrack:
            words.append('notrack')
        if flags & FLAG_STRING:
            if self.rep == F3_PREFIX:
                words.append('rep')
            elif self.rep == F2_PREFIX:
                words.append('repne')
        elif flags & FLAG_COMPARE:
            if self.rep == F3_PREFIX:
                words.append('repe')
            elif self.rep == F2_PREFIX:
                words.append('repne')
        elif flags & FLAG_BRANCH and self.rep == F2_PREFIX:
            words.append('bnd')
        elif flags & FLAG_RETURN and self.rep == F3_PREFIX:
            words.append('repz')
        return ''.join(word + ' ' for word in words)

    def _unknown_vector(self):
        """
        Length-decode a VEX or EVEX instruction that the tables do not name.

        The ModRM and SIB bytes follow the opcode; an imm8 follows when the map is 0F 3A or
        when the opcode of the 0F map carries one.

        Returns:
            Instruction: An instruction named after its map and opcode, without operands.
        """
        self._sizes()
        self._modrm()
        if self.vex_map == 3 or self.opcode in VEX_IMMEDIATE_OPCODES:
            self._read('I', 'b')
        name = '{}.{}.{:02x}'.format(self.prefix_name, self.vex_map, self.opcode)
        return Instruction(self.address, self.pos - self.start, name, (), self.code[self.start:self.pos])
