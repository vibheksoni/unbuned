"""
The instruction set of the code an executable carries.

An AOT image does not record which processor its code is for; the container
does. PE gives it in the machine field of the file header, ELF in
`e_machine`, and Mach-O in the CPU type of the header or, for a universal
file, of the selected slice.
"""

import struct

X86_64 = 'x86-64'
ARM64 = 'arm64'
PE_MACHINES = {0x8664: X86_64, 0xAA64: ARM64}
ELF_MACHINES = {62: X86_64, 183: ARM64}
MACHO_CPU_TYPES = {0x01000007: X86_64, 0x0100000C: ARM64}
MACHO_MAGICS = (b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe')
FAT_MAGICS = (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf')


def detect_architecture(data, cputype=None):
    """
    Instruction set of an executable.

    Args:
        data (bytes|mmap): The whole executable.
        cputype (int|None): CPU type of the slice to use from a universal Mach-O; the first slice when None.

    Returns:
        str: `x86-64` or `arm64`, or None when the container or processor is not one of those.
    """
    head = bytes(data[:4])
    if head[:2] == b'MZ':
        header = struct.unpack_from('<I', data, 0x3C)[0]
        if bytes(data[header:header + 4]) != b'PE\x00\x00':
            return None
        return PE_MACHINES.get(struct.unpack_from('<H', data, header + 4)[0])
    if head == b'\x7fELF':
        order = '<' if data[5] == 1 else '>'
        return ELF_MACHINES.get(struct.unpack_from(order + 'H', data, 18)[0])
    if head in MACHO_MAGICS:
        return MACHO_CPU_TYPES.get(struct.unpack_from('<I', data, 4)[0])
    if head in FAT_MAGICS:
        count = struct.unpack_from('>I', data, 4)[0]
        size = 20 if head == FAT_MAGICS[0] else 32
        types = [struct.unpack_from('>I', data, 8 + size * index)[0] for index in range(count)]
        if not types:
            return None
        chosen = cputype if cputype in types else types[0]
        return MACHO_CPU_TYPES.get(chosen)
    return None
