"""
Describe an image and write what it holds to disk.
"""

import json
from pathlib import Path

from .text import ImageText


def escape_line(text):
    """
    Escape a text so that it fills exactly one line.

    Args:
        text (str): Text to escape.

    Returns:
        str: The text with quotes, backslashes and control characters escaped.
    """
    return json.dumps(text, ensure_ascii=False)[1:-1]


def encode_text(text):
    """
    Encode text as UTF-8, writing any lone surrogate as a `\\u` escape.

    Inside a JSON string that escape reads back as the same code unit.

    Args:
        text (str): Text to encode.

    Returns:
        bytes: The UTF-8 bytes.
    """
    return text.encode('utf-8', 'backslashreplace')


def build_image_manifest(image, location=None, container=None):
    """
    Describe an image as plain data.

    Args:
        image (Image): The image.
        location (ImageLocation|None): Where the image was found.
        container (Section|None): The executable section that holds the graph.

    Returns:
        dict: JSON-serialisable description.
    """
    header = image.header
    manifest = {
        'format': 'BUNAOT01',
        'format_version': header.format_version,
        'supported_version': image.is_supported_version,
        'position_independent': image.is_position_independent,
        'image_offset': image.offset,
        'size': header.size,
        'identity': header.identity.hex(),
        'stamp': '{:016x}'.format(header.stamp),
        'code_offset': header.code_offset,
        'code_size': header.code_size,
        'executable_size': header.executable_size,
        'address': header.address,
        'function_count': header.function_count,
        'flags': image.flag_names(),
        'code': header.code._asdict(),
        'numbers': header.numbers._asdict(),
        'sections': [
            {'name': name, 'offset': section.offset, 'size': section.size}
            for name, section in header.sections.items()
        ],
    }
    if location is not None:
        manifest['found_by'] = location.found_by
    if container is not None:
        manifest['container'] = {
            'format': container.container,
            'name': container.name,
            'offset': container.file_offset,
            'size': container.size,
        }
    return manifest


def describe_image(image, location=None, container=None, source_size=None):
    """
    Describe an image for a reader.

    Args:
        image (Image): The image.
        location (ImageLocation|None): Where the image was found.
        container (Section|None): The executable section that holds the graph.
        source_size (int|None): Size of the executable in bytes.

    Returns:
        str: Multi-line report.
    """
    header = image.header
    numbers = header.numbers
    lines = []
    if container is not None:
        lines.append("Container: {} ({} section, {} bytes at offset {})".format(
            container.container, container.name, container.size, container.file_offset,
        ))
    if source_size is not None:
        lines.append("Executable: {} bytes".format(source_size))
    lines.append("AOT image: BUNAOT01 format {}{}, {} bytes at offset {}{}".format(
        header.format_version,
        '' if image.is_supported_version else ' (unverified version)',
        header.size,
        image.offset,
        ' (found by {})'.format(location.found_by) if location is not None else '',
    ))
    lines.append("Machine code: {} bytes at image offset {}".format(header.code_size, header.code_offset))
    lines.append("Compiled functions: {}".format(header.function_count))
    lines.append("Strings: {} identifiers, {} string words, {} coded texts".format(
        numbers.end_of_identifiers, numbers.number_of_string_words, numbers.number_of_coded_texts,
    ))
    lines.append("Layout: {}".format('position independent' if image.is_position_independent else 'absolute'))
    lines.append("Flags: {}".format(', '.join(image.flag_names()) or 'none'))
    if image.has_flag('IsObfuscated'):
        lines.append("Obfuscated: function names and source positions are left out of the image")
    return '\n'.join(lines)


def write_json(path, value):
    """
    Write a value as indented UTF-8 JSON.

    Args:
        path (Path): Destination file.
        value (object): JSON-serialisable value.
    """
    with open(str(path), 'wb') as handle:
        handle.write(encode_text(json.dumps(value, ensure_ascii=False, indent=1)))
        handle.write(b'\n')


def write_image_report(image, output_dir, location=None, container=None):
    """
    Write the description and the decoded tables of an image.

    Files written into `output_dir`:

    * `image.json`: header, flags, number ranges and section table;
    * `strings.json` and `strings.txt`: every string number with its storage
      kind and text;
    * `identifiers.json`: every identifier with its property key kind;
    * `string-constants.json`: every string constant that code loads by number.

    Args:
        image (Image): The image.
        output_dir (str|Path): Destination directory, created when missing.
        location (ImageLocation|None): Where the image was found.
        container (Section|None): The executable section that holds the graph.

    Returns:
        list: Paths of the files written.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    text = ImageText(image)
    strings = list(text.strings())

    manifest_path = output_dir / 'image.json'
    write_json(manifest_path, build_image_manifest(image, location, container))

    strings_path = output_dir / 'strings.json'
    write_json(strings_path, [
        {'id': entry.number, 'kind': entry.kind, 'text': entry.text} for entry in strings
    ])

    lines_path = output_dir / 'strings.txt'
    with open(str(lines_path), 'wb') as handle:
        for entry in strings:
            if entry.text is not None:
                handle.write(encode_text('{}\t{}\t{}\n'.format(entry.number, entry.kind, escape_line(entry.text))))

    identifiers_path = output_dir / 'identifiers.json'
    write_json(identifiers_path, [
        {'id': entry.number, 'kind': entry.kind, 'detail': entry.detail, 'text': entry.text}
        for entry in text.identifiers()
    ])

    constants_path = output_dir / 'string-constants.json'
    write_json(constants_path, [
        {'id': entry.number, 'kind': entry.kind, 'text': entry.text}
        for entry in text.string_constants()
    ])

    return [manifest_path, strings_path, lines_path, identifiers_path, constants_path]
