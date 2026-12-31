// The phone's copy of youcansing/fit.py: is a song comfortable, and would another key be better?
// Change both together. Singing together (place and groupKey) is worked out only here.

const MAX_SHIFT = 6;
const [TOP, BOTTOM] = [0.18, 0.1];
const RANK = { great: 0, ok: 1, hard: 2 };

function judge(notes, move, low, high) {
  const span = high - low;
  const [easyLow, easyHigh] = [low + BOTTOM * span, high - TOP * span];
  let [total, above, below, highStrain, lowStrain, distance] = [0, 0, 0, 0, 0, 0];
  for (const note of notes) {
    const length = note.end - note.start;
    const pitch = note.midi + move;
    total += length;
    if (pitch > high + 0.5) above += length;
    else if (pitch < low - 0.5) below += length;
    else if (pitch > easyHigh + 0.5) highStrain += length;
    else if (pitch < easyLow - 0.5) lowStrain += length;
    distance += length * Math.max(0, pitch - easyHigh, easyLow - pitch);
  }
  if (!total) return null;
  above /= total;
  below /= total;
  highStrain /= total;
  lowStrain /= total;
  const strain = highStrain + lowStrain;
  const outside = above + below;
  const verdict = outside < 0.015 && strain < 0.15 ? "great" : outside < 0.06 && strain < 0.45 ? "ok" : "hard";
  const [highSide, lowSide] = [2 * above + highStrain, 2 * below + lowStrain];
  const problem = Math.min(highSide, lowSide) > 0.12 ? "wide" : highSide >= lowSide ? "high" : "low";
  return { verdict, problem: verdict === "great" ? null : problem, cost: distance / total + 6 * outside };
}

/** The first item with the smallest key; keys are lists compared in order. */
function smallest(items, key) {
  const less = (a, b) => {
    for (const [i, value] of a.entries()) if (value !== b[i]) return value < b[i];
    return false;
  };
  return items.reduce((best, item) => (less(key(item), key(best)) ? item : best));
}

/** The octave where a voice is most at home in a key: {verdict, octave, cost}, or null if the range isn't known. */
export function place(notes, shift, low, high) {
  if (!notes?.length || low === null || high === null) return null;
  const options = [0, -1, 1, -2, 2].map((octave) => {
    const found = judge(notes, shift + 12 * octave, low, high);
    return { ...found, octave, cost: found.cost + 0.3 * Math.abs(octave) };
  });
  return smallest(options, (o) => [RANK[o.verdict], o.cost]);
}

/** The key that suits several voices at once, each in their own octave. */
export function groupKey(notes, people) {
  const known = people.filter((p) => p.low !== null && p.high !== null);
  if (!notes?.length || !known.length) return 0;
  const shifts = Array.from({ length: 2 * MAX_SHIFT + 1 }, (_, i) => i - MAX_SHIFT);
  const options = shifts.map((shift) => {
    const all = known.map((p) => place(notes, shift, p.low, p.high));
    const cost = all.reduce((sum, a) => sum + a.cost, 0) / all.length;
    return { shift, worst: Math.max(...all.map((a) => RANK[a.verdict])), cost: cost + 0.05 * Math.abs(shift) };
  });
  const own = options[MAX_SHIFT];
  const top = smallest(options, (o) => [o.worst, o.worst < 2 ? Math.abs(o.shift) : 0, o.cost]);
  return top.worst < own.worst || (own.worst === 2 && top.cost < 0.6 * own.cost) ? top.shift : 0;
}

export function bestFit(notes, low, high) {
  if (!notes?.length || low === null || high === null) return null;
  const at = (shift) => {
    const options = [0, -1, 1].map((octave) => {
      const found = judge(notes, shift + 12 * octave, low, high);
      return found && { ...found, octave, shift, cost: found.cost + 0.3 * Math.abs(octave) };
    });
    const [plain, ...others] = options;
    if (!plain) return null;
    const useful = others.filter(
      (o) =>
        RANK[o.verdict] < RANK[plain.verdict] ||
        (o.verdict === "hard" && plain.verdict === "hard" && o.cost < 0.5 * plain.cost),
    );
    return useful.length ? smallest(useful, (o) => [RANK[o.verdict], o.cost]) : plain;
  };
  const own = at(0);
  if (!own) return null;
  let best = own;
  if (own.verdict !== "great") {
    const others = [];
    for (let s = -MAX_SHIFT; s <= MAX_SHIFT; s++) if (s) others.push(at(s));
    let top = smallest(others, (o) => [RANK[o.verdict], Math.abs(o.shift), o.cost]);
    if (RANK[top.verdict] < RANK[own.verdict]) best = top;
    else {
      top = smallest(others, (o) => [o.cost + 0.05 * Math.abs(o.shift)]);
      if (own.verdict === "hard" && top.cost < 0.6 * own.cost) best = top;
    }
  }
  return {
    verdict: own.verdict, problem: own.problem, octave: own.octave,
    shift: best.shift, better: best.verdict, sing_octave: best.octave,
  };
}
