// Finds the pitches of several people singing into one microphone.
//
// The loudest voice is found by adding up its overtones, then taken out of the
// sound, and the search goes again. Two people an octave apart share overtones,
// so only what a single voice would plausibly make is taken out: a voice's
// overtones fade smoothly, and anything sticking out belongs to somebody else.

const LOWEST = 65;
const HIGHEST = 1100;
const TOP = 5000; // overtones above this don't help
const SIZE = 4096;
const OVERTONES = 16;
// How much of the first voice's strength another needs before it counts.
const LIMITS = { other: 0.36, octave: 0.42 };

export const voicesBlock = SIZE;

/** In-place FFT of SIZE points. */
const cos = Float64Array.from({ length: SIZE / 2 }, (_, i) => Math.cos((2 * Math.PI * i) / SIZE));
const sin = Float64Array.from({ length: SIZE / 2 }, (_, i) => Math.sin((2 * Math.PI * i) / SIZE));
const hann = Float64Array.from({ length: SIZE }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / SIZE));
function fft(re, im) {
  for (let i = 1, j = 0; i < SIZE; i++) {
    let bit = SIZE >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      [re[i], re[j]] = [re[j], re[i]];
      [im[i], im[j]] = [im[j], im[i]];
    }
  }
  for (let len = 2; len <= SIZE; len <<= 1) {
    const step = SIZE / len;
    for (let i = 0; i < SIZE; i += len)
      for (let k = 0; k < len / 2; k++) {
        const [c, s] = [cos[k * step], -sin[k * step]];
        const [a, b] = [i + k, i + k + len / 2];
        const x = re[b] * c - im[b] * s;
        const y = re[b] * s + im[b] * c;
        re[b] = re[a] - x;
        im[b] = im[a] - y;
        re[a] += x;
        im[a] += y;
      }
  }
}

/** The spectrum, and its peaks as {hz, size}, evened out so a dark voice counts like a bright one. */
function spectrum(block, rate) {
  const re = Float64Array.from(block, (v, i) => v * hann[i]);
  const im = new Float64Array(SIZE);
  fft(re, im);
  const bins = Math.min(SIZE / 2 - 2, Math.ceil((TOP * SIZE) / rate));
  const mag = new Float64Array(bins + 2);
  for (let i = 0; i < mag.length; i++) mag[i] = Math.hypot(re[i], im[i]);
  let loudest = 0;
  for (const m of mag) loudest = Math.max(loudest, m);
  const peaks = [];
  for (let i = 3; i <= bins; i++) {
    const [a, b, c] = [mag[i - 1], mag[i], mag[i + 1]];
    if (b < a || b <= c || b < loudest * 0.004) continue;
    const [la, lb, lc] = [Math.log(a + 1e-12), Math.log(b), Math.log(c + 1e-12)];
    const shift = (la - lc) / (2 * (la - 2 * lb + lc));
    peaks.push({ hz: ((i + shift) * rate) / SIZE, size: (b / loudest) ** 0.5 });
  }
  return { mag, peaks };
}

/** The peak closest to a frequency, if any is close enough to be that overtone. */
function near(peaks, hz, slack) {
  let low = 0;
  let high = peaks.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (peaks[middle].hz < hz) low = middle + 1;
    else high = middle;
  }
  let best = null;
  for (const p of [peaks[low - 1], peaks[low]])
    if (p && Math.abs(p.hz - hz) <= slack && (!best || Math.abs(p.hz - hz) < Math.abs(best.hz - hz))) best = p;
  return best;
}

const weight = (hz, h) => (hz + 27) / (h * hz + 320);

function overtones(peaks, hz, bin) {
  const found = [];
  for (let h = 1; h <= OVERTONES && h * hz < TOP; h++) found.push(near(peaks, h * hz, Math.max(bin * 0.9, h * hz * 0.018)));
  return found;
}

