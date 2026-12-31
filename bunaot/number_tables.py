"""
The two packed number encodings that program tables of `u32` words share.

Both spend two words on each group of 32 entries, as `NumberGroup` in
`object/AOTFunctionData.h` lays them out. A place or base with bit 31 set
names a run of listed words elsewhere in the same table.
"""

GROUP_SIZE = 32
GROUP_WORDS = 2
IS_LISTED = 1 << 31


def popcount(value):
    """
    Count the set bits of a non-negative integer.

    Args:
        value (int): Integer to count.

    Returns:
        int: Number of set bits.
    """
    return bin(value).count('1')


class SparseNumberTable(object):
    """
    Numbers that are zero for most entries, as `SparseNumberTable` reads them.

    A group is a bit set of the entries with a number and a base. An entry
    whose bit is clear is zero, any other is the base plus the number of set
    bits below it, or a listed word at that rank.
    """

    def __init__(self, words):
        """
        Wrap the words of a table.

        Args:
            words (sequence): The table's `u32` words.
        """
        self.words = words

    def __len__(self):
        """
        Number of entries the groups cover.

        Returns:
            int: Entries, a multiple of 32.
        """
        return len(self.words) // GROUP_WORDS * GROUP_SIZE

    def at(self, entry):
        """
        Read the number of one entry.

        Args:
            entry (int): Entry index.

        Returns:
            int: The number, 0 for an entry without one.
        """
        group = entry // GROUP_SIZE * GROUP_WORDS
        bits, base = self.words[group], self.words[group + 1]
        bit = 1 << (entry % GROUP_SIZE)
        if not bits & bit:
            return 0
        rank = popcount(bits & (bit - 1))
        if base & IS_LISTED:
            return self.words[(base & ~IS_LISTED) + rank]
        return base + rank


class AscendingNumberTable(object):
    """
    Numbers that ascend from entry to entry, as `AscendingNumberTable` reads them.

    A group is a base and a place. Entry 0 of the group is the base. Entry `e`
    is found from the `e`-th set bit at or after bit `place` of the table: the
    distance to that bit, less the `e - 1` ones before it, is what the base
    grows by.
    """

    def __init__(self, words):
        """
        Wrap the words of a table.

        Args:
            words (sequence): The table's `u32` words.
        """
        self.words = words

    def at(self, index):
        """
        Read the number of one entry.

        Args:
            index (int): Entry index.

        Returns:
            int: The number.
        """
        words = self.words
        group = index // GROUP_SIZE * GROUP_WORDS
        entry = index % GROUP_SIZE
        base, place = words[group], words[group + 1]
        if place & IS_LISTED:
            return words[(place & ~IS_LISTED) + entry]
        if not entry:
            return base
        word = place // 32
        bits = words[word] & (0xFFFFFFFF << (place % 32)) & 0xFFFFFFFF
        ones_left = entry
        while popcount(bits) < ones_left:
            ones_left -= popcount(bits)
            word += 1
            bits = words[word]
        for _ in range(ones_left - 1):
            bits &= bits - 1
        place_of_one = word * 32 + ((bits & -bits).bit_length() - 1)
        return base + (place_of_one - place) - (entry - 1)
