// Compare only supplied parameter values. Rendered colour also depends on
// lighting, texture, material shaders and paint, so never infer from pixels.
function vector(value) {
  const channels = Array.isArray(value) ? value : [value];
  return channels.length > 0 && channels.every(Number.isFinite) ? channels : null;
}

function format(values, precise = false) {
  return (values.length > 1 ? 'RGBA ' : '') + values
    .map(value => precise ? String(value) : String(Number(value.toPrecision(5)))).join(', ');
}

export function materialProofRows(original, current, draft = {}) {
  const rows = [];
  for (const [kind, value] of [['colors', 'rgba'], ['scalars', 'value']]) {
    const base = new Map((original[kind] || []).map(parameter => [parameter.name, parameter[value]]));
    for (const parameter of current[kind] || []) {
      const originalValue = vector(base.get(parameter.name));
      const editedValue = vector(kind === 'colors' ? draft[parameter.name] || parameter[value] : parameter[value]);
      if (!originalValue || !editedValue || originalValue.length !== editedValue.length ||
          originalValue.every((channel, index) => channel === editedValue[index])) continue;
      const before = format(originalValue), after = format(editedValue);
      rows.push({name: parameter.name,
        before: before === after ? format(originalValue, true) : before,
        after: before === after ? format(editedValue, true) : after});
    }
  }
  return rows;
}