function strength(found, hz) {
  let sum = 0;
  let missing = 0;
  found.forEach((p, i) => {
    if (p) sum += weight(hz, i + 1) * p.left;
    else if (i < 6) missing += weight(hz, i + 1);
  });
  return sum - 0.12 * missing;
}

/** The exact pitch, from the overtones that are really there. */
function refine(found, hz) {
  let [sum, total] = [0, 0];
  found.slice(0, 8).forEach((p, i) => {
    if (!p) return;
    const w = p.left * (i + 1);
    sum += (w * p.hz) / (i + 1);
    total += w;
  });
  return total ? sum / total : hz;
}

/** Up to `most` voices in a block of voicesBlock samples: {level, voices: [{hz, strength}], mag}, strongest first. */
export function detectVoices(block, rate, most, limits = LIMITS) {
  let power = 0;
  for (const v of block) power += v * v;
  const level = Math.sqrt(power / block.length);
  if (level < 0.002) return { level, voices: [], mag: null };
  const bin = rate / SIZE;
  const { mag, peaks } = spectrum(block, rate);
  for (const p of peaks) p.left = p.size;
  const voices = [];
  while (voices.length < most) {
    let best = null;
    const loud = [...peaks].sort((a, b) => b.left - a.left).slice(0, 14);
    for (const p of loud)
      for (let part = 1; part <= 5; part++) {
        const hz = p.hz / part;
        if (hz < LOWEST || hz > HIGHEST || p.left < 0.02) continue;
        if (voices.some((v) => Math.abs(12 * Math.log2(hz / v.hz)) < 0.6)) continue;
        const found = overtones(peaks, hz, bin);
        const power = strength(found, hz);
        if (!best || power > best.power) best = { hz, found, power };
      }
    if (!best || best.power <= 0.25) break;
    const hz = refine(best.found, best.hz);
    const first = voices[0];
    if (first) {
      const ratio = voices.map((v) => Math.log2(hz / v.hz)).some((o) => Math.abs(o - Math.round(o)) < 0.04);
      if (best.power < first.strength * (ratio ? limits.octave : limits.other)) break;
    }
    voices.push({ hz, strength: best.power });
    const sizes = best.found.map((p) => p?.left ?? 0);
    best.found.forEach((p, i) => {
      if (!p) return;
      const around = [sizes[i - 1], sizes[i + 1]].filter((s) => s !== undefined);
      const smooth = around.reduce((a, b) => a + b, 0) / (around.length || 1);
      p.left -= Math.min(p.left, Math.max(smooth * 1.15, sizes[i] * 0.35));
    });
  }
  return { level, voices, mag };
}

// Is somebody singing this note, and is somebody singing it an octave higher?
// Two people an octave apart make nearly the same overtones as one, but in
// different proportions. These weights were fitted to 64,000 moments of eight
// recorded singers, alone and paired with a copy of themselves an octave away.
const LOW = [0.3166, -0.1601, 0.3974, -0.101, 0.2387, -0.1234, 0.1561, -0.07239, 0.06231, -0.04516, 0.07133, -0.06746, 0.08976, -0.08628, 0.04706, -0.11, -0.0424, 0.2493, 0.05268, -0.05405, 0.03563, -0.005445, 0.01433, -0.004268, 0.002299, -0.003947, -0.01047, -0.02502, -0.003227, -0.01093, -0.001971, -0.03433, -0.008462, -0.7809, 0.1144, -0.1101, 6.26];
const HIGH = [-0.1143, 0.3204, -0.1756, 0.08083, -0.1471, 0.1453, -0.1425, 0.1431, -0.1188, 0.1208, -0.1291, 0.1623, -0.1634, 0.1731, -0.1997, 0.153, 0.08564, -0.2505, -0.03942, 0.06234, -0.02813, 0.004187, -0.03135, -0.01641, -0.0007175, 0.009989, 0.01543, 0.03725, -0.0007836, 0.02946, -0.007719, 0.01619, -0.1664, 0.5847, -0.128, 0.07924, -0.5186];

