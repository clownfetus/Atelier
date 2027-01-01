# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""List a legacy (non-IoStore) .pak's files before anything extracts it.

Mods that are only a .pak carry loose files the game reads directly: config overrides, Wwise sound
banks, older cooked assets. Atelier's hardened container tool reads IoStore only, and the upstream
one that reads paks writes whatever paths an archive names. So the pak's own index is read here
first (UE5 pak versions 8 to 11, with an optionally encrypted index), every name is checked, and
extraction runs only when each file would land inside the output folder.

A pak whose directory index was removed lists no file names. Repair can rebuild that index when
each retained path hash has a unique match in the local game catalogue.
"""
import hashlib
import os
import struct

import io_lib

MAGIC = 0x5A6F12E1
_NAMES = 5                       # compression method names in a v8+ footer
_FOOTER = 16 + 1 + 4 + 4 + 8 + 8 + 20 + _NAMES * 32


class PakError(ValueError):
    pass


class RecoveryUnavailable(PakError):
    pass


class _Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        if n < 0 or self.at + n > len(self.data):
            raise PakError('The pak index is truncated.')
        chunk = self.data[self.at:self.at + n]
        self.at += n
        return chunk

    def u32(self):
        return struct.unpack('<I', self.take(4))[0]

    def i32(self):
        return struct.unpack('<i', self.take(4))[0]

    def fstring(self):
        n = self.i32()
        if n == 0:
            return ''
        if abs(n) > 4096:
            raise PakError('The pak index has an unreadable name.')
        if n > 0:
            return self.take(n).rstrip(b'\0').decode('latin-1')
        return self.take(-n * 2).decode('utf-16-le').rstrip('\0')


def _align(n):
    return (n + 15) & ~15


def _swap(data):
    """Reverse the bytes of each 4-byte word."""
    return b''.join(data[i:i + 4][::-1] for i in range(0, len(data), 4))


# Paks built for Marvel Rivals encrypt their index with the game key in the word-swapped form: the
# key and the data both have each 4-byte word reversed around AES. IoStore containers use plain AES.
# The index says which applies: its mount point decrypts to readable text only under the right one.
_CIPHERS = {
    'plain': lambda data: io_lib.aes_decrypt(data),
    'swapped': lambda data: _swap(io_lib.aes_decrypt(_swap(data), _swap(io_lib.AES_KEY))),
}


def _mount_reads(index):
    try:
        n = struct.unpack_from('<i', index)[0]
        return 0 < n <= 1024 and index[3 + n:4 + n] == b'\0' and index[4:3 + n].decode('ascii').isprintable()
    except (struct.error, UnicodeDecodeError):
        return False


class Pak:
    """A pak's mount point, its file count and the names its directory index gives."""

    def __init__(self, path, *, index_limit=None):
        self.path = path
        self.index_limit = index_limit
        self.size = os.path.getsize(path)
        with open(path, 'rb') as stream:
            stream.seek(max(0, self.size - _FOOTER - 64))
            tail = stream.read()
        at = len(tail) - _FOOTER + 17
        if tail[at:at + 4] != struct.pack('<I', MAGIC):
            at = tail.rfind(struct.pack('<I', MAGIC))
        if at < 17:
            raise PakError('This is not a pak file Atelier can read.')
        self.encrypted_index = tail[at - 1] != 0
        self.footer = tail[at - 17:]
        self.version, self.primary_offset, self.primary_size = struct.unpack_from('<iqq', tail, at + 4)
        if not 8 <= self.version <= 11:
            raise PakError('This pak uses version %d, which Atelier cannot read.' % self.version)
        self.cipher = 'plain'
        data = self._block(self.primary_offset, self.primary_size)
        if self.encrypted_index and not _mount_reads(data):
            self.cipher = 'swapped'
            data = self._block(self.primary_offset, self.primary_size)
            if not _mount_reads(data):
                raise PakError('This pak is encrypted with a key Atelier does not have.')
        index = _Reader(data)
        self.mount = index.fstring()
        self.count = index.i32()
        self.path_seed = struct.unpack('<Q', index.take(8))[0]
        self.hash_descriptor = None
        if index.u32():                                # path hash index: hashes, not names
            self.hash_descriptor = struct.unpack('<qq20s', index.take(36))
        self.directory_field = index.at
        self.directory_descriptor = None
        self.names = []
        self.entries = {}
        if index.u32():
            self.directory_descriptor = struct.unpack('<qq20s', index.take(36))
            dir_offset, dir_size, _ = self.directory_descriptor
            names = _Reader(self._block(dir_offset, dir_size))
            for _ in range(names.i32()):
                folder = names.fstring()
                for _ in range(names.i32()):
                    name = (folder + names.fstring()).lstrip('/')
                    self.names.append(name)
                    self.entries[name] = names.i32()
        self.primary = data
        self.entry_field = index.at

    def _block(self, offset, size):
        read_size = _align(size) if self.encrypted_index else size
        if not (0 < size <= self.size and 0 <= offset <= self.size - read_size):
            raise PakError('The pak index is outside the file.')
        if self.index_limit is not None and read_size > self.index_limit:
            raise PakError('The pak index exceeds the file repair limit.')
        with open(self.path, 'rb') as stream:
            stream.seek(offset)
            data = stream.read(read_size)
        if len(data) != read_size:
            raise PakError('The pak index is truncated.')
        if self.encrypted_index:
            data = _CIPHERS[self.cipher](data)
        return data[:size]


