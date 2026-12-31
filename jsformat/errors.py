"""
Errors raised while reading JavaScript.
"""


class ParseError(Exception):
    """
    Raised when source text is not JavaScript the parser understands.
    """

    def __init__(self, message, position):
        """
        Hold the message and where it happened.

        Args:
            message (str): What went wrong.
            position (int): Character index in the source.
        """
        super().__init__('{} at {}'.format(message, position))
        self.position = position
