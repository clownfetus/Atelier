# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read container entries from ZIP, 7z and RAR as bounded byte streams."""
from contextlib import contextmanager
import ctypes as C
from ctypes.util import find_library
import functools
import ntpath
import os
import stat
import zipfile
import zlib

from atelier import jobs


EXTENSIONS = ('.zip', '.7z', '.rar')
MAX_ENTRIES = 8192
MAX_EXPANDED_BYTES = 16 * 1024**3
MAX_MEMBER_BYTES = 8 * 1024**3
MAX_COMPRESSION_RATIO = 500
_BLOCK = 1024 * 1024
_MAX_ZIP_DIRECTORY = 8 * _BLOCK
_ZIP_ERRORS = (zipfile.BadZipFile, EOFError, NotImplementedError, UnicodeError, zlib.error)


class _BoundedZipStream:
    """Bound the ZIP central directory before zipfile creates its entry list."""

    def __init__(self, stream):
        self.stream = stream

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def read(self, size=-1):
        if size < 0:
            offset = self.stream.tell()
            size = self.stream.seek(0, os.SEEK_END) - offset
            self.stream.seek(offset)
        if size > _MAX_ZIP_DIRECTORY:
            raise ValueError('The ZIP directory exceeds the Open Mod limit.')
        return self.stream.read(size)


def member_parts(name):
    """Normalise archive paths consistently on Windows and Linux."""
    parts = name.replace('\\', '/').removesuffix('/').split('/')
    if (len(parts) > 32 or any(not p or p == '..' or ':' in p or ntpath.isreserved(p) for p in parts)
            or parts[-1] == '.'):
        raise ValueError('The archive contains an invalid file path.')
    return tuple(p for p in parts if p != '.')


class ImportBudget:
    """One operation can consume several archives. Check declarations and actual reads separately."""

    def __init__(self, total, member=None):
        self.limit = total
        self.member = min(total, MAX_MEMBER_BYTES, member if member is not None else total)
        self.count = self.declared = self.actual = 0

    def reserve(self, size=0):
        self.count += 1
        self.declared += size
        if self.count > MAX_ENTRIES or not 0 <= size <= self.member or self.declared > self.limit:
            raise ValueError('The import exceeds the file count or size limit.')

    def inspect(self, archive):
        seen = set()
        for entry in archive.infolist():
            self.reserve(entry.file_size)
            if entry.flag_bits & 0x41:
                raise ValueError('The ZIP is password-protected. Extract it before opening the mod.')
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError('The ZIP uses an unsupported compression method.')
            if entry.file_size > entry.compress_size * MAX_COMPRESSION_RATIO:
                raise ValueError('The ZIP exceeds the compression ratio limit.')
            directory = (entry.is_dir() and not entry.file_size
                         and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFDIR)
                         and not entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            if not directory and not regular_zip_member(entry):
                raise ValueError('The ZIP contains a link or special file.')
            key = '/'.join(member_parts(entry.orig_filename)).casefold()
            if key in seen:
                raise ValueError('The ZIP contains conflicting file names.')
            seen.add(key)

    def blocks(self, stream, expected=None):
        size = 0
        while block := stream.read(_BLOCK):
            jobs.checkpoint()
            size += len(block)
            self.actual += len(block)
            if size > self.member or self.actual > self.limit or (expected is not None and size > expected):
                raise ValueError('An imported file exceeds its size limit.')
            yield block
        if expected is not None and size != expected:
            raise ValueError('An imported file ended before its declared size.')


@contextmanager
def open_zip(path, *, budget=None):
    if os.path.getsize(path) > MAX_EXPANDED_BYTES:
        raise ValueError('The archive exceeds the Open Mod size limit.')
    try:
        with open(path, 'rb') as stream, zipfile.ZipFile(_BoundedZipStream(stream)) as archive:
            (budget or ImportBudget(MAX_EXPANDED_BYTES)).inspect(archive)
            yield archive
    except _ZIP_ERRORS as error:
        raise ValueError('Atelier could not read the ZIP. ' + str(error)) from error


