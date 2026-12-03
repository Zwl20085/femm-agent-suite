// Which preview regions a parameter group shapes, from the preview data alone (pure): magnets -> magnet
// regions; winding / excitation -> conductors; rotor -> the builder's rotate_groups (or groups.rotor);
// stator -> groups.stator, else the steel outside the rotor groups; domain -> the largest air region and the
// boundary-condition edges. Geometry, materials, mesh and solver touch everything and are not mapped.

export function groupPicker(group, preview) {
  const faces = preview && preview.geometry && preview.geometry.faces;
  if (!faces) return null;
  const meta = preview.meta || {};
  const named = meta.groups || {};
  const rotor = new Set([...(Array.isArray(meta.rotate_groups) ? meta.rotate_groups : []),
    ...(typeof named.rotor === "number" ? [named.rotor] : [])]);
  if (group === "magnets") return faces.some((f) => f.class === "magnet") ? { face: (f) => f.class === "magnet" } : null;
  if (group === "winding" || group === "excitation") return faces.some((f) => f.class === "copper") ? { face: (f) => f.class === "copper" } : null;
  if (group === "rotor" && rotor.size) return { face: (f) => rotor.has(f.group) && f.class && f.class !== "air" };
  if (group === "stator") {
    if (typeof named.stator === "number") return { face: (f) => f.group === named.stator && f.class !== "air" };
    if (rotor.size) return { face: (f) => f.class === "steel" && !rotor.has(f.group) };
    return null;
  }
  if (group === "domain") {
    let big = -1, idx = -1;
    faces.forEach((f, i) => { if (f.class === "air" && f.area > big) { big = f.area; idx = i; } });
    return { face: (f, i) => i === idx, bdry: true };
  }
  return null;
}
