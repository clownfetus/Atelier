# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read the UE D3D resource table and the embedded pixel program from a verified shader."""
from dataclasses import dataclass
from pathlib import Path
import struct
import subprocess
import tempfile

from atelier import config, hostos, tools

_LIMIT = 8 << 20


class _Reader:
    def __init__(self, data):
        self.data = memoryview(data)
        self.pos = 0

    def take(self, count):
        if not 0 <= count <= len(self.data) - self.pos:
            raise ValueError('Truncated shader record')
        self.pos += count
        return self.data[self.pos-count:self.pos]

    def word(self):
        return int.from_bytes(self.take(4), 'little')

    def array(self, limit=8192):
        n = self.word()
        if n > limit:
            raise ValueError('Shader table exceeds the limit')
        return struct.unpack(f'<{n}I', self.take(n*4))


def _buffer_names(extra):
    r = _Reader(extra)
    names = []
    while r.pos < len(extra):
        tag = r.take(1)[0]
        record = _Reader(r.take(r.word()))
        if tag != ord('u'):
            continue
        count = record.word()
        if names or not 0 < count <= 32:
            raise ValueError('Invalid shader buffer name table')
        for _ in range(count):
            size = record.word()
            if not 1 <= size <= 256:
                raise ValueError('Invalid shader buffer name length')
            name = bytes(record.take(size))
            if name[-1] != 0 or b'\0' in name[:-1]:
                raise ValueError('Invalid shader buffer name')
            names.append(name[:-1].decode('ascii'))
        if record.pos != len(record.data):
            raise ValueError('Unexpected buffer name data')
    if names.count('Material') != 1 or names.count('MaterialRuntime') > 1:
        raise ValueError('No unambiguous material buffer')
    return tuple(names)


def _dxbc(r):
    """Validate section boundaries and the SM6 pixel program before invoking DXC."""
    start = r.pos
    if r.take(4) != b'DXBC':
        raise ValueError('Expected DXBC after the resource table')
    r.take(20)
    size, count = r.word(), r.word()
    if not 0 < count <= 128 or not 32 + 4*count <= size <= _LIMIT:
        raise ValueError('Invalid DXBC directory')
    offsets = sorted(r.word() for _ in range(count))
    end = r.pos - start
    found = False
    for offset in offsets:
        if offset < end or offset+8 > size:
            raise ValueError('Overlapping DXBC parts')
        r.pos = start + offset
        tag, length = r.take(4), r.word()
        end = offset + 8 + length
        if end > size:
            raise ValueError('Truncated DXBC part')
        part = _Reader(r.take(length))
        if tag == b'DXIL':
            if found or not 0x60 <= part.word() <= 0x6f or part.word()*4 != length or part.take(4) != b'DXIL':
                raise ValueError('Expected a single SM6 pixel shader')
            part.word()
            position, amount = part.word(), part.word()
            if (position < 16 or amount < 4 or 8+position+amount > length
                    or part.data[8+position:12+position] != b'BC\xc0\xde'):
                raise ValueError('Invalid DXIL bitcode range')
            found = True
    if not found or end != size:
        raise ValueError('Missing or incomplete DXIL program')
    return bytes(r.data[start:r.pos])


