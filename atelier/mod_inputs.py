# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Discover and stage one cooked package from a file, archive or folder."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import mmap
import os
from pathlib import Path
import re
import stat
import tempfile

from atelier import iostore_partitions, jobs, mod_archive
from atelier.storage import PUBLICATION_PREFIX, container_files, publication_scope, publish_files


CONTAINERS = ('.pak', '.utoc', '.ucas')
INPUTS = CONTAINERS + mod_archive.EXTENSIONS
_SIDE_FILES = CONTAINERS + ('.sig',)
_BLOCK = 1024 * 1024
_PARTITION = re.compile(r'(.+)(_s[1-9][0-9]*)')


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
    stem = path.stem.casefold()
    partition = _PARTITION.fullmatch(stem)
    family = partition[1] if partition else stem
    candidates = []
    with os.scandir(path.parent) as siblings:
        for sibling in siblings:
            name = Path(sibling.name)
            if (name.name.casefold().startswith((family + '.', family + '_s')) and name.suffix.lower() in _SIDE_FILES
                    and (include_non_regular or _regular_file(sibling.stat(follow_symlinks=False)))):
                candidates.append((name.name, sibling.path))
    grouped = list(grouped_files(candidates))
    owner = next((key for key, _, name, _ in grouped if name.casefold() == path.name.casefold()), None)
    return sorted((member for key, _, _, member in grouped if key == owner),
                  key=lambda name: (name.casefold(), name))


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


def grouped_files(items):
    """Yield (package stem, container suffix, name, path), including numbered IoStore payloads."""
    entries = [(name, path, *os.path.splitext(name.casefold())) for name, path in items]
    toc_stems = {stem for _, _, stem, suffix in entries if suffix == '.utoc'}
    for name, path, stem, suffix in entries:
        # A standalone mod may itself be called Skin_s1. Its own TOC wins.
        if suffix == '.ucas' and stem not in toc_stems:
            partition = _PARTITION.fullmatch(stem)
            if partition and partition[1] in toc_stems:
                stem, suffix = partition[1], partition[2] + suffix
        yield stem, suffix, name, path


def replacement_names(destination, names):
    """Include same-stem payloads in a filename review, even for loose audio."""
    names = list(names)
    stems = {name[:-4].casefold() for name in names if name.lower().endswith('.pak')}
    if not stems or not os.path.isdir(destination):
        return names
    seen = {os.path.normcase(name) for name in names}
    for stem, suffix, name, _ in grouped_files((name, None) for name in os.listdir(destination)):
        if (stem in stems and (suffix in ('.utoc', '.sig') or suffix.endswith('.ucas'))
                and os.path.normcase(name) not in seen):
            names.append(name)
    return names


def publish_mod(artifacts, destination, *, before_replace=None, verify_inputs=None, install=False):
    """Replace a reviewed mod as a set, including obsolete loose-PAK companions."""
    names = [os.path.basename(path) for path in artifacts]
    with publication_scope(destination, mod_targets=names if install else None):
        obsolete = [name for name in replacement_names(destination, names) if name not in names]
        if obsolete and (before_replace is None or any(
                name.lower().endswith('.sig') or not _regular_file(os.lstat(os.path.join(destination, name)))
                for name in obsolete)):
            raise ValueError('Existing mod companions need a separate filename. Choose Keep both or a new name.')

        def verify():
            if before_replace is not None:
                before_replace()
            if set(replacement_names(destination, names)) != set(names + obsolete):
                raise ValueError('The companion files changed. Review the filename again.')

        def verify_output():
            # The destination preimage has just changed. Independent project
            # dependencies must still match while the old files are recoverable.
            if verify_inputs is not None:
                verify_inputs()
            if set(replacement_names(destination, names)) != set(names):
                raise ValueError('The companion files changed. Review the filename again.')

        return publish_files(artifacts, destination, remove_names=obsolete, before_replace=verify,
                             recover_mod_only=install, verify_output=verify_output)


def _packages(items, archive=None, prefix=''):
    groups = {}
    for key, suffix, name, path in grouped_files(items):
        extensions = groups.setdefault(key, {})
        if suffix in extensions:
            raise ValueError('The source contains conflicting container names.')
        extensions[suffix] = (name, path)
    for key, members in groups.items():
        signed = members.pop('.sig', None) is not None
        if not members:
            continue
        label = prefix + next(members[ext][0] for ext in ('.utoc', '.pak', '.ucas') if ext in members)
        identity = hashlib.sha256((prefix + key).encode('utf-8')).hexdigest()[:24]
        partitions = sorted((key for key in members if key.startswith('_s')), key=lambda key: (len(key), key))
        files = {suffix: members[suffix][1] for suffix in (*CONTAINERS, *partitions) if suffix in members}
        yield Package(identity, label, files, archive, signed)


