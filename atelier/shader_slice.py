# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Bounded DXC SSA slicer for UV-space SM6 surface outputs.

Only data that reaches a requested output is lowered. Leaves are scalar constants,
cooked buffer lanes and RGBA texels at UV0, UV1 or calculated UVs on a
controlled surface. No compiler text is executed or copied to the GLSL generator.
"""
from collections import Counter
from dataclasses import dataclass
import math
import operator
import re
import struct

import numpy as np


class Unsupported(ValueError):
    """The existing preview must handle this pass or input."""


@dataclass(frozen=True)
class Program:
    target: int
    nodes: tuple
    outputs: tuple
    uniforms: tuple
    samples: tuple
    biases: tuple
    instructions: int
    cutout: tuple | None = None
    uv1: tuple = ()
    mapped: tuple = ()

    @property
    def camera(self):
        return any(op == 'view' for op, _ in self.nodes)


# Opcodes are checked together with the intrinsic spelling and its arity.
_CALLS = {
    ('unary', 6): ('abs', 1), ('unary', 7): ('sat', 1), ('unary', 12): ('cos', 1),
    ('unary', 13): ('sin', 1), ('unary', 21): ('exp2', 1), ('unary', 22): ('fract', 1),
    ('unary', 23): ('log2', 1), ('unary', 24): ('sqrt', 1), ('unary', 25): ('inversesqrt', 1),
    ('unary', 27): ('floor', 1), ('unary', 28): ('ceil', 1),
    ('binary', 35): ('max', 2), ('binary', 36): ('min', 2), ('tertiary', 46): ('mad', 3),
    ('dot2', 54): ('dot', 4), ('dot3', 55): ('dot', 6), ('dot4', 56): ('dot', 8),
}
_ARITH = {'fmul': '*', 'fadd': '+', 'fsub': '-', 'fdiv': '/', 'olt': '<', 'ogt': '>',
          'ole': '<=', 'oge': '>=', 'oeq': '=='}
_FUNCTIONS = {'fmul': operator.mul, 'fadd': operator.add, 'fsub': operator.sub, 'fdiv': operator.truediv,
              'isinf': np.isinf, 'isnan': np.isnan,
              'olt': operator.lt, 'ogt': operator.gt, 'ole': operator.le, 'oge': operator.ge, 'oeq': operator.eq,
              'abs': np.abs, 'cos': np.cos, 'sin': np.sin, 'exp2': np.exp2, 'log2': np.log2,
              'fract': lambda x: x - np.floor(x), 'floor': np.floor, 'ceil': np.ceil, 'sqrt': np.sqrt,
              'inversesqrt': lambda x: np.float32(1) / np.sqrt(x), 'max': np.fmax, 'min': np.fmin,
              'sat': lambda x: np.fmin(np.fmax(x, np.float32(0)), np.float32(1)),
              'mad': lambda a, b, c: a*b+c, 'select': np.where}
_LEAVES = ('literal', 'uniform', 'texture', 'view', 'uv')


def _require(ok, reason='Unsupported DXIL dependency'):
    if not ok:
        raise Unsupported(reason)


def _literal(token):
    if re.fullmatch('0x[0-9a-fA-F]{16}', token):
        value = struct.unpack('>d', bytes.fromhex(token[2:]))[0]
    else:
        _require(re.fullmatch(r'-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?', token))
        value = float(token)
    _require(math.isfinite(value) and abs(value) <= 3.40282347e38, 'Non-finite DXIL constant')
    return float(np.float32(value))


def _signatures(text):
    # The DXIL store/load operands are signature IDs, not semantic indices.
    indices = {n: tuple(int(x) for x in re.findall(r'i32 (\d+)', body))
               for n, body in re.findall(r'^!(\d+) = !\{(i32 \d+(?:, i32 \d+)*)\}$', text, re.M)}
    targets, coords = {}, set()
    for ident, name, ref in re.findall(r'^!\d+ = !\{i32 (\d+), !"(TEXCOORD|SV_Target)", i8 9, i8 \d+, !(\d+),', text, re.M):
        for row, index in enumerate(indices.get(ref, ())):
            if name == 'SV_Target':
                _require(index not in targets, 'Repeated output signature')
                targets[index] = (int(ident), row)
            elif index == 0:
                coords.add((int(ident), row))
    return targets, coords


# A controlled head-on surface, used only for the normal/roughness inspection
# passes. Identity TBN, orthographic view along -Z, neutral normal/roughness
# remapping. The caller verifies the View layout before enabling this profile.
REFERENCE_VIEW = {(31, 3): 1., (62, 0): 0., (62, 1): 0., (62, 2): -1.,
                  (145, 0): 0., (145, 1): 0., (145, 2): 0., (145, 3): 1.,
                  (146, 0): 0., (146, 1): 1., (191, 3): 1.}
_FRAME = {'TEXCOORD10_centroid': (1., 0., 0.), 'TEXCOORD11_centroid': (0., 0., 1., 1.)}


class _Slice:
    def __init__(self, text, target, channels, reference, emission, cutout, mapped):
        text = text.replace('\r', '')
        _require(len(text) <= 16 << 20, 'Shader text exceeds limit')
        targets, self.coords = _signatures(text)
        self.reference = reference
        _require(not mapped or (reference and target == 3 and not cutout and not emission))
        self.mapped = mapped
        self.camera = reference and target == 2 and set(channels) == {2}
        self.frame = {}
        if reference:
            for ident, name in re.findall(r'^!\d+ = !\{i32 (\d+), !"(TEXCOORD1[01]_centroid)", i8 9, i8 0,', text, re.M):
                _require(ident not in self.frame and _FRAME[name] not in self.frame.values())
                self.frame[ident] = _FRAME[name]
        _require(target in targets and len(self.coords) <= 1, 'Missing or ambiguous shader signature')
        functions = re.findall(r'^define void @[\w.]+\(\) \{\n(.*?)^\}', text, re.M | re.S)
        _require(len(functions) == 1, 'Expected a single pixel entry')
        body = functions[0]
        _require(body.count('@dx.op.discard') == int(cutout) and body.count('ret void') == 1, 'Conditional coverage')
        self.ir, stores = {}, {}
        self.branches, self.jumps, self.blocks = {}, {}, {}
        block = '0'
        for line in body.splitlines():
            if reference and (m := re.match(r'^\s*; <label>:(\d+)\s+', line)):
                block = m[1]
            line = line.partition(';')[0].strip()
            _require(len(line) <= 4096, 'Shader instruction too long')
            if m := re.fullmatch(r'%(\d+) = (.+)', line):
                key = int(m[1])
                _require(key not in self.ir and len(self.ir) < 32768, 'Invalid shader definitions')
                self.ir[key] = m[2]
                if reference:
                    self.blocks[m[1]] = block
            elif reference and (m := re.fullmatch(r'br i1 (%\d+), label %(\d+), label %(\d+)', line)):
                self.branches[m[2], m[3]] = m[1]
            elif reference and (m := re.fullmatch(r'br label %(\d+)', line)):
                self.jumps[block] = m[1]
            elif '@dx.op.storeOutput' in line:
                m = re.fullmatch(r'call void @dx.op.storeOutput.f32\(i32 5, i32 (\d+), i32 (\d+), i8 ([0-3]), float (\S+)\)', line)
                _require(m, 'Unsupported shader output')
                if (int(m[1]), int(m[2])) == targets[target]:
                    lane = int(m[3])
                    _require(lane not in stores, 'Conditional output')
                    stores[lane] = m[4]
        _require(channels and all(c in stores for c in channels), 'Missing output channels')
        self.nodes, self.uniforms, self.samples, self.biases = [], set(), set(), set()
        self.coordinates = {}
        self._known, self._memo = {}, {}
        self.cutout = None
        if cutout:
            _require(target == 0 and not reference and not emission)
            self.outputs = (self.mask_factor(body),) * 3
        elif emission:
            _require(target == 0 and not reference)
            self.outputs = tuple(self.ref(self.glow_term(stores[c])) for c in channels)
        else:
            self.outputs = tuple(self.ref(stores[c]) for c in channels)

    def mask_factor(self, body):
        """Trace just the mask factor of a depth discard. Do not predict visibility."""
        discard = re.search(r'call void @dx.op.discard\(i32 82, i1 (%\d+)\)', body)
        _require(discard)
        test = re.fullmatch(r'fcmp(?: fast)? olt float (%\d+), 0\.000000e\+00', self.instruction(discard[1]))
        _require(test)
        clip = re.fullmatch(r'fadd(?: fast)? float (%\d+), (\S+)', self.instruction(test[1]))
        _require(clip and -1. <= _literal(clip[2]) < 0.)
        found, seen, todo = [], set(), [clip[1]]
        while todo:
            token = todo.pop()
            if token in seen:
                continue
            seen.add(token)
            expr = self.instruction(token)
            if m := re.fullmatch(r'fmul(?: fast)? float (%\d+), (%\d+)', expr):
                todo.extend(m.groups())
            elif m := re.fullmatch(r'fadd(?: fast)? float (%\d+), (%\d+)', expr):
                scale = re.fullmatch(r'fmul(?: fast)? float %\d+, (%\d+)', self.instruction(m[1]))
                if (scale and self.instruction(scale[1]).startswith('extractvalue %dx.types.CBufRet.f32 ')
                        and re.fullmatch(r'extractvalue %dx.types.ResRet.f32 %\d+, 0', self.instruction(m[2]))):
                    found.append((m[2], scale[1]))
        _require(len(found) == 1, 'No unique depth mask')
        texture, dither = found[0]
        op, key = self.nodes[self.ref(dither)]
        _require(op == 'uniform')
        self.cutout = key, -_literal(clip[2])
        return self.ref(texture)

    def glow_term(self, root):
        """Extract the static emission sum upstream of scene exposure and FX.

        Look for an RGB texture times two uniforms added to a second such
        product modulated by an inverted texture channel. A later binding
        proof verifies which inputs they are. Never guess by instruction ID
        or assume the entire SceneColor output is the emissive colour.
        """
        def factors(token, depth=0):
            if depth > 4:
                return '?'
            expr = self.ir.get(int(token[1:]), '')
            if expr.startswith('extractvalue %dx.types.CBufRet.f32 '):
                return 'u'
            if expr.startswith('extractvalue %dx.types.ResRet.f32 '):
                return 't'
            if m := re.fullmatch(r'fmul(?: fast)? float (%\d+), (%\d+)', expr):
                return factors(m[1], depth+1) + factors(m[2], depth+1)
            if m := re.fullmatch(r'fsub(?: fast)? float 1\.000000e\+00, (%\d+)', expr):
                return 'i' if factors(m[1], depth+1) == 't' else '?'
            return '?'

        found, seen, todo = [], set(), [root]
        while todo:
            token = todo.pop()
            if token in seen or not re.fullmatch(r'%\d+', token):
                continue
            seen.add(token)
            expr = self.ir.get(int(token[1:]), '')
            if m := re.fullmatch(r'fadd(?: fast)? float (%\d+), (%\d+)', expr):
                if {''.join(sorted(factors(part))) for part in m.groups()} == {'tuu', 'ituu'}:
                    found.append(token)
            todo.extend(re.findall(r'%\d+\b', expr))
        _require(len(found) == 1, 'No unique static emissive contribution')
        return found[0]

    def node(self, op, *args):
        key = (op, args)
        if key not in self._known:
            _require(len(self.nodes) < 4096, 'Shader slice exceeds the operation budget')
            self._known[key] = len(self.nodes)
            self.nodes.append(key)
        return self._known[key]

    def ref(self, token):
        if not token.startswith('%'):
            return self.node('literal', _literal(token))
        _require(re.fullmatch(r'%\d+', token))
        if token not in self._memo:
            # Use a sentinel to reject cycles, including malformed forward references.
            self._memo[token] = None
            self._memo[token] = self.lower(self.instruction(token))
        result = self._memo[token]
        _require(result is not None, 'Cyclic shader expression')
        return result

    def instruction(self, token):
        _require(re.fullmatch(r'%\d+', token) and int(token[1:]) in self.ir, 'Undefined DXIL value')
        return self.ir[int(token[1:])]

    def handle(self, token, kind):
        annotation = self.instruction(token)
        match = re.fullmatch(r'call %dx.types.Handle @dx.op.annotateHandle\(i32 216, %dx.types.Handle (%\d+), '
                             r'%dx.types.ResourceProperties \{ i32 (\d+), i32 (\d+) \}\)', annotation)
        _require(match and int(match[2]) == {0: 2, 2: 13, 3: 14}[kind], 'Unsupported resource type')
        raw = self.instruction(match[1])
        binding = re.fullmatch(r'call %dx.types.Handle @dx.op.createHandleFromBinding\(i32 217, %dx.types.ResBind '
                               r'\{ i32 (\d+), i32 \1, i32 0, i8 (\d+) \}, i32 \1, i1 false\)', raw)
        _require(binding and int(binding[2]) == kind and int(binding[1]) < 128, 'Dynamic or unsupported binding')
        return int(binding[1]), int(match[3])

    def read(self, vector, lane):
        raw = self.instruction(vector)
        if m := re.fullmatch(r'call %dx.types.CBufRet.f32 @dx.op.cbufferLoadLegacy.f32\(i32 59, %dx.types.Handle (%\d+), i32 (\d+)\)', raw):
            cb, size = self.handle(m[1], 2)
            slot = int(m[2])
            _require(slot*16 + lane*4 + 4 <= size <= 65536, 'Buffer lane out of range')
            key = (cb, slot, lane)
            if self.reference and cb == 1 and (slot, lane) in REFERENCE_VIEW:
                if self.camera and slot == 62:
                    return self.node('view', lane)
                return self.node('literal', REFERENCE_VIEW[slot, lane])
            self.uniforms.add(key)
            return self.node('uniform', *key)
        m = re.fullmatch(r'call %dx.types.ResRet.f32 @dx.op.(sample|sampleBias|sampleLevel).f32\(i32 (\d+), '
                         r'%dx.types.Handle (%\d+), %dx.types.Handle (%\d+), float (%\d+), float (%\d+), '
                         r'float undef, float undef, i32 0, i32 0, i32 undef, float ([^,)]+)(?:, float undef)?\)', raw)
        _require(m and int(m[2]) == {'sample': 60, 'sampleBias': 61, 'sampleLevel': 62}[m[1]], 'Unsupported texture or buffer load')
        texture, form = self.handle(m[3], 0)
        sampler, _ = self.handle(m[4], 3)
        _require(form == 1033, 'Expected a float4 texture')
        if self.mapped:
            pair = self.ref(m[5]), self.ref(m[6])
            _require(self.coordinates.setdefault(texture, pair) == pair, 'Multiple reads at different coordinates')
        for channel, operand in enumerate(() if self.mapped else (m[5], m[6])):
            uv = re.fullmatch(r'call float @dx.op.loadInput.f32\(i32 4, i32 (\d+), i32 (\d+), i8 (\d+), i32 undef\)', self.instruction(operand))
            _require(uv and (int(uv[1]), int(uv[2])) in self.coords and int(uv[3]) in (channel, channel+2),
                     'Expected unmodified UV coordinates')
            # On this vertex factory the first float4 packs UV0.xy and UV1.xy.
            # A single sampled register can only represent one pair of coordinates.
            pair = int(uv[3]) // 2
            _require(self.coordinates.setdefault(texture, pair) == pair, 'Mixed texture coordinates')
        if m[1] == 'sampleBias':
            # Inspect a fixed mip. Only a uniform view bias can be omitted by this sampling contract.
            value = self.ref(m[7])
            op, args = self.nodes[value]
            _require(op == 'uniform', 'Dynamic mip bias')
            self.biases.add(args)
        elif m[1] == 'sampleLevel':
            _require(_literal(m[7]) == 0, 'Nonzero mip')
        else:
            _require(m[7] == 'undef')
        self.samples.add((texture, sampler))
        return self.node('texture', texture, lane)

    def projected(self, match):
        # Accept the two straight-line projection branches only when their
        # terminators rejoin and the actual bitwise test has a known result.
        a, left, b, right = match.groups()
        _require(left in self.jumps and self.jumps[left] == self.jumps.get(right)
                 and self.blocks[a[1:]] == left and self.blocks[b[1:]] == right)
        order = (left, right) if (left, right) in self.branches else (right, left)
        condition = self.branches.get(order)
        _require(condition)
        test = re.fullmatch(r'icmp eq i32 (%\d+), 0', self.instruction(condition))
        _require(test)
        cast = re.fullmatch(r'bitcast float (%\d+) to i32', self.instruction(test[1]))
        _require(cast)
        op, args = self.nodes[self.ref(cast[1])]
        _require(op == 'literal')
        is_zero = struct.pack('<f', args[0]) == bytes(4)
        return self.ref(a if order[0 if is_zero else 1] == left else b)

    def lower(self, expr):
        if self.reference:
            if m := re.fullmatch(r'call float @dx.op.loadInput.f32\(i32 4, i32 (\d+), i32 0, i8 (\d), i32 undef\)', expr):
                if self.mapped and (int(m[1]), 0) in self.coords and int(m[2]) < 2:
                    return self.node('uv', int(m[2]))
                _require(m[1] in self.frame and int(m[2]) < len(self.frame[m[1]]))
                return self.node('literal', self.frame[m[1]][int(m[2])])
            if m := re.fullmatch(r'phi float \[ (%\d+), %(\d+) \], \[ (%\d+), %(\d+) \]', expr):
                return self.projected(m)
        if m := re.fullmatch(r'call i1 @dx.op.isSpecialFloat.f32\(i32 ([89]), float (%\d+)\)', expr):
            return self.node('isnan' if m[1] == '8' else 'isinf', self.ref(m[2]))
        if m := re.fullmatch(r'extractvalue %dx.types.(?:CBuf|Res)Ret.f32 (%\d+), ([0-3])', expr):
            return self.read(m[1], int(m[2]))
        if m := re.fullmatch(r'(fmul|fadd|fsub|fdiv)(?: fast)? float (\S+), (\S+)', expr):
            return self.node(m[1], self.ref(m[2]), self.ref(m[3]))
        if m := re.fullmatch(r'fcmp(?: fast)? (olt|ogt|ole|oge|oeq) float (\S+), (\S+)', expr):
            return self.node(m[1], self.ref(m[2]), self.ref(m[3]))
        if m := re.fullmatch(r'select i1 (%\d+), float (\S+), float (\S+)', expr):
            if self.reference:
                test = re.fullmatch(r'fcmp(?: fast)? une float (%\d+), 0\.000000e\+00', self.instruction(m[1]))
                if test:
                    op, args = self.nodes[self.ref(test[1])]
                    _require(op == 'literal')
                    return self.ref(m[2] if args[0] != 0. else m[3])
            return self.node('select', self.ref(m[1]), self.ref(m[2]), self.ref(m[3]))
        if m := re.fullmatch(r'call float @dx.op.(\w+).f32\(i32 (\d+), (.+)\)', expr):
            spec = _CALLS.get((m[1], int(m[2])))
            _require(spec, 'Unsupported float operation')
            fields = m[3].split(', ')
            _require(len(fields) == spec[1] and all(x.startswith('float ') for x in fields))
            return self.node(spec[0], *(self.ref(x[6:]) for x in fields))
        raise Unsupported('Output depends on scene data, control flow or an unsupported instruction')


def compile_output(text, target=3, channels=(0, 1, 2), *, reference=False, emission=False, cutout=False, mapped=False):
    """Prune anything outside the selected channels, including LOD-only inputs."""
    try:
        s = _Slice(text, target, channels, reference, emission, cutout, mapped)
    except (RecursionError, OverflowError) as exc:
        raise Unsupported('Shader expression limit exceeded') from exc
    live, todo = set(), list(s.outputs)
    while todo:
        i = todo.pop()
        if i in live:
            continue
        live.add(i)
        op, args = s.nodes[i]
        if op == 'texture' and mapped:
            todo.extend(s.coordinates[args[0]])
        elif op not in _LEAVES:
            todo.extend(args)
    remap = {old: new for new, old in enumerate(sorted(live))}
    nodes = tuple((op, args if op in _LEAVES else tuple(remap[n] for n in args))
                  for i in remap for op, args in (s.nodes[i],))
    uniforms = tuple(sorted(args for op, args in nodes if op == 'uniform'))
    _require(len(uniforms) <= 512 and len(s.samples) <= 16, 'Unsupported material input count')
    coordinates = tuple((t, remap[u], remap[v]) for t, (u, v) in sorted(s.coordinates.items())) if mapped else ()
    return Program(target, nodes, tuple(remap[n] for n in s.outputs), uniforms,
                   tuple(sorted(s.samples)), tuple(sorted(s.biases)), len(s._memo), s.cutout,
                   tuple(sorted(t for t, channel in s.coordinates.items() if channel == 1)), coordinates)


def evaluate(program, uniforms, samples, *, direction=(0., 0., -1.), uv=None):
    """Evaluate a pixel or a broadcastable batch of linear RGBA samples in float32."""
    remaining = Counter(program.outputs)
    mapped = {reg: (u, v) for reg, u, v in program.mapped}
    for pair in mapped.values():
        remaining.update(pair)
    fetched = {}
    for op, args in program.nodes:
        if op not in _LEAVES:
            remaining.update(args)
    values = []
    with np.errstate(all='ignore'):
        for op, args in program.nodes:
            if op == 'uniform':
                _require(args in uniforms and uniforms[args] is not None, 'Unresolved buffer lane')
                value = np.asarray(uniforms[args], dtype=np.float32)
            elif op == 'texture':
                register, lane = args
                _require(register in samples, 'Unresolved texture')
                if register not in fetched:
                    sample = samples[register]
                    if register in mapped:
                        _require(callable(sample), 'Calculated coordinates need a sampler')
                        u, v = mapped[register]
                        sample = sample(values[u], values[v])
                    fetched[register] = np.asarray(sample, dtype=np.float32)
                rgba = fetched[register]
                _require(rgba.ndim and rgba.shape[-1] == 4, 'Expected RGBA samples')
                value = rgba[..., lane]
            elif op == 'literal':
                value = np.float32(args[0])
            elif op == 'view':
                value = np.asarray(direction, dtype=np.float32)[..., args[0]]
            elif op == 'uv':
                _require(uv is not None, 'Missing surface coordinates')
                value = np.asarray(uv, dtype=np.float32)[..., args[0]]
            else:
                args_in = [values[i] for i in args]
                if op == 'dot':
                    n = len(args_in) // 2
                    value = args_in[0] * args_in[n]
                    for i in range(1, n):
                        value = value + args_in[i] * args_in[i+n]
                else:
                    value = _FUNCTIONS[op](*args_in)
                for i in args:
                    remaining[i] -= 1
                    if not remaining[i]:
                        values[i] = None
            values.append(value)
    output = np.stack(np.broadcast_arrays(*(values[i] for i in program.outputs)), axis=-1)
    _require(np.isfinite(output).all(), 'Non-finite output')
    return output


def _transform(expr, value, guards):
    if expr == 'x':
        return value
    if type(expr) is float:
        _require(math.isfinite(expr))
        return f'({expr:.9e})'
    op, *operands = expr
    args = [_transform(child, value, guards) for child in operands]
    if op == 'sat' and len(args) == 1:
        return f'oraSat({args[0]})'
    _require(len(args) == 2 and op in ('+', '-', '*', '/', 'max'))
    if op == 'max':
        return f'max({args[0]}, {args[1]})'
    if op == '/':
        # The cooked preshader rejects a zero divisor. A temporary control
        # test (e.g. iris radius = 0) must obey the same rule before a
        # texture sample or saturation can hide the invalid calculation.
        guards.append(f'    if ({args[1]} == 0.0) discard;')
    return f'({args[0]} {op} {args[1]})'


def glsl(program, transforms=None):
    """Emit WebGL2 arithmetic over linear texels or explicit level-zero reads."""
    _require(len(program.outputs) == 3, 'Expected an RGB output')
    uniforms = {k: i for i, k in enumerate(program.uniforms)}
    registers = sorted({t for t, _ in program.samples})
    mapped = {reg: (u, v) for reg, u, v in program.mapped}
    fetched = set()
    params = [f'vec4 t{t}' for t in registers]
    if mapped:
        _require(sorted(mapped) == registers)
        params = [f'highp sampler2D s{t}' for t in registers] + ['vec2 oracleUV']
    if program.camera:
        params.append('vec3 oracleView')
    # One row per counterfactual in the point inspector. Its arithmetic and
    # sampled inputs are otherwise exactly the same as the visible surface.
    lines = ['#ifdef ORACLE_PROBE',
             'uniform highp sampler2D oracleRows;',
             '#define ORA(i) texelFetch(oracleRows, ivec2(i, int(gl_FragCoord.y)), 0)',
             '#else',
             f'uniform highp vec4 uOracle[{max(1, (len(uniforms)+3)//4)}];',
             '#define ORA(i) uOracle[i]',
             '#endif',
             'float oraSat(float x) { return isnan(x) ? 0.0 : clamp(x,0.0,1.0); }',
             'vec3 oracleColour(' + ', '.join(params) + ') {']
    if mapped:
        lines.insert(1, f'vec4 oracleSamples[{len(registers)}];')
    refs = []
    for i, (op, args) in enumerate(program.nodes):
        if op == 'literal':
            refs.append(f'({args[0]:.9e})')
            continue
        if op == 'view':
            refs.append('oracleView.' + 'xyz'[args[0]])
            continue
        if op == 'uv':
            refs.append('oracleUV.' + 'xy'[args[0]])
            continue
        if op == 'uniform':
            index = uniforms[args]
            value = f'ORA({index//4}).{"xyzw"[index%4]}'
            if transforms and args in transforms:
                guards = []
                value = _transform(transforms[args], value, guards)
                if guards:
                    lines.extend(['#ifdef ORACLE_PROBE', *guards, '#endif'])
            refs.append(value)
            continue
        if op == 'texture':
            reg = args[0]
            if mapped and reg not in fetched:
                u, v = mapped[reg]
                lines.extend([f'    vec4 t{reg} = textureLod(s{reg}, vec2({refs[u]}, {refs[v]}), 0.0);',
                              '#ifdef ORACLE_PROBE', f'    oracleSamples[{registers.index(reg)}] = t{reg};', '#endif'])
                fetched.add(reg)
            refs.append(f't{args[0]}.{"rgba"[args[1]]}')
            continue
        a = [refs[x] for x in args]
        kind = 'float'
        if op in _ARITH:
            expr = f'{a[0]} {_ARITH[op]} {a[1]}'
            if op.startswith('o'):
                kind = 'bool'
        elif op == 'mad':
            expr = f'{a[0]} * {a[1]} + {a[2]}'
        elif op == 'select':
            expr = f'{a[0]} ? {a[1]} : {a[2]}'
        elif op == 'dot':
            n = len(a) // 2
            expr = f'dot(vec{n}({",".join(a[:n])}), vec{n}({",".join(a[n:])}))'
        else:
            _require(op in _FUNCTIONS)
            if op in ('isinf', 'isnan'):
                kind = 'bool'
            expr = f'{"oraSat" if op == "sat" else op}({",".join(a)})'
        lines.append(f'    {kind} v{i} = {expr};')
        refs.append(f'v{i}')
    lines.extend(['    return vec3(' + ','.join(refs[n] for n in program.outputs) + ');', '}', '#undef ORA'])
    return '\n'.join(lines)
