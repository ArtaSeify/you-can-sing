// Note names and small pitch helpers. Pitches are MIDI numbers (60 = middle C).

const NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];

export const noteName = (midi) => {
  const n = Math.round(midi);
  return NAMES[((n % 12) + 12) % 12] + (Math.floor(n / 12) - 1);
};
export const isNatural = (midi) => !NAMES[((Math.round(midi) % 12) + 12) % 12].includes("♯");
export const toHz = (midi) => 440 * 2 ** ((midi - 69) / 12);
export const toMidi = (hz) => 69 + 12 * Math.log2(hz / 440);

/** Move a pitch by whole octaves until it sits as close as possible to target. */
export const foldTo = (midi, target) => midi - 12 * Math.round((midi - target) / 12);

const VOICES = [
  ["bass", 40, 64],
  ["baritone", 45, 69],
  ["tenor", 48, 72],
  ["alto", 53, 77],
  ["mezzo-soprano", 57, 81],
  ["soprano", 60, 84],
];
/** The usual choir voice whose middle is nearest. Only a rough guide. */
export const voiceType = (low, high) => {
  const middle = (low + high) / 2;
  const distance = ([, a, b]) => Math.abs((a + b) / 2 - middle);
  return VOICES.reduce((best, v) => (distance(v) < distance(best) ? v : best))[0];
};

/** A person's voice as a label, such as "Tenor", or "" before their voice is tested. */
export const voiceLabel = ({ low, high }) => {
  if (low === null) return "";
  const type = voiceType(low, high);
  return type[0].toUpperCase() + type.slice(1);
};

export const median = (values) => {
  const s = [...values].sort((a, b) => a - b);
  return s.length ? s[s.length >> 1] : NaN;
};

const RTL = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]/;
/** Whether text is mostly in a script read from right to left, such as Farsi, Arabic, or Hebrew. Or with any: has some of it. */
export const rightToLeft = (text, any = false) => {
  const letters = text.match(/\p{L}/gu) ?? [];
  const found = letters.filter((c) => RTL.test(c)).length;
  return any ? found > 0 : found > letters.length / 2;
};

export const clock = (seconds) => {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
