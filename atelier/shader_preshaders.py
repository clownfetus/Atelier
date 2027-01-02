# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Trace verified UE5.3 Material inputs without fabricating missing values.

The shader probe reads a cooked resource and an instance chain. Its MaterialRuntime
candidates are separate saved overrides. No game-time transformation is implied.
"""
import math
import operator
import struct


def _check(condition):
    if not condition:
        raise ValueError('Invalid or unsupported cooked material preshader data')


def _component(value):
    _check(type(value) in (float, int))
    try:
        value = struct.unpack('<f', struct.pack('<f', value))[0]
    except (OverflowError, struct.error) as exc:
        raise ValueError('Material component outside float32 range') from exc
    _check(math.isfinite(value))
    return value


def _value(kind, value):
    if kind == 'Scalar':
        return _component(value)
    _check(kind == 'Vector' and isinstance(value, (tuple, list)) and len(value) == 4)
    return [_component(x) for x in value]


def _inputs(data, overrides):
    rows = data['numeric']
    _check(isinstance(rows, list) and len(rows) <= 8192)
    parameters, names, seen = {}, [], set()
    for row in rows:
        name = row['name']
        if (row['association'] != 'GlobalParameter' or row['index'] != -1
                or row['kind'] not in ('Vector', 'Scalar') or name == 'None'):
            names.append(None)
            continue
        _check(isinstance(name, str) and name and name.casefold() not in seen)
        seen.add(name.casefold())
        names.append(name)
        origin = row['origin']
        _check(origin in ('override', 'default', 'unresolved'))
        value = None if origin == 'unresolved' else _value(row['kind'], row['value'])
        if name in overrides:
            _check(value is not None)
            value = _value(row['kind'], overrides[name])
        parameters[name] = dict(kind=row['kind'], source=row['source'], origin=origin, value=value)

    updates = data['runtime_update']
    _check(isinstance(updates, list) and len(updates) <= 8192
           and len({name.casefold() for name in updates}) == len(updates))

    def runtime(rows, kind):
        # The runtime list is a serialized set. Its position is not a GPU slot.
        index_key = kind.lower() + '_index'
        out, indices = {}, set()
        for name, row in rows.items():
            ordinal, index = row['runtime_index'], row[index_key]
            _check(name.casefold() not in seen and type(ordinal) is int and 0 <= ordinal < len(updates)
                   and updates[ordinal] == name and type(index) is int and 0 <= index < 8192 and index not in indices)
            seen.add(name.casefold())
            indices.add(index)
            _check(row['origin'] in ('override', 'default', 'unresolved'))
            value = row['value']
            _check((value is None) == (row['origin'] == 'unresolved'))
            if name in overrides:
                _check(value is not None)
                value = overrides[name]
            out[name] = {'value': None if value is None else _value(kind, value), 'source': row['source'],
                         'runtime_index': ordinal, index_key: index, 'origin': row['origin']}
        return out

    candidates = runtime(data['runtime_candidates'], 'Vector')
    scalars = runtime(data.get('runtime_scalars', {}), 'Scalar')
    _check(not (overrides.keys() - parameters.keys() - candidates.keys() - scalars.keys()))
    return names, parameters, candidates, scalars


def _direct(program, names, parameters, width):
    # UE 5.3 EPreshaderOpcode::Parameter (3) followed by a uint16 table
    # index and optionally ComponentSwizzle (36), count and four lane indices.
    # A longer expression may combine multiple inputs. Never use its first operand.
    if program[0] != 3 or not (len(program) == 3 or len(program) == 9 and program[3] == 36):
        return None, 'unsupported expression'
    index = int.from_bytes(program[1:3], 'little')
    _check(index < len(names))
    name = names[index]
    if name is None:
        return None, 'unsupported parameter identity'
    param = parameters[name]
    count = 4 if param['kind'] == 'Vector' else 1
    if len(program) == 9:
        _check(program[4] == width and program[5 + width:] == b'\xff' * (4 - width))
        lanes = program[5:5 + width]
        _check(all(i < count for i in lanes))
    else:
        _check(width == count)
        lanes = range(count)
    values = param['value']
    if values is None:
        return None, 'unresolved parameter value'
    if count == 1:
        values = [values]
    return [(values[i], (name, i), 'x') for i in lanes], None


# A small, typed subset of UE 5.3 EPreshaderOpcode. Keep the entire transform
# for a live edit. Never assign a mixed expression to its first parameter.
_BINARY = {4: ('+', operator.add), 5: ('-', operator.sub), 6: ('*', operator.mul),
           7: ('/', operator.truediv), 10: ('max', max)}


def _expression(program, names, parameters, width):
    """Return float lanes with at most one scalar source, including packed constants."""
    if len(program) > 96:
        return None
    stack, name, pos = [], None, 0
    while pos < len(program):
        op = program[pos]
        pos += 1
        if op == 2 and pos < len(program) and 1 <= program[pos] <= 4:
            count = program[pos]
            pos += 1
            if pos + count * 4 > len(program):
                return None
            stack.append([(_component(x), x) for x in struct.unpack_from(f'<{count}f', program, pos)])
            pos += count * 4
        elif op == 3 and pos + 2 <= len(program) and name is None:
            index = int.from_bytes(program[pos:pos+2], 'little')
            pos += 2
            if index >= len(names) or not (name := names[index]):
                return None
            row = parameters[name]
            if row['kind'] != 'Scalar' or row['value'] is None:
                return None
            stack.append([(row['value'], 'x')])
        elif op == 37 and len(stack) >= 2:  # AppendVector
            tail = stack.pop()
            if len(stack[-1]) + len(tail) > 4:
                return None
            stack[-1].extend(tail)
        elif op in (22, 25) and stack:  # Rcp, Saturate
            if op == 22:
                if any(not x for x, _ in stack[-1]):
                    return None
                stack[-1] = [(_component(1. / x), ('/', 1., expr)) for x, expr in stack[-1]]
            else:
                stack[-1] = [(max(0., min(x, 1.)), ('sat', expr)) for x, expr in stack[-1]]
        elif op in _BINARY and len(stack) >= 2:
            right, left = stack.pop(), stack.pop()
            if len(right) == 1:
                right *= len(left)
            elif len(left) == 1:
                left *= len(right)
            if len(left) != len(right) or op == 7 and any(not x for x, _ in right):
                return None
            symbol, function = _BINARY[op]
            stack.append([(_component(function(a, b)), (symbol, ea, eb))
                          for (a, ea), (b, eb) in zip(left, right)])
        else:
            return None
    if len(stack) != 1 or len(stack[0]) != width or not name:
        return None

    def depends(expr):
        return expr == 'x' or isinstance(expr, tuple) and any(depends(child) for child in expr[1:])

    return [(value, (name, 0) if depends(expr) else None, expr) for value, expr in stack[0]]


def _trace(data, overrides):
    _check(data['schema'] == 1 and isinstance(overrides, dict))
    size, layout = data['size'], data['layout']
    _check(type(size) is int and 0 < size <= 4096 and layout['name'] == 'Material'
           and 16 * size <= layout['constant_buffer_size'])
    names, parameters, candidates, scalars = _inputs(data, overrides)
    _check(isinstance(data['code'], str) and len(data['code']) <= 524288)
    code = bytes.fromhex(data['code'])
    headers, fields = data['headers'], data['fields']
    _check(len(headers) <= len(fields) <= 8192)
    slots = {i: [None] * 4 for i in range(size)}
    sources = {i: [None] * 4 for i in range(size)}
    unsupported, written, transforms, constants = {}, set(), {}, {}
    next_byte = next_field = 0
    for start, length, first, count in headers:
        _check(all(type(n) is int for n in (start, length, first, count))
               and start == next_byte and first == next_field and length > 0 and count > 0
               and start + length <= len(code) and first + count <= len(fields))
        next_byte, next_field = start + length, first + count
        program = code[start:next_byte]
        for field in fields[first:next_field]:
            kind = field['kind']
            _check(kind in ('Float1', 'Float2', 'Float3', 'Float4'))
            width = int(kind[-1])
            start_lane = field['offset']
            _check(type(start_lane) is int and 0 <= start_lane <= 4 * size - width)
            if count != 1 or field['component'] != 0:
                result, reason = None, 'multi-field or composite expression'
            else:
                result, reason = _direct(program, names, parameters, width)
                if reason == 'unsupported expression':
                    result = _expression(program, names, parameters, width)
                    if result:
                        reason = None
            for i in range(width):
                component = start_lane + i
                _check(component not in written)
                written.add(component)
                slot, lane = divmod(component, 4)
                if reason:
                    unsupported.setdefault(slot, {})[lane] = reason
                else:
                    value, source, expr = result[i]
                    if source is None:
                        constants[slot, lane] = value
                    elif expr != 'x':
                        transforms[slot, lane] = expr
                    slots[slot][lane], sources[slot][lane] = value, source
    _check(next_byte == len(code) and next_field == len(fields))
    return dict(slots={i: tuple(v) for i, v in slots.items()},
                sources={i: tuple(v) for i, v in sources.items()},
                unsupported=unsupported, transforms=transforms, parameters=parameters, runtime_candidates=candidates,
                runtime_scalars=scalars, constants=constants)


def trace_preshaders(resource, overrides=None):
    """Return Material float4 slots and direct (parameter, channel) sources.

    Override keys are exact global parameter names. Scalar values are numbers,
    vectors are four linear components. A None lane was unsupported or unwritten.
    Missing MaterialRuntime candidates stay unknown even when a colour seems likely.
    """
    try:
        return _trace(resource['preshaders'], {} if overrides is None else overrides)
    except (AttributeError, TypeError, KeyError, IndexError) as exc:
        raise ValueError('Missing or malformed cooked material preshader data') from exc
