"""
Errors raised while reading a Bun ahead-of-time compiled image.
"""


class ImageError(Exception):
    """
    Raised when bytes that claim to be a `BUNAOT01` image cannot be read.
    """