function score(weights, features) {
  let sum = weights[features.length];
  for (let i = 0; i < features.length; i++) sum += weights[i] * features[i];
  return sum;
}

/** {low, high}: above 0 means a voice at hz, and one at twice hz. */
function octaves(mag, rate, hz) {
  const bin = rate / SIZE;
  let best = null;
  for (let cents = -30; cents <= 30; cents += 10) {
    const base = hz * 2 ** (cents / 1200);
    const sizes = new Float64Array(OVERTONES);
    let total = 0;
    for (let h = 1; h <= OVERTONES; h++) {
      const at = (h * base) / bin;
      const slack = Math.max(1.2, at * 0.012);
      const last = Math.min(mag.length - 1, Math.floor(at + slack));
      for (let i = Math.max(0, Math.ceil(at - slack)); i <= last; i++) sizes[h - 1] = Math.max(sizes[h - 1], mag[i]);
      total += Math.sqrt(sizes[h - 1] / h);
    }
    if (!best || total > best.total) best = { total, sizes, base };
  }
  const power = best.sizes.map((v) => v * v);
  const all = power.reduce((a, b) => a + b, 1e-12);
  const height = Math.log2(best.base / 200);
  const shape = Array.from(power, (v) => Math.log(v / all + 1e-5));
  let [odd, even] = [1e-9, 1e-9];
  power.forEach((v, i) => (i % 2 ? (even += v) : (odd += v)));
  const lean = Math.log(odd / even);
  const features = [...shape, ...shape.map((v) => v * height), height, height * height, lean, lean * height];
  return { low: score(LOW, features), high: score(HIGH, features) };
}

// Seconds the octave decisions are averaged over. People join in and stop far less often than notes change.
const MEMORY = { low: 0.7, high: 0.7, below: 0.3 };
// How sure to be that somebody sings in the lowest expected octave, an octave
// above it, and an octave below it.
const SURE = { low: 0.3, high: 0, below: 3 };

/** Follows the voices from one block to the next. */
export class VoiceTracker {
  constructor(rate, most) {
    Object.assign(this, { rate, most });
    this.reset();
  }

  reset() {
    Object.assign(this, { low: 0, high: 0, below: 0, last: -Infinity });
  }

  /**
   * time: seconds, for the averaging. expected: the tune at this moment, in the
   * lowest octave anyone here is singing in, as a frequency.
   * Returns {level, voices: [{hz, strength}]}.
   */
  next(block, time, expected) {
    const { level, voices, mag } = detectVoices(block, this.rate, this.most);
    if (!voices.length) return { level, voices };
    const gap = time - this.last;
    const keep = (name) => (gap > 1 ? 0 : Math.exp(-gap / MEMORY[name]));
    this.last = time;
    const follow = (name, value) =>
      (this[name] = keep(name) * this[name] + (1 - keep(name)) * Math.max(-8, Math.min(8, value)));

    const [{ hz, strength }] = voices;
    const base = hz * 2 ** Math.round(Math.log2(expected / hz)); // the same note, in the expected octave
    const here = octaves(mag, this.rate, base);
    const low = follow("low", here.low);
    const high = follow("high", here.high);
    const below = follow("below", base / 2 >= LOWEST ? octaves(mag, this.rate, base / 2).low : -8);

    const heard = [];
    const add = (pitch) => heard.push({ hz: pitch, strength });
    if (below > SURE.below) add(base / 2);
    if (low > SURE.low || (high <= SURE.high && !heard.length)) add(base);
    if (high > SURE.high) add(base * 2);
    for (const voice of voices.slice(1)) {
      const apart = Math.log2(voice.hz / base);
      if (Math.abs(apart - Math.round(apart)) > 0.05) heard.push(voice);
    }
    return { level, voices: heard.slice(0, this.most) };
  }
}
