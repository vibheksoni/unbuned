"""
bunaot - read executables that `bun build --compile --aot` writes.

Such an executable carries no JavaScript source and no bytecode. Its Bun
module graph holds one `BUNAOT01` image: native code compiled ahead of time
plus the tables that the engine's runtime reads, among them every string,
identifier and string constant of the program. This package locates that
image and decodes it, following the reader in oven-sh/WebKit's
`Source/JavaScriptCore/aot/image`.
"""

from .coded_texts import CodedTexts
from .errors import ImageError
from .header import ImageHeader, NumberRanges, SectionRange, parse_header
from .image import Image
from .layout import IMAGE_MAGIC, SUPPORTED_FORMAT_VERSIONS
from .locate import ImageLocation, find_image
from .report import build_image_manifest, describe_image, write_image_report
from .text import ImageText

__all__ = [
    'CodedTexts',
    'IMAGE_MAGIC',
    'Image',
    'ImageError',
    'ImageHeader',
    'ImageLocation',
    'ImageText',
    'NumberRanges',
    'SUPPORTED_FORMAT_VERSIONS',
    'SectionRange',
    'build_image_manifest',
    'describe_image',
    'find_image',
    'parse_header',
    'write_image_report',
]
