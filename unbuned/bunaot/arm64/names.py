"""
Names of the option fields that AArch64 prints as words: condition codes, prefetch
operations, barrier domains, hints, PSTATE fields, system registers and cache maintenance.

Unknown system registers and cache operations fall back to the generic spelling
that LLVM and capstone use, `sN_N_cN_cN_N`, built from the encoding fields.
"""

CONDITIONS = ('eq', 'ne', 'hs', 'lo', 'mi', 'pl', 'vs', 'vc', 'hi', 'ls', 'ge', 'lt', 'gt', 'le', 'al', 'nv')
PREFETCH_NAMES = {
    0: 'pldl1keep',
    1: 'pldl1strm',
    2: 'pldl2keep',
    3: 'pldl2strm',
    4: 'pldl3keep',
    5: 'pldl3strm',
    8: 'plil1keep',
    9: 'plil1strm',
    10: 'plil2keep',
    11: 'plil2strm',
    12: 'plil3keep',
    13: 'plil3strm',
    16: 'pstl1keep',
    17: 'pstl1strm',
    18: 'pstl2keep',
    19: 'pstl2strm',
    20: 'pstl3keep',
    21: 'pstl3strm',
}
BARRIER_NAMES = {
    1: 'oshld',
    2: 'oshst',
    3: 'osh',
    5: 'nshld',
    6: 'nshst',
    7: 'nsh',
    9: 'ishld',
    10: 'ishst',
    11: 'ish',
    13: 'ld',
    14: 'st',
    15: 'sy',
}
HINT_NAMES = {
    0: 'nop',
    1: 'yield',
    2: 'wfe',
    3: 'wfi',
    4: 'sev',
    5: 'sevl',
    7: 'xpaclri',
    8: 'pacia1716',
    10: 'pacib1716',
    12: 'autia1716',
    14: 'autib1716',
    24: 'paciaz',
    25: 'paciasp',
    26: 'pacibz',
    27: 'pacibsp',
    28: 'autiaz',
    29: 'autiasp',
    30: 'autibz',
    31: 'autibsp',
    32: 'bti',
    34: 'bti c',
    36: 'bti j',
    38: 'bti jc',
}
PSTATE_NAMES = {
    (0, 5): 'spsel',
    (3, 6): 'daifset',
    (3, 7): 'daifclr',
    (0, 3): 'uao',
    (0, 4): 'pan',
    (3, 2): 'dit',
    (3, 1): 'ssbs',
    (3, 4): 'tco',
}
SYSTEM_REGISTER_NAMES = {
    (3, 3, 4, 2, 0): 'nzcv',
    (3, 3, 4, 2, 1): 'daif',
    (3, 0, 4, 2, 0): 'spsel',
    (3, 3, 4, 4, 0): 'fpcr',
    (3, 3, 4, 4, 1): 'fpsr',
    (3, 3, 13, 0, 2): 'tpidr_el0',
    (3, 3, 13, 0, 3): 'tpidrro_el0',
    (3, 0, 13, 0, 4): 'tpidr_el1',
    (3, 3, 0, 0, 1): 'ctr_el0',
    (3, 3, 0, 0, 7): 'dczid_el0',
    (3, 3, 14, 0, 0): 'cntfrq_el0',
    (3, 3, 14, 0, 2): 'cntvct_el0',
    (3, 0, 0, 0, 0): 'midr_el1',
    (3, 0, 0, 0, 5): 'mpidr_el1',
    (3, 0, 4, 2, 2): 'currentel',
    (3, 0, 4, 1, 0): 'sp_el0',
}
DC_NAMES = {
    (3, 7, 4, 1): 'zva',
    (3, 7, 10, 1): 'cvac',
    (3, 7, 11, 1): 'cvau',
    (3, 7, 14, 1): 'civac',
    (0, 7, 6, 1): 'ivac',
    (0, 7, 6, 2): 'isw',
    (0, 7, 10, 2): 'csw',
    (0, 7, 14, 2): 'cisw',
}
IC_NAMES = {
    (0, 7, 1, 0): 'ialluis',
    (0, 7, 5, 0): 'iallu',
    (3, 7, 5, 1): 'ivau',
}


def generic_system_name(op0, op1, crn, crm, op2):
    """
    Spell a system register that has no name of its own, the way LLVM does.

    Args:
        op0 (int): The op0 field of the encoding.
        op1 (int): The op1 field of the encoding.
        crn (int): The CRn field of the encoding.
        crm (int): The CRm field of the encoding.
        op2 (int): The op2 field of the encoding.

    Returns:
        str: The name, such as `s3_0_c11_c0_2`.
    """
    return 's{}_{}_c{}_c{}_{}'.format(op0, op1, crn, crm, op2)


def system_register_name(op0, op1, crn, crm, op2):
    """
    Name a system register from its encoding fields.

    Args:
        op0 (int): The op0 field of the encoding.
        op1 (int): The op1 field of the encoding.
        crn (int): The CRn field of the encoding.
        crm (int): The CRm field of the encoding.
        op2 (int): The op2 field of the encoding.

    Returns:
        str: The register's name, or the generic spelling when it has none.
    """
    name = SYSTEM_REGISTER_NAMES.get((op0, op1, crn, crm, op2))
    if name is None:
        return generic_system_name(op0, op1, crn, crm, op2)
    return name


def pstate_name(op1, crm, op2):
    """
    Name a PSTATE field that an MSR (immediate) writes.

    Args:
        op1 (int): The op1 field of the encoding.
        crm (int): The CRm field of the encoding, which carries the immediate.
        op2 (int): The op2 field of the encoding.

    Returns:
        str: The field's name, or the generic spelling when it has none.
    """
    name = PSTATE_NAMES.get((op1, op2))
    if name is None:
        return generic_system_name(0, op1, 4, crm, op2)
    return name
