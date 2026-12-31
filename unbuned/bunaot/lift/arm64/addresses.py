"""
Addresses that AArch64 code builds in a register before it reads through them.

An immediate of AArch64 holds at most twelve bits, so code reaches a far word
of the instance in two steps: `sub x0, x26, #0x2eb, lsl #12` and then
`ldr x1, [x0, #0x918]`. The lifter keeps the first step as an
`InstanceAddress`, an offset from the instance, so the load names the word the
two steps reach together. `CodeAddress` does the same for `adr` and `adrp`,
whose loads read constants of the code part.
"""

from ..ir import Raw


class InstanceAddress(Raw):
    """
    The instance pointer plus a known byte offset.
    """

    def __init__(self, offset):
        """
        Hold an instance-relative address.

        Args:
            offset (int): Signed byte offset from the instance.
        """
        Raw.__init__(self, '$instance' if not offset else '$instance{}0x{:x}'.format('-' if offset < 0 else '+', abs(offset)), pure=True)
        self.offset = offset

    def moved(self, delta):
        """
        The address a constant further on.

        Args:
            delta (int): Signed byte distance to add.

        Returns:
            InstanceAddress: The moved address.
        """
        return InstanceAddress(self.offset + delta)


class CodeAddress(Raw):
    """
    An address inside the image's code part, from `adr` or `adrp`.
    """

    def __init__(self, address):
        """
        Hold a code address.

        Args:
            address (int): Code offset the address points at.
        """
        Raw.__init__(self, 'code[0x{:x}]'.format(address), pure=True)
        self.address = address

    def moved(self, delta):
        """
        The address a constant further on.

        Args:
            delta (int): Signed byte distance to add.

        Returns:
            CodeAddress: The moved address.
        """
        return CodeAddress(self.address + delta)


def signed(value, bits=64):
    """
    Read an unsigned bit pattern as a signed number.

    Args:
        value (int): The pattern.
        bits (int): Its width.

    Returns:
        int: The signed value.
    """
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value
