// The scrolling picture of a song: bars for the singer's notes, a line for yours.
// Songs in a language read from right to left run that way too, so their words read in order.

import { isNatural, noteName } from "./music.js";

const COLORS = {
  grid: "rgba(243,234,215,.07)",
  gridC: "rgba(243,234,215,.2)",
  label: "rgba(243,234,215,.6)",
  bar: "rgba(233,180,76,.34)",
  barNow: "rgba(233,180,76,.62)",
  edge: "#E9B44C",
  singer: "rgba(255,226,163,.95)",
  you: "#FF7A66",
  hit: "#7FE3B0",
  free: "rgba(243,234,215,.55)",
  now: "rgba(243,234,215,.75)",
  beat: "rgba(243,234,215,.05)",
  measure: "rgba(243,234,215,.2)",
  done: "rgba(127,227,176,.6)",
  word: "#F3EAD7",
  wordDone: "rgba(243,234,215,.45)",
};
const NARROW = 600; // phones held upright get a tighter picture

export class Highway {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(canvas);
    this.rtl = false; // time runs from right to left
    this.nowAt = 0.3; // where "now" sits across the picture
    this.plain = false; // leave out everything about what is being sung
    this.blind = false; // leave out the notes to sing
    this.setNotes([]);
    this.resize();
  }

  /**
   * notes and contour are already in the key and octave to show. extras:
   * beats and bars (times of the lines), words ([{at, text, midi}]), and
   * filled(i), the share of note i that was sung in tune.
   */
  setNotes(notes, contour = null, { beats = [], bars = [], words = [], filled = null } = {}) {
    this.setLanes([{ notes, contour, fills: filled ? [{ color: COLORS.done, share: filled }] : [] }], { beats, bars, words });
  }

  /**
   * The same for several people: lanes are [{notes, contour, fills}], one for
   * each octave, with fills [{color, share(i)}] for the people singing there.
   * glide: move the view to the new notes gradually.
   */
  setLanes(lanes, { beats = [], bars = [], words = [], glide = false } = {}) {
    Object.assign(this, { lanes, beats, bars, words });
    const notes = lanes.flatMap((lane) => lane.notes);
    // Fit the view to nearly all of the singing, so a rare extreme note doesn't squash it.
    const order = [...notes].sort((a, b) => a.midi - b.midi);
    const total = notes.reduce((sum, n) => sum + n.end - n.start, 0);
    const pitchAt = (share) => {
      let sum = 0;
      return order.find((n) => (sum += n.end - n.start) >= total * share)?.midi;
    };
    const low = pitchAt(0.01);
    const high = pitchAt(0.985) ?? order.at(-1)?.midi;
    const middle = notes.length ? (low + high) / 2 : 60;
    const span = Math.max(12, notes.length ? high - low + 6 : 0);
    this.goal = [middle - span / 2, middle + span / 2];
    if (!glide) [this.low, this.high] = this.goal;
  }

  resize() {
    const ratio = window.devicePixelRatio || 1;
    this.width = this.canvas.clientWidth;
    this.height = this.canvas.clientHeight;
    const narrow = this.width < NARROW;
    this.left = narrow ? 34 : 52; // room for note names
    this.perSecond = narrow ? 95 : 135; // pixels
    this.canvas.width = this.width * ratio;
    this.canvas.height = this.height * ratio;
    this.ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  }

  y(midi) {
    return this.height * (1 - (midi - this.low) / (this.high - this.low));
  }

  /** trace: [{at, shown, ok}]. live: the current moment, or null. */
  draw(position, trace, live) {
    this.drawAll(position, [{ trace, live }]);
  }

  /** voices: [{trace, live}], with a color and label for each when there are several. */
  drawAll(position, voices) {
    const { ctx, width, height, left: LEFT, perSecond: PER_SECOND } = this;
    if (!width) return;
    if (this.plain) voices = [];
    this.low += (this.goal[0] - this.low) * 0.08;
    this.high += (this.goal[1] - this.high) * 0.08;
    const past = (width - LEFT) * this.nowAt; // pixels
    const nowX = this.rtl ? width - LEFT - past : LEFT + past;
    const x = (at) => nowX + (at - position) * PER_SECOND * (this.rtl ? -1 : 1);
    const from = position - past / PER_SECOND;
    const to = position + (width - LEFT - past) / PER_SECOND;
    const edge = this.rtl ? 0 : LEFT; // where the notes' part of the picture begins
    const row = height / (this.high - this.low);
    ctx.clearRect(0, 0, width, height);

    ctx.lineWidth = 1;
    ctx.font = "12px 'Segoe UI Variable Text','Segoe UI',sans-serif";
    ctx.textBaseline = "middle";
    for (let m = Math.ceil(this.low); m <= this.high; m++) {
      if (!isNatural(m)) continue;
      const y = this.y(m);
      const isC = m % 12 === 0;
      ctx.strokeStyle = isC ? COLORS.gridC : COLORS.grid;
      ctx.beginPath();
      ctx.moveTo(edge, y);
      ctx.lineTo(edge + width - LEFT, y);
      ctx.stroke();
      if (row > 11 || isC) {
        ctx.fillStyle = COLORS.label;
        ctx.fillText(noteName(m), (this.rtl ? width - LEFT : 0) + (LEFT > 40 ? 14 : 5), y);
      }
    }

    ctx.save();
    ctx.beginPath();
    ctx.rect(edge, 0, width - LEFT, height);
    ctx.clip();

    for (const [times, color] of [[this.beats, COLORS.beat], [this.bars, COLORS.measure]]) {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (const at of times) {
        if (at < from || at > to) continue;
        ctx.moveTo(x(at), 0);
        ctx.lineTo(x(at), height);
      }
      ctx.stroke();
    }

    const thick = Math.max(9, Math.min(24, row * 0.95));
    for (const lane of this.blind ? [] : this.lanes) {
      for (const [i, note] of lane.notes.entries()) {
        if (note.end < from || note.start > to) continue;
        const active = note.start <= position && position < note.end;
        const w = Math.max(3, (note.end - note.start) * PER_SECOND);
        const a = this.rtl ? x(note.start) - w : x(note.start);
        const y = Math.max(thick / 2, Math.min(height - thick / 2, this.y(note.midi)));
        ctx.beginPath();
        ctx.roundRect(a, y - thick / 2, w, thick, 5);
        if (note.listen) {
          ctx.setLineDash([5, 4]);
        } else {
          ctx.fillStyle = active ? COLORS.barNow : COLORS.bar;
          ctx.fill();
          // The bar fills up as it's sung in tune, in one strip for each singer.
          const strip = thick / lane.fills.length;
          ctx.save();
          ctx.clip();
          for (const [k, { color, share }] of lane.fills.entries()) {
            const part = this.plain ? 0 : share(i);
            if (part <= 0.02) continue;
            ctx.fillStyle = color;
            const sung = Math.max(3, w * part);
            ctx.fillRect(this.rtl ? a + w - sung : a, y - thick / 2 + k * strip, sung, strip);
          }
          ctx.restore();
        }
        ctx.strokeStyle = COLORS.edge;
        ctx.lineWidth = active ? 2 : 1;
        ctx.stroke();
        ctx.setLineDash([]);
      }

      if (lane.contour) {
        const { hop, midi } = lane.contour;
        ctx.strokeStyle = COLORS.singer;
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        let open = false;
        const last = Math.min(midi.length - 1, Math.ceil(to / hop));
        for (let i = Math.max(0, Math.floor(from / hop)); i <= last; i++) {
          if (midi[i] == null) {
            open = false;
            continue;
          }
          const point = [x(i * hop), this.y(midi[i])];
          if (open) ctx.lineTo(...point);
          else ctx.moveTo(...point);
          open = true;
        }
        ctx.stroke();
      }
    }

    this.drawWords(from, to, x, position, thick);

    ctx.strokeStyle = COLORS.now;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(nowX, 0);
    ctx.lineTo(nowX, height);
    ctx.stroke();

    voices.forEach(({ trace, color }, i) =>
      this.drawTrace(trace, from, to, x, color, (i - (voices.length - 1) / 2) * 4)); // side by side when they agree
    this.drawLives(voices, nowX);
    ctx.restore();
  }

  /** Each syllable under the note it belongs to, or along the bottom while the notes are hidden. */
  drawWords(from, to, x, position, thick) {
    const { ctx } = this;
    ctx.font = "600 15px 'Segoe UI Variable Text','Segoe UI',sans-serif";
    ctx.direction = this.rtl ? "rtl" : "ltr";
    ctx.textAlign = "start"; // each word begins where it's sung and runs the way it's read
    let edge = -Infinity;
    let raised = 0;
    for (const { at, text, midi } of this.words) {
      if (at < from - 1 || at > to) continue;
      const start = x(at);
      const along = this.rtl ? -start : start;
      // Fast syllables take turns on two rows so they don't cover each other.
      raised = along < edge ? 1 - raised : 0;
      edge = along + ctx.measureText(text).width + 6;
      const lowest = this.height - 9 - raised * 17;
      const y = this.blind ? lowest : Math.min(lowest, this.y(midi) + thick / 2 + 12 + raised * 17);
      ctx.lineWidth = 4;
      ctx.lineJoin = "round";
      ctx.strokeStyle = "#0b1715";
      ctx.strokeText(text, start, y);
      ctx.fillStyle = at < position - 0.4 ? COLORS.wordDone : COLORS.word;
      ctx.fillText(text, start, y);
    }
    ctx.direction = "ltr";
  }

  drawTrace(trace, from, to, x, color, down) {
    const { ctx } = this;
    const clampY = (m) => Math.max(5, Math.min(this.height - 5, this.y(m) + down));
    ctx.lineCap = ctx.lineJoin = "round";
    for (let i = trace.length - 1; i > 0; i--) {
      const [a, b] = [trace[i - 1], trace[i]];
      if (b.at < from) break;
      if (a.at > to) continue;
      if (b.at - a.at > 0.08 || Math.abs(b.shown - a.shown) > 3) continue;
      ctx.strokeStyle = color ?? (b.ok === null ? COLORS.free : b.ok ? COLORS.hit : COLORS.you);
      ctx.globalAlpha = color && !b.ok ? 0.6 : 1;
      ctx.lineWidth = b.ok ? 6 : color ? 2 : 3.5; // thickness as well as colour shows a hit
      ctx.beginPath();
      ctx.moveTo(x(a.at), clampY(a.shown));
      ctx.lineTo(x(b.at), clampY(b.shown));
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  /** Everyone's current note. Labels that would cover each other move down. */
  drawLives(voices, nowX) {
    let free = -Infinity;
    const heard = voices.filter((v) => v.live).map((v) => ({ ...v, y: this.liveY(v.live) })).sort((a, b) => a.y - b.y);
    const room = this.height - 14 - 29 * (heard.length - 1);
    heard.forEach(({ live, color, label, y }, i) => {
      const at = Math.min(Math.max(y, free), room + 29 * i);
      free = at + 29;
      this.drawLive({ ...live, label: label ?? live.label }, nowX, color, at);
    });
  }

  liveY(live) {
    return Math.max(16, Math.min(this.height - 16, this.y(live.shown)));
  }

  drawLive({ shown, ok, diff, label }, nowX, color, labelY) {
    const { ctx } = this;
    const y = this.liveY({ shown });
    ctx.fillStyle = color ?? (ok === null ? "#F3EAD7" : ok ? COLORS.hit : COLORS.you);
    ctx.beginPath();
    ctx.arc(nowX, y, 8, 0, 7);
    ctx.fill();
    if (!label) return;
    const text = label + (ok === false ? (diff > 0 ? "  ↓ lower" : "  ↑ higher") : "");
    ctx.font = "600 14px 'Segoe UI Variable Text','Segoe UI',sans-serif";
    const w = ctx.measureText(text).width + 18;
    const left = this.rtl ? nowX + 16 : nowX - w - 16; // over what's already sung
    ctx.beginPath();
    ctx.roundRect(left, labelY - 13, w, 26, 13);
    ctx.fill();
    ctx.fillStyle = "#10201D";
    ctx.fillText(text, left + 9, labelY + 0.5);
  }

  close() {
    this.observer.disconnect();
  }
}