def regular_zip_member(entry):
    mode = stat.S_IFMT(entry.external_attr >> 16)
    return (mode in (0, stat.S_IFREG) and not entry.is_dir()
            and not entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _zip_entries(path):
    budget = ImportBudget(MAX_EXPANDED_BYTES)
    with open_zip(path, budget=budget) as archive:
        for entry in archive.infolist():
            def blocks():
                # This iterator is consumed by the caller, outside open_zip's
                # exception handler while the archive generator is suspended.
                try:
                    with archive.open(entry) as member:
                        yield from budget.blocks(member, entry.file_size)
                except _ZIP_ERRORS as error:
                    raise ValueError('Atelier could not read a container in the ZIP. ' + str(error)) from error

            yield entry.orig_filename, entry.file_size, regular_zip_member(entry), blocks


@functools.cache
def _libarchive():
    if os.name == 'nt':
        library = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'archiveint.dll')
    else:
        library = find_library('archive')
    pointer, integer = C.c_void_p, C.c_int
    functions = {
        'archive_read_new': (pointer,),
        'archive_read_support_format_7zip': (integer, pointer),
        'archive_read_support_format_rar': (integer, pointer),
        'archive_read_support_format_rar5': (integer, pointer),
        'archive_read_open_filename_w': (integer, pointer, C.c_wchar_p, C.c_size_t),
        'archive_read_next_header': (integer, pointer, C.POINTER(pointer)),
        'archive_read_data': (C.c_ssize_t, pointer, pointer, C.c_size_t),
        'archive_read_free': (integer, pointer),
        'archive_error_string': (C.c_char_p, pointer),
        'archive_entry_pathname_utf8': (C.c_char_p, pointer),
        'archive_entry_filetype': (C.c_uint, pointer),
        'archive_entry_size': (C.c_int64, pointer),
        'archive_entry_hardlink': (C.c_char_p, pointer),
    }
    try:
        if not library:
            raise OSError('libarchive was not found')
        archive = C.CDLL(library)
        for name, (result, *arguments) in functions.items():
            function = getattr(archive, name)
            function.restype, function.argtypes = result, arguments
    except (OSError, AttributeError) as error:
        raise ValueError('The system archive reader is unavailable. Extract the 7z or RAR first.') from error
    return archive


@contextmanager
def _native_reader(path):
    archive = _libarchive()
    handle = archive.archive_read_new()
    if not handle:
        raise ValueError('Atelier could not initialise the system archive reader.')

    def check(result):
        if result >= 0:
            return result
        detail = archive.archive_error_string(handle)
        message = detail.decode('utf-8', 'replace') if detail else 'archive reader error'
        raise ValueError('Atelier could not read the archive. ' + message)

    try:
        suffix = os.path.splitext(path)[1].lower()
        if suffix == '.7z':
            check(archive.archive_read_support_format_7zip(handle))
        else:
            check(archive.archive_read_support_format_rar(handle))
            check(archive.archive_read_support_format_rar5(handle))
        check(archive.archive_read_open_filename_w(handle, path, _BLOCK))
        yield archive, handle, check
    finally:
        archive.archive_read_free(handle)


def _native_entries(path):
    with _native_reader(path) as (archive, handle, check):
        entry = C.c_void_p()
        buffer = C.create_string_buffer(_BLOCK)
        while check(archive.archive_read_next_header(handle, C.byref(entry))) == 0:
            name = archive.archive_entry_pathname_utf8(entry)
            if not name:
                raise ValueError('The archive contains an unreadable file name.')
            regular = (archive.archive_entry_filetype(entry) == stat.S_IFREG
                       and not archive.archive_entry_hardlink(entry))

            def blocks():
                while count := check(archive.archive_read_data(handle, buffer, len(buffer))):
                    yield buffer[:count]

            yield name.decode('utf-8'), archive.archive_entry_size(entry), regular, blocks


def entries(path):
    """Yield each entry with its stream factory. Consume the stream before the next entry."""
    if os.path.getsize(path) > MAX_EXPANDED_BYTES:
        raise ValueError('The archive exceeds the Open Mod size limit.')
    read = _zip_entries if path.lower().endswith('.zip') else _native_entries
    total = 0
    try:
        for count, (name, size, regular, blocks) in enumerate(read(path), start=1):
            jobs.checkpoint()
            total += max(0, size)
            if count > MAX_ENTRIES or total > MAX_EXPANDED_BYTES:
                raise ValueError('The archive exceeds the Open Mod extraction limit.')
            yield name, size, regular, blocks
    except (zipfile.BadZipFile, EOFError, NotImplementedError, UnicodeError) as error:
        raise ValueError('Atelier could not read the mod archive. ' + str(error)) from error
