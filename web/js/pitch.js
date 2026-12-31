// YIN pitch detection on one block of samples.

const LOWEST = 65; // Hz (C2). Mains hum sits at 50 or 60, just below.
const HIGHEST = 1200;
const WINDOW = 0.0215; // seconds compared at each lag

export const blockSize = (rate) => Math.ceil(rate * WINDOW) + Math.ceil(rate / LOWEST) + 2;

export function detect(block, rate) {
  const size = Math.ceil(rate * WINDOW);
  const maxLag = Math.ceil(rate / LOWEST);
  const minLag = Math.floor(rate / HIGHEST);

  let sum = 0;
  for (let i = 0; i < block.length; i++) sum += block[i] * block[i];
  const level = Math.sqrt(sum / block.length);
  if (level < 0.002) return { hz: 0, level };

  const curve = new Float32Array(maxLag + 2);
  curve[0] = 1;
  let running = 0;
  for (let lag = 1; lag <= maxLag + 1; lag++) {
    let difference = 0;
    for (let i = 0; i < size; i++) {
      const d = block[i] - block[i + lag];
      difference += d * d;
    }
    running += difference;
    curve[lag] = running > 0 ? (difference * lag) / running : 1;
  }

  let lag = 0;
  for (let i = minLag; i <= maxLag; i++) {
    if (curve[i] < 0.15) {
      while (i < maxLag && curve[i + 1] < curve[i]) i++;
      lag = i;
      break;
    }
  }
  if (!lag) {
    lag = minLag;
    for (let i = minLag; i <= maxLag; i++) if (curve[i] < curve[lag]) lag = i;
    if (curve[lag] > 0.3) return { hz: 0, level };
  }
  // Still falling at the edge means the real pitch is lower: hum, not singing.
  if (curve[lag + 1] < curve[lag]) return { hz: 0, level };
  const [a, b, c] = [curve[lag - 1], curve[lag], curve[lag + 1]];
  const bend = a - 2 * b + c;
  const exact = lag + (bend > 0 ? (a - c) / (2 * bend) : 0);
  return { hz: rate / exact, level };
}