@dataclass(frozen=True)
class ShaderCode:
    dxbc: bytes
    buffers: tuple
    layouts: tuple
    textures: dict
    samplers: dict

    def bind_material(self, preshaders, samples=()):
        """Cross-check the material layout and texture/sampler pairs against the wrapper."""
        cb = self.buffers.index('Material')
        layout = preshaders['layout']
        if layout['name'] != 'Material' or layout['hash'] != f'{self.layouts[cb]:08x}' or not self.layouts[cb]:
            raise ValueError('Material and shader layouts disagree')
        resources = layout['resources']
        members = {}
        for parameter in preshaders['textures']:
            i = parameter.get('member_index')
            if i is None:
                continue
            if type(i) is not int or not 0 <= i < len(resources)-1 or i in members:
                raise ValueError('Invalid material texture member')
            offset = preshaders['size']*16 + i*8
            texture, sampler = resources[i:i+2]
            if (offset+16 > layout['constant_buffer_size'] or texture['member_offset'] != offset
                    or sampler['member_offset'] != offset+8 or texture['member_type'] != 'UBMT_TEXTURE'
                    or sampler['member_type'] != 'UBMT_SAMPLER'):
                raise ValueError('Material texture layout could not be verified')
            members[i] = parameter
        bound = {register: members[member] for register, (buffer, member) in self.textures.items()
                 if buffer == cb and member in members}
        for register, sampler in samples:
            parameter = bound.get(register)
            if not parameter:
                raise ValueError('Texture is outside the verified material layout')
            kind = parameter.get('sampler')
            if kind == 'SSM_FromTextureAsset':
                expected = (cb, parameter['member_index'] + 1)
            elif kind == 'SSM_Wrap_WorldGroupSettings' and 'View' in self.buffers:
                expected = (self.buffers.index('View'), 0)
            else:
                raise ValueError('Unknown sampling mode')
            if self.samplers.get(sampler) != expected:
                raise ValueError('Mismatched texture sampler')
        return bound


def parse(data):
    """The resource table precedes DXBC. UE optional data ends with its own total size."""
    if len(data) > _LIMIT:
        raise ValueError('Shader too large')
    r = _Reader(data)
    bits = r.word()
    srvs, samplers, uavs = r.array(), r.array(), r.array()
    layouts, table = r.array(32), r.array()
    program = _dxbc(r)
    extra = r.take(len(data)-r.pos-4)
    if r.word() != len(extra)+4:
        raise ValueError('Unexpected UE optional data length')
    buffers = _buffer_names(extra)
    n = len(layouts)
    if not n or len(buffers) != n or bits >> n:
        raise ValueError('Inconsistent resource table dimensions')
    textures, sampler_bindings = {}, {}
    for entries in (srvs, samplers, uavs, table):
        if len(entries) <= n or entries[-1] != 0xffffffff:
            raise ValueError('Unterminated resource table')
        offsets = [0]*n
        for position, word in enumerate(entries[n:-1], n):
            cb, member, register = word >> 24, (word >> 8) & 65535, word & 255
            if cb >= n or not bits & (1 << cb):
                raise ValueError('Invalid resource table owner')
            offsets[cb] = offsets[cb] or position
            if entries is table or entries is samplers:
                bindings = textures if entries is table else sampler_bindings
                if register in bindings:
                    raise ValueError('Duplicate shader register')
                bindings[register] = (cb, member)
        if tuple(offsets) != entries[:n]:
            raise ValueError('Invalid resource table offsets')
    return ShaderCode(program, buffers, layouts, textures, sampler_bindings)


def read_program(pixel):
    """Extract only a matched member. Keep the package key out of argv and DXC."""
    dxc = Path(tools.ORACLE_DXC)
    if not hostos.IS_WINDOWS or not dxc.is_file():
        raise ValueError('Shader disassembly is unavailable')
    with tempfile.TemporaryDirectory(prefix='atelier-oracle-') as temp:
        wrapped = Path(temp) / 'shader.bin'
        from atelier.shader_oracle import archive_inputs
        inputs = archive_inputs(pixel['shader_container'])
        result = hostos.run_exe([tools.SHADER_RETOC, 'extract-shader', *map(str, inputs),
                                '--library', pixel['library'], '--shader', str(pixel['index']),
                                '--output', str(wrapped)], env=config.retoc_env(), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=120)
        if (result.returncode or not wrapped.is_file() or not 0 < pixel['size'] <= _LIMIT
                or wrapped.stat().st_size != pixel['size']):
            raise ValueError('Could not read the selected shader')
        container = parse(wrapped.read_bytes())
        program = Path(temp) / 'shader.dxbc'
        program.write_bytes(container.dxbc)
        with tempfile.TemporaryFile(dir=temp) as output:
            result = hostos.run_exe([str(dxc), '-dumpbin', str(program)], cwd=temp, stdin=subprocess.DEVNULL,
                                    stdout=output, stderr=subprocess.DEVNULL, timeout=30)
            if result.returncode or output.tell() > 16 << 20:
                raise ValueError('Could not disassemble the selected pixel shader')
            output.seek(0)
            return container, output.read().decode('ascii')
