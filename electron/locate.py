"""
Find the asar archives of an Electron application.

The input can be an `.asar` file, the application's executable, its install
folder or its `resources` folder. Electron keeps archives in `resources`
next to the executable, and some installers add an `app` folder above it.
"""

import os

ARCHIVE_EXTENSION = '.asar'
RESOURCE_FOLDERS = ('resources', os.path.join('app', 'resources'), os.path.join('Contents', 'Resources'))


def archives_in(folder):
    """
    The archives directly inside a folder.

    Args:
        folder (str): The folder.

    Returns:
        list: Paths of `.asar` files, sorted.
    """
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(os.path.join(folder, name) for name in names
                  if name.lower().endswith(ARCHIVE_EXTENSION) and os.path.isfile(os.path.join(folder, name)))


def find_archives(path):
    """
    The archives of the application an input names.

    Args:
        path (str): An `.asar` file, an executable, an install folder or a resources folder.

    Returns:
        list: Paths of the archives, empty when the input is not an Electron application.
    """
    if os.path.isfile(path):
        if path.lower().endswith(ARCHIVE_EXTENSION):
            return [os.path.abspath(path)]
        folder = os.path.dirname(os.path.abspath(path))
    elif os.path.isdir(path):
        folder = os.path.abspath(path)
    else:
        return []
    found = archives_in(folder)
    if found:
        return found
    for relative in RESOURCE_FOLDERS:
        found = archives_in(os.path.join(folder, relative))
        if found:
            return found
    return []
