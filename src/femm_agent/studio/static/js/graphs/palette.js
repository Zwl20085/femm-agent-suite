// Series styles (pure). Colours are the Okabe-Ito categorical palette (distinguishable with the common colour
// vision deficiencies), defined per theme in graphs.css as .gs0 .. .gs6; every series also gets its own dash
// pattern, so two series never differ by colour alone. A compare-job series keeps its job's colour and is dashed
// long; an external CSV series is dotted.

export const N_COLOURS = 7;
export const DASHES = ["", "7 3", "2 3", "10 3 2 3", "4 2 1 2", "12 4"];

/** {cls, dash} of series i (i = 0, 1, ...): colour i mod 7, dash i mod 6 (the pairs repeat after 42 series). */
export function seriesStyle(i, origin) {
  const k = Math.max(0, i | 0);
  const dash = origin === "compare" ? "9 4" : origin === "external" ? "1.5 3" : DASHES[k % DASHES.length];
  return { cls: `gs${k % N_COLOURS}`, dash };
}
