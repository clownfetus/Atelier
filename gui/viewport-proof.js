// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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

// Freeze scalar / colour parameters, not mutable preview textures or rendered pixels.
export function materialProofSnapshot(material) {
  const colors = (material?.colors || []).filter(({rgba}) => Array.isArray(rgba) && vector(rgba))
    .map(({name, rgba}) => ({name, rgba:[...rgba]}));
  const scalars = (material?.scalars || []).filter(({value}) => Number.isFinite(value))
    .map(({name, value}) => ({name, value}));
  return colors.length || scalars.length ? {colors, scalars} : null;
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
