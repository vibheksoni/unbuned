"""
The general purpose entries of the two-byte opcode map, after the 0F escape.

Covers system and control instructions, conditional jumps, set and move on
condition, bit operations, bit scans, byte swap, compare-exchange and the
memory fences. The SSE and MMX entries of the same map live in
`opcodes_sse`, and both are merged into `MAP_0F` here.
"""

from .instruction import CONDITIONS
from .opcodes_sse import MAP_0F_SSE
from .tables import FLAG_BRANCH, build_map, group, op, prefixed

BRANCH = FLAG_BRANCH


def _entries():
    """
    Collect the general purpose entries of the two-byte map.

    Returns:
        dict: The entries keyed by the second opcode byte.
    """
    entries = {
        0x02: op('lar', 'Gv,Ew'),
        0x03: op('lsl', 'Gv,Ew'),
        0x05: op('syscall'),
        0x06: op('clts'),
        0x07: op(('sysret', 'sysretq')),
        0x08: op('invd'),
        0x09: op('wbinvd'),
        0x0B: op('ud2'),
        0x0D: group(
            [op('prefetch', 'Mb'), op('prefetchw', 'Mb')] + [op('nop', 'Ev')] * 6
        ),
        0x18: group(
            [
                op('prefetchnta', 'Mb'),
                op('prefetcht0', 'Mb'),
                op('prefetcht1', 'Mb'),
                op('prefetcht2', 'Mb'),
            ]
            + [op('nop', 'Ev')] * 4
        ),
        0x1E: prefixed(
            none=op('nop', 'Ev'),
            p66=op('nop', 'Ev'),
            f3=group(
                [op('nop', 'Ev')] * 8,
                {
                    0xC8: op(('rdsspd', 'rdsspq'), 'Ey'),
                    0xFA: op('endbr64'),
                    0xFB: op('endbr32'),
                },
            ),
        ),
        0x19: op('nop', 'Ev'),
        0x1A: op('nop', 'Ev'),
        0x1B: op('nop', 'Ev'),
        0x1C: op('nop', 'Ev'),
        0x1D: op('nop', 'Ev'),
        0x1F: op('nop', 'Ev'),
        0x30: op('wrmsr'),
        0x31: op('rdtsc'),
        0x32: op('rdmsr'),
        0x33: op('rdpmc'),
        0x34: op('sysenter'),
        0x35: op('sysexit'),
        0xA0: op('push', 'FS'),
        0xA1: op('pop', 'FS'),
        0xA2: op('cpuid'),
        0xA3: op('bt', 'Ev,Gv'),
        0xA4: op('shld', 'Ev,Gv,Ib'),
        0xA5: op('shld', 'Ev,Gv,CL'),
        0xA8: op('push', 'GS'),
        0xA9: op('pop', 'GS'),
        0xAB: op('bts', 'Ev,Gv'),
        0xAC: op('shrd', 'Ev,Gv,Ib'),
        0xAD: op('shrd', 'Ev,Gv,CL'),
        0xAE: group(
            [
                op('fxsave', 'M'),
                op('fxrstor', 'M'),
                op('ldmxcsr', 'Md'),
                op('stmxcsr', 'Md'),
                op('xsave', 'M'),
                op('xrstor', 'M'),
                op('xsaveopt', 'M'),
                op('clflush', 'Mb'),
            ],
            {0xE8: op('lfence'), 0xF0: op('mfence'), 0xF8: op('sfence')},
        ),
        0xAF: op('imul', 'Gv,Ev'),
        0xB0: op('cmpxchg', 'Eb,Gb'),
        0xB1: op('cmpxchg', 'Ev,Gv'),
        0xB2: op('lss', 'Gv,M'),
        0xB3: op('btr', 'Ev,Gv'),
        0xB4: op('lfs', 'Gv,M'),
        0xB5: op('lgs', 'Gv,M'),
        0xB6: op('movzx', 'Gv,Eb'),
        0xB7: op('movzx', 'Gv,Ew'),
        0xB8: prefixed(f3=op('popcnt', 'Gv,Ev')),
        0xB9: op('ud1', 'Gv,Ev'),
        0xBA: group(
            [None] * 4
            + [op('bt', 'Ev,Ib'), op('bts', 'Ev,Ib'), op('btr', 'Ev,Ib'), op('btc', 'Ev,Ib')]
        ),
        0xBB: op('btc', 'Ev,Gv'),
        0xBC: prefixed(none=op('bsf', 'Gv,Ev'), p66=op('bsf', 'Gv,Ev'), f3=op('tzcnt', 'Gv,Ev')),
        0xBD: prefixed(none=op('bsr', 'Gv,Ev'), p66=op('bsr', 'Gv,Ev'), f3=op('lzcnt', 'Gv,Ev')),
        0xBE: op('movsx', 'Gv,Eb'),
        0xBF: op('movsx', 'Gv,Ew'),
        0xC0: op('xadd', 'Eb,Gb'),
        0xC1: op('xadd', 'Ev,Gv'),
        0xC3: op('movnti', 'My,Gy'),
        0xC7: group(
            [
                None,
                op(('cmpxchg8b', 'cmpxchg16b'), 'Mc'),
                None,
                None,
                None,
                None,
                op('rdrand', 'Ev'),
                op('rdseed', 'Ev'),
            ]
        ),
        0xFF: op('ud0'),
    }
    for index, condition in enumerate(CONDITIONS):
        entries[0x40 + index] = op('cmov' + condition, 'Gv,Ev')
        entries[0x80 + index] = op('j' + condition, 'Jz', BRANCH)
        entries[0x90 + index] = op('set' + condition, 'Eb')
    for index in range(8):
        entries[0xC8 + index] = op('bswap', 'Zy')
    entries[0x01] = group(
        [
            op('sgdt', 'M'),
            op('sidt', 'M'),
            op('lgdt', 'M'),
            op('lidt', 'M'),
            op('smsw', 'Ev'),
            None,
            op('lmsw', 'Ew'),
            op('invlpg', 'M'),
        ],
        {
            0xC1: op('vmcall'),
            0xC2: op('vmlaunch'),
            0xC3: op('vmresume'),
            0xC4: op('vmxoff'),
            0xC9: op('mwait'),
            0xCA: op('clac'),
            0xCB: op('stac'),
            0xD0: op('xgetbv'),
            0xD1: op('xsetbv'),
            0xD5: op('xend'),
            0xD6: op('xtest'),
            0xF8: op('swapgs'),
            0xF9: op('rdtscp'),
        },
    )
    entries[0x00] = group(
        [
            op('sldt', 'Ev'),
            op('str', 'Ev'),
            op('lldt', 'Ew'),
            op('ltr', 'Ew'),
            op('verr', 'Ew'),
            op('verw', 'Ew'),
            None,
            None,
        ]
    )
    return entries


def _build():
    """
    Merge the general purpose and SSE entries into one list of 256 opcodes.

    Returns:
        list: The entry for each second opcode byte, None where there is none.
    """
    entries = _entries()
    entries.update(MAP_0F_SSE)
    return build_map(entries)


MAP_0F = _build()
