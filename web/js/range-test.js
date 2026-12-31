// The voice test: finds the lowest and highest notes that feel comfortable.

import { Mic, audioContext, micProblem, tone } from "./audio.js";
import { median, noteName, voiceType } from "./music.js";
import { api, button, h, state, toast } from "./ui.js";

const STEPS = [
  {
    id: "start",
    title: "Sing a comfortable “ah”",
    text: "Use the volume of normal speech. Hold it until the note is caught.",
  },
  {
    id: "low",
    title: "Now go down, step by step",
    text: "Sing a little lower each time and hold each note for a moment. Stop when it gets breathy or croaky.",
    done: "That's my lowest",
  },
  {
    id: "high",
    title: "Now go up, step by step",
    text: "Climb one small step at a time and hold each note. Use your normal singing voice, and stop before it strains or flips into a thin, airy sound.",
    done: "That's my highest",
  },
];
const FIRST = 33;
const LAST = 88;
const STRIDE = 5; // semitones; a bigger leap is a squeak or a misheard note, not a step

/** A keyboard strip that shows a range and the note being sung. */
export function keyboard(low, high) {
  const keys = new Map();
  const strip = h(".keys");
  for (let m = FIRST; m <= LAST; m++) {
    const black = noteName(m).includes("♯");
    const key = h("span.key", !black && m % 12 === 0 ? noteName(m) : "");
    if (black) key.classList.add("black");
    keys.set(m, key);
    strip.append(key);
  }
  const mark = (a, b) => keys.forEach((key, m) => key.classList.toggle("in", m >= a && m <= b));
  let lit;
  const light = (m) => {
    if (m === lit) return;
    keys.get(lit)?.classList.remove("now");
    keys.get((lit = m))?.classList.add("now");
  };
  mark(low, high);
  return { strip, mark, light };
}

export function rangeTest(page, go) {
  const found = {};
  let step = 0;
  let mic;
  let closed = false;
  let recent = [];
  let loudness = 0;
  const board = keyboard(1, 0);
  const title = h("h2");
  const text = h("p");
  const now = h(".big-note", "–");
  const best = h("p.status");
  const actions = h(".row");
  const intro = button("Start the test", begin, "primary");

  title.textContent = "Find your range";
  text.textContent =
    "This takes about a minute. The app finds the lowest and highest notes you can sing comfortably, then uses them to pick songs and keys for you. Hum for a moment first to warm up.";
  actions.append(intro);
  page.append(h("section.panel.range", title, text, now, best, board.strip, actions));

  async function begin() {
    intro.disabled = true;
    try {
      const opened = await Mic.open(state.settings.mic_id, hear);
      if (closed) return opened.close();
      mic = opened;
      show();
    } catch (error) {
      if (!closed) toast(micProblem(error));
      intro.disabled = false;
    }
  }

  function show() {
    const { title: heading, text: words, done, id } = STEPS[step];
    recent = [];
    title.textContent = heading;
    text.textContent = words;
    best.textContent = "";
    actions.replaceChildren(
      ...(done ? [button(done, next, "primary")] : []),
      button("Start over", restart),
    );
    if (id === "high") best.textContent = `Highest so far: ${noteName(found.high)}`;
    if (id === "low") best.textContent = `Lowest so far: ${noteName(found.low)}`;
  }

  function restart() {
    step = 0;
    loudness = 0;
    for (const key of Object.keys(found)) delete found[key];
    board.mark(1, 0);
    show();
  }

  function next() {
    step += 1;
    if (step < STEPS.length) return show();
    result();
  }

  function hear({ time, midi, level }) {
    // Once we know how loud this voice is, ignore hum and room noise well below it.
    if (loudness && level < loudness * 0.12) midi = null;
    now.textContent = midi === null ? "–" : noteName(midi);
    board.light(midi === null ? null : Math.round(midi));
    recent.push({ time, midi, level });
    const length = STEPS[step]?.id === "start" ? 1.2 : 0.8;
    while (recent.length && time - recent[0].time > length) recent.shift();
    if (!STEPS[step] || recent.length < 20 || time - recent[0].time < length - 0.05) return;
    const voiced = recent.filter((r) => r.midi !== null).map((r) => r.midi);
    if (voiced.length < recent.length * 0.9) return;
    const middle = median(voiced);
    if (voiced.filter((m) => Math.abs(m - middle) < 0.7).length < voiced.length * 0.9) return;

    const note = Math.round(middle);
    if (STEPS[step].id === "start") {
      found.low = found.high = note;
      loudness = median(recent.map((r) => r.level));
      board.mark(note, note);
      next();
    } else if (STEPS[step].id === "low" && note < found.low && note >= found.low - STRIDE) {
      found.low = note;
      best.textContent = `Lowest so far: ${noteName(note)}`;
    } else if (STEPS[step].id === "high" && note > found.high && note <= found.high + STRIDE) {
      found.high = note;
      best.textContent = `Highest so far: ${noteName(note)}`;
    } else if (STEPS[step].id === "low" ? note < found.low : note > found.high) {
      best.textContent = `${noteName(note)} is a big jump. Go there in smaller steps, so it counts.`;
    }
    board.mark(found.low, found.high);
  }

  function result() {
    mic.close();
    mic = null;
    board.light(null);
    title.textContent = "Your range";
    text.textContent =
      "Check that both ends feel comfortable, not just possible. Use the arrows to adjust them.";
    const nudge = (end, by) => () => {
      const value = found[end] + by;
      if (value < FIRST || value > LAST) return;
      found[end] = value;
      tone(value, audioContext().currentTime, 0.8);
      draw();
    };
    const row = (label, end) => {
      const value = h("strong.end-note");
      row[end] = value;
      return h(
        ".range-end",
        h("span", label),
        h("button.button.small", { onclick: nudge(end, -1), ariaLabel: `${label} down` }, "▼"),
        value,
        h("button.button.small", { onclick: nudge(end, 1), ariaLabel: `${label} up` }, "▲"),
      );
    };
    const ends = h(".range-ends", row("Lowest", "low"), row("Highest", "high"));
    const save = button("Save my range", store, "primary");
    function draw() {
      row.low.textContent = noteName(found.low);
      row.high.textContent = noteName(found.high);
      now.textContent = `${noteName(found.low)} – ${noteName(found.high)}`;
      board.mark(found.low, found.high);
      const span = found.high - found.low;
      save.disabled = span < 3;
      best.textContent =
        span < 3
          ? "That's too narrow to work with. Start over and hold each note a little longer."
          : `${span} semitones, roughly a ${voiceType(found.low, found.high)}. Ranges grow with practice, so test again in a few weeks.`;
    }
    async function store() {
      try {
        state.profile = await api("profile", "PUT", { low: found.low, high: found.high });
        const me = state.people.find((p) => p.id === state.current);
        Object.assign(me, { low: found.low, high: found.high });
        window.dispatchEvent(new Event("personchange")); // the menu shows the voice type
        go("songs");
      } catch (error) {
        toast(error.message);
      }
    }
    text.after(ends);
    actions.replaceChildren(
      save,
      button("Start over", () => {
        ends.remove();
        page.replaceChildren();
        cleanup();
        cleanup = rangeTest(page, go);
      }),
    );
    draw();
  }

  let cleanup = () => {
    closed = true;
    mic?.close();
  };
  return () => cleanup();
}
