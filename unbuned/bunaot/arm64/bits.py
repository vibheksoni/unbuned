"""
Bit field helpers shared by the AArch64 group decoders.
"""

MASK64 = (1 << 64) - 1


def signed(value, width):
    """
    Read an unsigned field as a two's complement number of a given width.

    Args:
        value (int): The unsigned field value.
        width (int): Width of the field in bits.

    Returns:
        int: The signed value of the field.
    """
    sign = 1 << (width - 1)
    return (value & (sign - 1)) - (value & sign)


def address_add(address, offset):
    """
    Add a signed offset to an address, wrapping at 64 bits.

    Args:
        address (int): The base address.
        offset (int): The signed offset.

    Returns:
        int: The unsigned 64-bit sum.
    """
    return (address + offset) & MASK64