def _index_digest(data):
    return hashlib.sha1(data).digest()


class DirectoryRepair:
    """Rebuild one missing UE5 v11 directory from its surviving path hash index."""

    def __init__(self, pak):
        from atelier.handlers.wwise_pak import _decode_encoded_entry, _entry_header_size

        if pak.version != 11 or len(pak.footer) != _FOOTER or not pak.hash_descriptor:
            raise RecoveryUnavailable('This pak has no supported path hash index.')
        if pak.count < 1 or pak.names:
            raise RecoveryUnavailable('This pak already has a readable file list or contains no files.')
        self.pak = pak
        hash_offset, hash_size, digest = pak.hash_descriptor
        hashes = pak._block(hash_offset, hash_size)
        if _index_digest(hashes) != digest or _index_digest(pak.primary) != pak.footer[41:61]:
            raise PakError('The pak index failed its integrity check.')
        reader = _Reader(hashes)
        if reader.i32() != pak.count or pak.count > (len(hashes) - 4) // 12:
            raise RecoveryUnavailable('The path hash index does not identify every file in this pak.')
        self.locations = dict(struct.unpack('<Qi', reader.take(12)) for _ in range(pak.count))
        if len(self.locations) != pak.count or len(set(self.locations.values())) != pak.count:
            raise RecoveryUnavailable('The pak contains ambiguous path hash entries.')

        index_parts = [(pak.primary_offset, pak.primary_size), (hash_offset, hash_size)]
        if pak.directory_descriptor is not None:
            index_parts.append(pak.directory_descriptor[:2])
        self.payload_end = min(offset for offset, _ in index_parts)
        self.index_end = self.payload_end
        for offset, size in sorted(index_parts):
            if offset < self.index_end:
                raise PakError('The pak index blocks overlap.')
            self.index_end = offset + (_align(size) if pak.encrypted_index else size)
        if self.index_end > pak.size - _FOOTER:
            raise PakError('The pak index overlaps the footer.')

        entries = _Reader(pak.primary[pak.entry_field:])
        encoded = entries.take(entries.i32())
        if entries.i32() or any(loc < 0 or loc >= len(encoded) for loc in self.locations.values()):
            raise RecoveryUnavailable('This pak uses directory entries Atelier cannot restore.')
        self.entry_data = entries.data[:entries.at]
        try:
            for loc in self.locations.values():
                meta = _decode_encoded_entry(encoded, loc)
                method = meta["comp_method"]
                if method > _NAMES or (method and not meta["blocks"]):
                    raise PakError('The pak contains an unreadable payload entry.')
                header = _entry_header_size(pak.version, method, len(meta["blocks"]))
                size = meta["blocks"][-1][1] if method else meta["comp_size"]
                if meta["encrypted"]:
                    size = _align(size)
                if not 0 <= meta["offset"] + header + size <= self.payload_end:
                    raise PakError('The pak payload is outside the data area.')
        except struct.error as exc:
            raise PakError('The pak contains an unreadable payload entry.') from exc

    def names_from(self, catalogue, checkpoint):
        from atelier.handlers.wwise_pak import _fnv1a_64_path_hash

        prefix = self.pak.mount.replace('\\', '/').removeprefix('../../../').strip('/')
        if prefix and safe_parts(prefix) != prefix.split('/'):
            raise RecoveryUnavailable('The pak has an unsupported mount point.')
        names = {}
        for number, mounted in enumerate(catalogue):
            if number % 256 == 0:
                checkpoint()
            if prefix and not mounted.lower().startswith(prefix.lower() + '/'):
                continue
            name = mounted[len(prefix) + 1:] if prefix else mounted
            if (safe_parts(name) != name.split('/') or '\\' in name
                    or any(c in '<>"|?*' or ord(c) == 127 for c in name)
                    or any(part.endswith((' ', '.')) for part in name.split('/'))):
                continue
            path_hash = _fnv1a_64_path_hash(name, self.pak.path_seed)
            if path_hash not in self.locations:
                continue
            previous = names.setdefault(path_hash, name)
            if previous != name:
                raise RecoveryUnavailable('More than one game path matches a file in this pak.')
        if len(names) != self.pak.count:
            raise RecoveryUnavailable(
                f'Found {len(names)} of {self.pak.count} file names in the installed game.')
        return tuple(sorted((name, self.locations[path_hash]) for path_hash, name in names.items()))

    def _serialise_block(self, payload):
        if not self.pak.encrypted_index:
            return payload, _index_digest(payload)
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        padded = payload.ljust(_align(len(payload)), b'\0')
        swapped = self.pak.cipher == 'swapped'
        key = _swap(io_lib.AES_KEY) if swapped else io_lib.AES_KEY
        encrypt = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        encrypted = encrypt.update(_swap(padded) if swapped else padded) + encrypt.finalize()
        return (_swap(encrypted) if swapped else encrypted), _index_digest(padded)

    def write(self, target, names, checkpoint):
        from atelier.handlers.wwise_pak import _pack_fstring

        directories = {}
        for name, loc in names:
            folder, separator, filename = name.rpartition('/')
            directories.setdefault(folder + '/' if separator else '/', []).append((filename, loc))
            while folder:
                folder = folder.rpartition('/')[0]
                directories.setdefault(folder + '/' if folder else '/', [])
        directory = bytearray(struct.pack('<i', len(directories)))
        for folder, files in sorted(directories.items()):
            directory.extend(_pack_fstring(folder) + struct.pack('<i', len(files)))
            for filename, loc in files:
                directory.extend(_pack_fstring(filename) + struct.pack('<i', loc))
        directory_block, directory_digest = self._serialise_block(bytes(directory))

        pak = self.pak
        if pak.index_limit is not None and len(directory_block) > pak.index_limit:
            raise RecoveryUnavailable('The restored pak index exceeds the file repair limit.')
        # The original entries keep their offsets and payload bytes. The restored directory
        # takes the place of the missing one, and the existing secondary index moves with it.
        prefix = pak.primary[:pak.directory_field - 36]
        primary_len = len(prefix) + 36 + 40 + len(self.entry_data)
        if pak.encrypted_index:
            primary_len = _align(primary_len)
        new_hash_offset = self.payload_end + primary_len
        hash_offset, hash_size, hash_digest = pak.hash_descriptor
        hash_size_on_disk = _align(hash_size) if pak.encrypted_index else hash_size
        new_directory_offset = new_hash_offset + hash_size_on_disk
        primary = (prefix + struct.pack('<qq20s', new_hash_offset, hash_size, hash_digest)
                   + struct.pack('<Iqq20s', 1, new_directory_offset, len(directory_block), directory_digest)
                   + self.entry_data)
        primary_block, primary_digest = self._serialise_block(primary)
        footer = bytearray(pak.footer)
        struct.pack_into('<qq20s', footer, 25, self.payload_end, len(primary_block), primary_digest)
        with open(pak.path, 'rb') as source:
            self._copy(source, target, self.payload_end, checkpoint)
            target.write(primary_block)
            source.seek(hash_offset)
            self._copy(source, target, hash_size_on_disk, checkpoint)
            target.write(directory_block)
            source.seek(self.index_end)
            self._copy(source, target, pak.size - _FOOTER - self.index_end, checkpoint)
        target.write(footer)

    @staticmethod
    def _copy(source, target, length, checkpoint):
        while length:
            checkpoint()
            data = source.read(min(length, 1024 * 1024))
            if not data:
                raise PakError('The pak ended while its index was being restored.')
            target.write(data)
            length -= len(data)


def safe_parts(name):
    """The path's folders and file name, or None when it could leave the output folder."""
    parts = [p for p in name.replace('\\', '/').split('/') if p not in ('', '.')]
    if not parts or any(p == '..' or ':' in p or any(ord(c) < 32 for c in p) for p in parts):
        return None
    return parts


def check(path):
    """(names, problem). names are the files extraction may write; problem explains why not."""
    pak = Pak(path)
    mount = pak.mount.replace('\\', '/')
    if any(p not in ('..', '.', '') for p in mount.split('/')):
        return [], 'This pak mounts its files at %s, which Atelier does not extract.' % pak.mount
    unsafe = [n for n in pak.names if safe_parts(n) is None]
    if unsafe:
        return [], 'This pak names a file outside its own folders (%s), so Atelier did not extract it.' % unsafe[0]
    if pak.count and not pak.names:
        return [], 'This pak lists %d files but no file names. Its author may have protected it.' % pak.count
    return pak.names, None
