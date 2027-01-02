// Free mode: no song and nothing to match. It names the note being sung and times how long each one is held.

import { Mic, audioContext, micProblem } from "./audio.js";
import { range } from "./exercises.js";
import { Highway } from "./highway.js";
import { median, noteName } from "./music.js";
import { keyboard } from "./range-test.js";
import { button, everyFrame, h, local, state, toast } from "./ui.js";

const CLOSE = 0.25; // semitones from the middle of a note that count as in tune
const AWAY = 0.75; // semitones from the held pitch that make it another note
const GAP = 0.2; // seconds of silence or another pitch that end a note; shorter is a slip
const SHORTEST = 0.7; // seconds worth listing
const SLIP = 2; // semitones; further off than this is misheard, not vibrato
const SPAN = 17; // semitones in view
const MOST = 30; // notes listed

/** Finds held notes in a stream of pitches. Anywhere between two notes counts too, as long as it's held. */
export class Holds {
  /** onEnd({pitch, seconds, drift, wobble}) gets every note of at least SHORTEST seconds. */
  constructor(onEnd) {
    this.onEnd = onEnd;
    this.begin();
  }

  begin() {
    this.sung = []; // {time, midi} of the current note
    this.other = []; // what came after it, until it's clear whether the note ended
  }

  get seconds() {
    return this.sung.length ? this.sung.at(-1).time - this.sung[0].time : 0;
  }

  hear(time, midi) {
    const { sung, other } = this;
    if (!other.length) {
      if (this.same(midi)) return void sung.push({ time, midi });
      if (!sung.length) return;
    }
    other.push({ time, midi });
    if (time - other[0].time < GAP) return;
    // One moment apart is a slip or vibrato. Mostly apart is the end of this note.
    this.other = [];
    const ended = other.filter((s) => !this.same(s.midi)).length > other.length / 2;
    if (!ended) return void sung.push(...other.filter((s) => s.midi !== null && Math.abs(s.midi - sung.at(-1).midi) < SLIP));
    this.end();
    for (const s of other) this.hear(s.time, s.midi); // the next note may have begun
  }

  /** Whether a pitch belongs to the current note. A slow drift does, a slide doesn't. */
  same(midi) {
    if (midi === null) return false;
    const pitches = (part) => mean(part.map((s) => s.midi));
    const { sung } = this;
    if (!sung.length) return true;
    return Math.abs(midi - pitches(sung.slice(-45))) < AWAY && Math.abs(midi - pitches(sung.slice(0, 45))) < AWAY * 2;
  }

  end() {
    const { sung, seconds } = this;
    this.begin();
    if (seconds < SHORTEST) return;
    // The voice slides into and out of a note, so judge what's between.
    const body = sung.filter((s) => s.time > sung[0].time + 0.15 && s.time < sung.at(-1).time - 0.1);
    // Averages over a fifth of a second leave vibrato out of it.
    const parts = new Map();
    for (const s of body) {
      const part = Math.floor((s.time - body[0].time) / 0.2);
      parts.set(part, [...(parts.get(part) ?? []), s.midi]);
    }
    const levels = [...parts.values()].map(mean);
    const pitch = median(levels);
    const third = Math.ceil(levels.length / 3);
    this.onEnd({
      pitch,
      seconds,
      drift: median(levels.slice(-third)) - median(levels.slice(0, third)),
      wobble: Math.sqrt(levels.reduce((sum, l) => sum + (l - pitch) ** 2, 0) / levels.length),
    });
  }
}

const mean = (values) => values.reduce((a, b) => a + b) / values.length;

const tuning = (midi) => {
  const off = midi - Math.round(midi);
  return Math.abs(off) <= CLOSE ? "in tune" : off > 0 ? "a bit high" : "a bit low";
};
const steadiness = ({ drift, wobble }) =>
  drift < -0.3 ? "Sank toward the end" : drift > 0.3 ? "Rose toward the end" : wobble > 0.2 ? "Wavered" : "Steady";
const time = (seconds) => `${seconds.toFixed(1)} s`;