def catalog(source, children=None, *, archive_problem=None):
    """Describe possible package sets without writing or unpacking their contents."""
    source = os.path.abspath(source)
    if os.path.isdir(source):
        children = folder_inputs(source) if children is None else children
        relative = lambda path: os.path.relpath(path, source).replace('\\', '/')
        loose = [(relative(path), path) for path in children if path.lower().endswith(_SIDE_FILES)]
        packages = list(_packages(loose))
        for archive in (path for path in children if path.lower().endswith(mod_archive.EXTENSIONS)):
            try:
                group = list(_packages(_archives(archive), archive, relative(archive) + ' / '))
            except (OSError, ValueError, RuntimeError) as error:
                if archive_problem is None:
                    raise
                archive_problem(relative(archive), str(error))
                continue
            packages.extend(group)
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


def _check_partitions(toc, suffixes):
    # The native reader validates the complete TOC. For IoStore headers we can also
    # check that every declared partition is present, even one that no asset references.
    with open(toc, 'rb') as stream:
        header = stream.read(56)
    count = iostore_partitions.partition_count(header)
    if count is None:
        return
    slices = {suffix for suffix in suffixes if suffix.startswith('_s')}
    if '.ucas' not in suffixes or count != 1 + len(slices) or any(f'_s{i}.ucas' not in slices for i in range(1, count)):
        raise ValueError('The numbered UCAS files do not match the partitions listed in the TOC.')


@contextmanager
def native_input(container):
    """Provide the same container contents to retoc, which opens only one UCAS."""
    path = Path(container)
    if path.suffix.lower() == '.utoc':
        with path.open('rb') as source:
            count = iostore_partitions.partition_count(source.read(56))
        if count is not None and count > 1:
            package, = catalog(path)
            _check_partitions(path, package.files)
            parts = [Path(package.files['.ucas']), *(Path(package.files[f'_s{i}.ucas']) for i in range(1, count))]
            with tempfile.TemporaryDirectory(prefix='.atelier-partitions-', dir=path.parent) as scratch:
                target = Path(scratch, path.name)
                iostore_partitions.join(path, parts, target, mod_archive.MAX_EXPANDED_BYTES)
                yield str(target)
            return
    yield str(path)


def output_members(artifacts):
    """Return a complete output set keyed by the suffix relative to its original stem."""
    packages = list(_packages((Path(path).name, os.fspath(path)) for path in artifacts))
    if len(packages) != 1:
        raise ValueError('Replacement requires one complete repaired package.')
    files = {suffix: Path(path) for suffix, path in packages[0].files.items()}
    if files.keys() != {'.pak'}:
        if not set(CONTAINERS) <= files.keys():
            raise ValueError('Replacement requires a complete repaired package.')
        _check_partitions(files['.utoc'], files)
    return files


def iostore_outputs(base):
    """Include all files written by the packer, including any secondary payloads."""
    required = container_files(os.fspath(base))
    package, = catalog(required[0])
    paths = list(package.files.values())
    output_members(paths)
    if any(not os.path.getsize(path) for path in paths):
        raise ValueError('The packer produced an empty IoStore partition.')
    return paths


def publish_outputs(artifacts, destination):
    """Publish a repatched copy and remove obsolete payloads of the same output."""
    files = output_members(artifacts)
    if '.utoc' not in files:
        return publish_files(artifacts, destination)
    with publication_scope(destination):
        existing_toc = Path(destination, files['.utoc'].name)
        old = catalog(existing_toc)[0].files if existing_toc.is_file() else {}
        if old:
            _check_partitions(old['.utoc'], old)
        obsolete = [Path(path).name for key, path in old.items() if key.startswith('_s') and key not in files]
        neighbours = {child.name.casefold() for child in existing_toc.parent.iterdir()} if existing_toc.parent.is_dir() else set()
        for key, path in files.items():
            if key.startswith('_s') and (path.with_suffix('.utoc').name.casefold() in neighbours
                                         or (key not in old and path.name.casefold() in neighbours)):
                raise ValueError('A numbered UCAS file would overlap a separate mod in the export folder.')
        return publish_files(artifacts, destination, remove_names=obsolete)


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
    if '.utoc' in written:
        _check_partitions(written['.utoc'], written)
    return [written[suffix] for suffix in package.files]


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
