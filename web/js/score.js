// Compares what was sung with the notes of the song.

import { foldTo } from "./music.js";

// How far off (in semitones) still counts as in tune.
export const TOLERANCE = { easy: 1, normal: 0.6, strict: 0.35 };
const GRACE = 0.08; // seconds early or late that is forgiven

export class Scorer {
  /** notes: {start, end, midi}. contour: optional {hop, midi[]} with the singer's exact pitch. */
  constructor(notes, contour, difficulty) {
    this.notes = notes;
    this.contour = contour;
    this.tolerance = TOLERANCE[difficulty];
    this.reset();
  }

  reset() {
    this.credit = new Float64Array(this.notes.length);
    this.drift = new Float64Array(this.notes.length);
    this.sung = new Float64Array(this.notes.length);
    this.last = null;
  }

  /** Index of the note at (or nearest to) a position. */
  nearest(position) {
    let low = 0;
    let high = this.notes.length - 1;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (this.notes[middle].end < position) low = middle + 1;
      else high = middle;
    }
    const before = this.notes[low - 1];
    const here = this.notes[low];
    if (before && here.start > position && position - before.end < here.start - position)
      return low - 1;
    return low;
  }

  /**
   * Add one moment of singing. Returns {shown, ok, diff}: the sung pitch moved
   * into the song's octave, whether it's in tune (null between notes), and how
   * far off it is in semitones.
   */
  add(position, midi) {
    const step = this.last === null ? 0 : position - this.last;
    this.last = position;
    if (midi === null || !this.notes.length) return null;
    const index = this.nearest(position);
    const note = this.notes[index];
    const shown = foldTo(midi, note.midi);
    if (position < note.start - GRACE || position > note.end + GRACE)
      return { shown, ok: null, diff: 0 };

    let best = { index, diff: shown - note.midi };
    for (const i of [index - 1, index + 1]) {
      const other = this.notes[i];
      if (!other || position < other.start - GRACE || position > other.end + GRACE) continue;
      const diff = foldTo(midi, other.midi) - other.midi;
      if (Math.abs(diff) < Math.abs(best.diff)) best = { index: i, diff };
    }
    // Following the singer's own bends is right too.
    const exact = this.contour?.midi[Math.round(position / this.contour.hop)];
    if (exact != null) {
      const diff = foldTo(midi, exact) - exact;
      if (Math.abs(diff) < Math.abs(best.diff)) best.diff = diff;
    }
    const off = Math.abs(best.diff);
    if (step > 0 && step < 0.1) {
      this.sung[best.index] += step;
      this.drift[best.index] += step * best.diff;
      if (off <= this.tolerance) this.credit[best.index] += step;
      else if (off <= this.tolerance * 1.5) this.credit[best.index] += step / 2;
    }
    return { shown, ok: off <= this.tolerance, diff: best.diff };
  }

  /** 0 to 1 for one note. Nobody fills a note edge to edge, so 80% is full marks. */
  noteScore(index) {
    const { start, end } = this.notes[index];
    return Math.min(1, this.credit[index] / ((end - start) * 0.8));
  }

  /** Totals for the notes that start between two positions. */
  summary(from = -Infinity, to = Infinity) {
    let length = 0;
    let earned = 0;
    let hit = 0;
    let count = 0;
    let drift = 0;
    let sung = 0;
    this.notes.forEach((note, i) => {
      if (note.start < from || note.start >= to) return;
      const size = note.end - note.start;
      const score = this.noteScore(i);
      length += size;
      earned += size * score;
      count += 1;
      if (score >= 0.5) hit += 1;
      drift += this.drift[i];
      sung += this.sung[i];
    });
    return {
      score: length ? Math.round((100 * earned) / length) : 0,
      hit,
      count,
      sung,
      drift: sung ? drift / sung : 0,
    };
  }
}
