"""Discover and stage one cooked package from a file, archive or folder."""
from dataclasses import dataclass
import hashlib
import mmap
import os
from pathlib import Path
import stat

from atelier import jobs, mod_archive
from atelier.storage import PUBLICATION_PREFIX


CONTAINERS = ('.pak', '.utoc', '.ucas')
INPUTS = CONTAINERS + mod_archive.EXTENSIONS
_SIDE_FILES = CONTAINERS + ('.sig',)
_BLOCK = 1024 * 1024


@dataclass(frozen=True)
class Package:
    id: str
    name: str
    files: dict[str, str]
    archive: str | None = None
    signed: bool = False


def _regular_file(metadata):
    return (stat.S_ISREG(metadata.st_mode)
            and not getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def folder_inputs(source):
    """Return regular recognised files. A folder can mix archives and loose packages."""
    inputs = []
    remaining = mod_archive.MAX_ENTRIES
    for root, folders, files in os.walk(source, followlinks=False):
        jobs.checkpoint()
        remaining -= len(folders) + len(files)
        if remaining < 0:
            raise ValueError('The folder exceeds the Open Mod entry limit.')
        folders[:] = sorted(name for name in folders if not (
            name.startswith(PUBLICATION_PREFIX)
            or (folder := Path(root, name)).is_symlink() or folder.is_junction()))
        for name in files:
            path = Path(root, name)
            if path.suffix.lower() in INPUTS + ('.sig',) and _regular_file(path.lstat()):
                inputs.append(str(path))
    return sorted(inputs, key=lambda name: (name.casefold(), name))


def loose_files(source, *, include_non_regular=False):
    """Find loose companions, optionally including entries that block replacement."""
    path = Path(source)
    candidates = []
    with os.scandir(path.parent) as siblings:
        for sibling in siblings:
            name = Path(sibling.name)
            if (name.stem.casefold() == path.stem.casefold() and name.suffix.lower() in _SIDE_FILES
                    and (include_non_regular or _regular_file(sibling.stat(follow_symlinks=False)))):
                candidates.append(sibling.path)
    return sorted(candidates, key=lambda name: (name.casefold(), name))


def _archives(archive):
    seen = set()
    for name, _size, regular, _read in mod_archive.entries(archive):
        clean_name = name.replace('\\', '/')
        extension = os.path.splitext(clean_name)[1].lower()
        if not regular or extension not in _SIDE_FILES:
            continue
        parts = clean_name.split('/')
        if any(part in ('', '..') or ':' in part or any(ord(char) < 32 for char in part) for part in parts):
            raise ValueError('The archive contains an invalid container path.')
        clean_name = '/'.join(part for part in parts if part != '.')
        key = clean_name.casefold()
        if key in seen:
            raise ValueError('The archive contains conflicting container names.')
        seen.add(key)
        yield clean_name, name


def _packages(items, archive=None, prefix=''):
    groups = {}
    for name, path in items:
        stem, extension = os.path.splitext(name)
        extensions = groups.setdefault(stem.casefold(), {})
        if extension.lower() in extensions:
            raise ValueError('The source contains conflicting container names.')
        extensions[extension.lower()] = (name, path)
    for key, members in groups.items():
        signed = members.pop('.sig', None) is not None
        if not members:
            continue
        label = prefix + next(members[ext][0] for ext in ('.utoc', '.pak', '.ucas') if ext in members)
        identity = hashlib.sha256((prefix + key).encode('utf-8')).hexdigest()[:24]
        yield Package(identity, label, {ext: path for ext, (_name, path) in members.items()}, archive, signed)


def catalog(source, children=None):
    """Describe possible package sets without writing or unpacking their contents."""
    source = os.path.abspath(source)
    if os.path.isdir(source):
        children = folder_inputs(source) if children is None else children
        relative = lambda path: os.path.relpath(path, source).replace('\\', '/')
        loose = [(relative(path), path) for path in children if path.lower().endswith(_SIDE_FILES)]
        packages = list(_packages(loose))
        for archive in (path for path in children if path.lower().endswith(mod_archive.EXTENSIONS)):
            packages.extend(_packages(_archives(archive), archive, relative(archive) + ' / '))
            if len(packages) > mod_archive.MAX_ENTRIES:
                raise ValueError('The folder exceeds the Open Mod package limit.')
    elif source.lower().endswith(mod_archive.EXTENSIONS):
        packages = list(_packages(_archives(source), source))
    else:
        packages = list(_packages((os.path.basename(path), path) for path in loose_files(source)))
    return sorted(packages, key=lambda package: (package.name.casefold(), package.name))


def _file_blocks(stream):
    while block := stream.read(_BLOCK):
        yield block


def stage(package, destination):
    """Copy only the chosen companions using names controlled by Atelier."""
    destination = os.fspath(destination)
    os.makedirs(destination, exist_ok=True)
    written = {}
    total = 0

    def write(extension, size, blocks):
        nonlocal total
        if size < 0 or total + size > mod_archive.MAX_EXPANDED_BYTES:
            raise ValueError('The package exceeds the Open Mod size limit.')
        path = os.path.join(destination, 'package' + extension)
        copied = 0
        with open(path, 'xb') as output:
            for block in blocks:
                jobs.checkpoint()
                copied += len(block)
                if copied > size:
                    raise ValueError('A container exceeds its declared size.')
                output.write(block)
        if copied != size:
            raise ValueError('A container ended before its declared size.')
        total += copied
        written[extension] = path

    if package.archive:
        members = {name: extension for extension, name in package.files.items()}
        for name, size, regular, blocks in mod_archive.entries(package.archive):
            if regular and name in members:
                write(members[name], size, blocks())
    else:
        for extension, path in package.files.items():
            with open(path, 'rb') as stream:
                metadata = os.fstat(stream.fileno())
                if not _regular_file(metadata):
                    raise ValueError('A selected container must be a regular file.')
                write(extension, metadata.st_size, _file_blocks(stream))
    if written.keys() != package.files.keys():
        raise ValueError('The selected package changed. Choose the mod again.')
    return [written[extension] for extension in CONTAINERS if extension in written]


def password_problem(paths, unlock):
    """Check existing Atelier mod locks without loading entire containers into memory."""
    from atelier.handlers import modlock
    for path in paths:
        jobs.checkpoint()
        if not os.path.getsize(path):
            continue
        with open(path, 'rb') as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as content:
            start = content.find(modlock.TAG)
            if start < 0:
                continue
            start += len(modlock.TAG)
            end = content.find(modlock.TAG, start, start + _BLOCK)
            if end > start:
                try:
                    code = content[start:end].decode('utf-8')
                except UnicodeError:
                    continue
                if not modlock.verify(unlock, code):
                    return 'This mod is password-protected. Enter its password to open it.'
    return None