export function free(page) {
  const { low, high } = range();
  let mic = null;
  let wanted = false; // listening, or about to
  let stopDrawing = () => {};
  let trace = [];
  let heard = null; // the newest frame
  let longest = 0;
  let stoppedAt = 0;
  let middle = (low + high) / 2;

  const canvas = h("canvas.highway.free-sung", { ariaLabel: "The notes you've just sung" });
  const name = h(".big-note", "–");
  const needle = h(".tuner-needle");
  const verdict = h("p.quiet", "Press Start and sing anything.");
  const holding = h("strong", time(0));
  const best = h("strong", "–");
  const board = state.profile.low === null ? keyboard(1, 0) : keyboard(low, high);
  const start = button("Start", toggle, "primary");
  const list = h(".list");
  const empty = h("p.quiet", "Hold a note for about a second and it shows up here.");
  page.append(
    h(".row", h("h1.grow", "Free mode"), start),
    h("p.lead", "Sing whatever you like. The app shows which notes you're singing and how long and steadily you hold them. Green means you're close to the middle of a note."),
    h(
      "section.panel.free-now",
      name,
      h(".tuner", h(".tuner-track", h(".tuner-band"), needle), h(".tuner-ends", h("span", "Low"), verdict, h("span", "High"))),
      h(".free-time", h("span.quiet", "Holding"), holding),
      h(".free-time", h("span.quiet", "Longest"), best),
    ),
    canvas,
    board.strip,
    h("h2", "Notes you held"),
    h(".free-held", empty, list),
  );
  const view = new Highway(canvas);
  look();
  [view.low, view.high] = view.goal;
  view.nowAt = 0.94; // nothing is coming up, so nearly all of the picture is what was sung

  const holds = new Holds((note) => {
    if (note.seconds > longest) best.textContent = time((longest = note.seconds));
    empty.hidden = true;
    list.prepend(
      h(
        ".result-row",
        h("strong.free-name", noteName(note.pitch)),
        h("span.grow", `${steadiness(note)}, ${tuning(note.pitch)}`),
        h("strong", time(note.seconds)),
      ),
    );
    if (list.children.length > MOST) list.lastChild.remove();
  });

  function look() {
    view.goal = [middle - SPAN / 2, middle + SPAN / 2];
  }

  function hear({ time: at, midi }) {
    heard = { at, midi };
    holds.hear(at, midi);
    if (midi === null) return;
    trace.push({ at, shown: midi, ok: Math.abs(midi - Math.round(midi)) <= CLOSE || null });
    if (trace.length > 4000) trace = trace.slice(-3000);
    // The picture follows the voice once it gets near an edge.
    const room = SPAN / 2 - 3;
    middle = Math.max(midi - room, Math.min(midi + room, middle));
    look();
  }

  function draw() {
    const now = audioContext().currentTime - 0.04; // about when the newest pitch was sung
    const midi = heard && now - heard.at < 0.15 ? heard.midi : null;
    view.draw(now, trace, midi === null ? null : { shown: midi, ok: Math.abs(midi - Math.round(midi)) <= CLOSE || null, label: "" });
    name.textContent = midi === null ? "–" : noteName(midi);
    board.light(midi === null ? null : Math.round(midi));
    needle.hidden = midi === null;
    if (midi !== null) {
      needle.style.left = `${50 + (midi - Math.round(midi)) * 100}%`;
      needle.classList.toggle("ok", tuning(midi) === "in tune");
    }
    verdict.textContent = midi === null ? "Listening…" : tuning(midi);
    holding.textContent = time(holds.seconds);
  }

  async function toggle() {
    if (wanted) return stop();
    wanted = true;
    start.textContent = "Stop";
    verdict.textContent = "Starting your microphone…";
    try {
      const opened = await Mic.open(state.settings.mic_id, hear);
      if (!wanted || mic) return opened.close();
      mic = opened;
      stopDrawing = everyFrame(draw);
    } catch (error) {
      if (!wanted) return;
      stop();
      toast(micProblem(error));
    }
  }

  function stop() {
    wanted = false;
    if (mic) stoppedAt = audioContext().currentTime;
    mic?.close();
    mic = null;
    stopDrawing();
    holds.end();
    heard = null;
    start.textContent = "Start";
    name.textContent = "–";
    needle.hidden = true;
    board.light(null);
    verdict.textContent = "Stopped.";
    holding.textContent = time(0);
  }

  needle.hidden = true;
  // A new size wipes the picture, so draw it again even while not listening.
  const sized = new ResizeObserver(() => mic || view.draw(stoppedAt, trace, null));
  sized.observe(canvas);
  const hidden = () => {
    if (local && document.hidden && wanted) stop();
  };
  document.addEventListener("visibilitychange", hidden);
  return () => {
    sized.disconnect();
    document.removeEventListener("visibilitychange", hidden);
    if (wanted) stop();
    view.close();
  };
}
