"""
The AArch64 parts of a `ProgramContext`.

`configure` replaces the parts of a context whose x86-64 forms assume a shared
code prefix or 16 KiB pages: the stub map, which knows the copies of shared
code; the site names, read with the page layout of the target; the instance
layout constants; and the classifier of unlisted stubs. The rest of the
context, the function, module, object and string tables, is the same for both
architectures. `instance_names` builds the namer of instance words on first use.
"""

from ...sites import ARM64_LINUX_LAYOUT, X86_64_LAYOUT, SiteNames
from ..patterns import Patterns
from .instance import InstanceNames, engine_tables_for
from .leaves import Arm64Leaves
from .stubs import Arm64StubMap

ELF_MAGIC = b'\x7fELF'


def is_linux(data):
    """
    Whether an executable is an ELF file, the container of Linux builds.

    Args:
        data (bytes|mmap): The whole executable.

    Returns:
        bool: True for ELF.
    """
    return bytes(data[:4]) == ELF_MAGIC


def configure(context):
    """
    Set up the AArch64 tables of a context.

    Args:
        context (ProgramContext): A context whose image, code, text and program tables are read.
    """
    image = context.image
    linux = is_linux(image.data)
    context.stubs = Arm64StubMap(image, context.code)
    context.end_of_shared_code = context.stubs.end_of_shared_code
    context.sites = SiteNames(image, context.text, ARM64_LINUX_LAYOUT if linux else X86_64_LAYOUT)
    context.instance_tables = engine_tables_for(context.stubs.tables, linux)
    context.cached['leaves'] = Arm64Leaves(image, context.code, context.stubs, context.instance_tables)


def instance_names(context):
    """
    The namer of the instance words of an AArch64 context, built on first use.

    Args:
        context (ProgramContext): A context set up by `configure`.

    Returns:
        InstanceNames: The namer.
    """
    return context.lazy('instance_names', lambda: InstanceNames(
        context.instance_tables,
        Patterns(context.image, context.program_tables, context.text),
        context.sites,
    ))
