"""
Download every platform build of one Claude Code release, for testing.

Builds come from the public release bucket the official installer uses. Each
download is checked against the SHA-256 the release manifest lists, and files
already present with the right checksum are kept.
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
import sys
import urllib.request

RELEASES = 'https://downloads.claude.ai/claude-code-releases'
CHUNK = 1 << 20
USER_AGENT = 'unbuned-fetch/1.0'


def fetch_text(url):
    """
    Read a small text resource.

    Args:
        url (str): Resource URL.

    Returns:
        str: The body, stripped.
    """
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode('utf-8').strip()


def sha256_of(path):
    """
    SHA-256 of a file.

    Args:
        path (str): File path.

    Returns:
        str: Hex digest.
    """
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b''):
            digest.update(chunk)
    return digest.hexdigest()


def download(url, path, checksum):
    """
    Download a file and verify it.

    Args:
        url (str): Source URL.
        path (str): Destination path.
        checksum (str): Expected SHA-256 hex digest.

    Returns:
        str: `kept`, `downloaded` or `mismatch`.
    """
    if os.path.exists(path) and sha256_of(path) == checksum:
        return 'kept'
    partial = path + '.part'
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    digest = hashlib.sha256()
    with urllib.request.urlopen(request, timeout=120) as response, open(partial, 'wb') as handle:
        for chunk in iter(lambda: response.read(CHUNK), b''):
            digest.update(chunk)
            handle.write(chunk)
    if digest.hexdigest() != checksum:
        os.remove(partial)
        return 'mismatch'
    os.replace(partial, path)
    return 'downloaded'


def fetch_release(version, directory, platforms=None, jobs=4):
    """
    Download the builds of one release.

    Args:
        version (str): Release version, or `latest`.
        directory (str): Directory that receives `<version>/<platform>/claude[.exe]`.
        platforms (list): Platforms to fetch; all in the manifest when None.
        jobs (int): Parallel downloads.

    Returns:
        dict: Platform to outcome.
    """
    if version == 'latest':
        version = fetch_text('{}/latest'.format(RELEASES))
    manifest = json.loads(fetch_text('{}/{}/manifest.json'.format(RELEASES, version)))
    entries = manifest['platforms']
    chosen = platforms or sorted(entries)
    outcomes = {}
    tasks = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for platform in chosen:
            entry = entries.get(platform)
            if entry is None:
                outcomes[platform] = 'absent'
                continue
            name = 'claude.exe' if platform.startswith('win32') else 'claude'
            target = os.path.join(directory, version, platform)
            os.makedirs(target, exist_ok=True)
            url = '{}/{}/{}/{}'.format(RELEASES, version, platform, name)
            tasks[pool.submit(download, url, os.path.join(target, name), entry['checksum'])] = platform
        for future in concurrent.futures.as_completed(tasks):
            platform = tasks[future]
            try:
                outcomes[platform] = future.result()
            except OSError as error:
                outcomes[platform] = 'failed: {}'.format(error)
    return outcomes


def main(argv=None):
    """
    Command line entry point.

    Args:
        argv (list): Arguments, from sys.argv when None.

    Returns:
        int: Exit status.
    """
    parser = argparse.ArgumentParser(description='Download every platform build of a Claude Code release.')
    parser.add_argument('directory', help='Directory to download into')
    parser.add_argument('--version', default='latest', help='Release version (default: latest)')
    parser.add_argument('--platform', action='append', dest='platforms', help='Platform to fetch; repeatable')
    parser.add_argument('--jobs', type=int, default=4, help='Parallel downloads')
    args = parser.parse_args(argv)
    outcomes = fetch_release(args.version, args.directory, args.platforms, args.jobs)
    for platform in sorted(outcomes):
        print('{}: {}'.format(platform, outcomes[platform]))
    return 0 if all(outcome in ('kept', 'downloaded') for outcome in outcomes.values()) else 1


if __name__ == '__main__':
    sys.exit(main())
