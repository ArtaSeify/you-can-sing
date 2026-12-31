// The practice exercises inside lessons. Each one listens and gives feedback.

import { Mic, audioContext, delays, micProblem, tone } from "./audio.js";
import { Highway } from "./highway.js";
import { foldTo, median, noteName } from "./music.js";
import { Scorer, TOLERANCE } from "./score.js";
import { button, everyFrame, h, state } from "./ui.js";

let stopCurrent = () => {};
/** Stops whichever exercise is running, for example when leaving the page. */
export const stopExercise = () => stopCurrent();

/** The singer's range, or a middling guess before the voice test. */
export const range = () =>
  state.profile.low === null
    ? { low: 50, high: 67 }
    : { low: Math.round(state.profile.low), high: Math.round(state.profile.high) };

/** A comfortable starting note that leaves room for `reach` semitones above. */
function rootFor(reach) {
  const { low, high } = range();
  const spare = Math.max(0, high - low - reach);
  return Math.round(low + Math.min(5, spare / 2));
}

export function exerciseCard(spec, onPass) {
  const stage = h(".stage");
  const status = h("p.status", { ariaLive: "polite" }, "");
  const start = button("Start", run, "primary");
  const card = h("section.exercise", h("h3", spec.title), h("p", spec.text), stage, status, h(".row", start));
  const cleanups = [];
  let listener = () => {};

  function stop() {
    cleanups.splice(0).forEach((fn) => fn());
    listener = () => {};
    stopCurrent = () => {};
    start.textContent = "Try again";
    start.onclick = run;
  }

  function finish(passed, message) {
    stop();
    status.textContent = message;
    card.classList.toggle("passed", passed || card.classList.contains("passed"));
    if (passed) onPass?.();
  }

  async function run() {
    stopCurrent();
    let live = true;
    cleanups.push(() => (live = false));
    stopCurrent = () => {
      stop();
      status.textContent = "Stopped.";
    };
    start.textContent = "Stop";
    start.onclick = () => stopCurrent();
    status.textContent = "Starting your microphone…";
    try {
      const mic = await Mic.open(state.settings.mic_id, (frame) => listener(frame));
      if (!live) return mic.close();
      cleanups.push(() => mic.close());
    } catch (error) {
      if (live) finish(false, micProblem(error));
      return;
    }
    stage.replaceChildren();
    KINDS[spec.kind](spec, {
      stage,
      finish,
      say: (text) => (status.textContent = text),
      listen: (fn) => (listener = fn),
      cleanup: (fn) => cleanups.push(fn),
    });
  }

  return card;
}

/** An up-and-down meter: the dot is your voice, the band in the middle is the target. */
function meter(stage) {
  const dot = h(".meter-dot");
  const fill = h(".meter-fill");
  const name = h(".meter-name", "–");
  stage.append(h(".meter", h(".meter-band"), dot), h(".meter-side", name, h(".meter-progress", fill)));
  return {
    name: (text) => (name.textContent = text),
    progress: (share) => (fill.style.width = `${Math.min(100, share * 100)}%`),
    voice(diff, ok) {
      dot.style.opacity = diff === null ? 0 : 1;
      if (diff === null) return;
      dot.style.top = `${50 - Math.max(-4, Math.min(4, diff)) * 11}%`;
      dot.classList.toggle("ok", ok);
    },
  };
}

const KINDS = {
  /** Listen to a note, then hold it in tune long enough. */
  hold(spec, { stage, finish, say, listen, cleanup }) {
    const ctx = audioContext();
    const root = rootFor(Math.max(...spec.notes));
    const view = meter(stage);
    const seconds = spec.seconds ?? 1.5;
    let index = -1;
    let target;
    let held;
    let openAt;
    let last;
    let quiet = () => {};
    cleanup(() => quiet());

    function playNote() {
      quiet();
      const at = ctx.currentTime + 0.1;
      quiet = tone(target, at, 1.3);
      openAt = at + 1.45 + delays().total / 1000; // don't let it hear its own tone
      last = null;
      say("Listen…");
    }
    function next() {
      index += 1;
      if (index === spec.notes.length) return finish(true, "Well done, you matched every note.");
      target = root + spec.notes[index];
      held = 0;
      view.name(`${noteName(target)}  ·  note ${index + 1} of ${spec.notes.length}`);
      view.progress(0);
      view.voice(null);
      playNote();
    }
    stage.append(button("Hear it again", playNote, "small"));
    listen(({ time, midi }) => {
      if (time < openAt) return;
      const step = last === null ? 0 : time - last;
      last = time;
      if (midi === null) {
        view.voice(null);
        return say("Your turn. Sing “ah” on that note.");
      }
      const diff = foldTo(midi, target) - target;
      const ok = Math.abs(diff) <= TOLERANCE[state.settings.difficulty] * 0.8;
      view.voice(diff, ok);
      if (ok) held += step;
      say(ok ? "That's it, hold it…" : diff < 0 ? "A little higher ↑" : "A little lower ↓");
      view.progress(held / seconds);
      if (held >= seconds) next();
    });
    next();
  },

  /** Hold any note as steadily as possible. */
  steady(spec, { stage, finish, say, listen }) {
    const view = meter(stage);
    let samples = [];
    let gapSince = null;
    say("Pick any comfortable note and hold it on “ah”.");
    listen(({ time, midi }) => {
      if (midi === null) {
        gapSince ??= time;
        if (samples.length && time - gapSince > 0.3) {
          samples = [];
          view.progress(0);
          view.voice(null);
          say("Take a breath and start again whenever you're ready.");
        }
        return;
      }
      gapSince = null;
      const recent = median(samples.slice(-60).map((s) => s.midi));
      if (samples.length > 30 && Math.abs(midi - recent) > 2.5) samples = [];
      samples.push({ time, midi });
      const centre = median(samples.map((s) => s.midi));
      const lasted = time - samples[0].time;
      view.name(noteName(centre));
      view.voice(midi - centre, Math.abs(midi - centre) < 0.4);
      view.progress(lasted / spec.seconds);
      say("Keep it going…");
      if (lasted < spec.seconds) return;
      const body = samples.filter((s) => s.time - samples[0].time > 0.4);
      const steady = body.filter((s) => Math.abs(s.midi - centre) < 0.4).length / body.length;
      const share = Math.round(steady * 100);
      finish(
        steady >= 0.6,
        steady >= 0.85
          ? `Very steady: you stayed on the note ${share}% of the time.`
          : steady >= 0.6
            ? `Good: you stayed on the note ${share}% of the time. A gentler, more even breath will smooth it out.`
            : `Your voice wandered (${share}% on the note). Try a little quieter, with slower air.`,
      );
    });
  },

  /** Breathe in to a count, then let the air out on a long, even "sss". */
  breath(spec, { stage, finish, say, listen, cleanup }) {
    const ctx = audioContext();
    const circle = h(".breath");
    const count = h(".breath-count");
    stage.append(h(".breath-wrap", circle, count));
    const begin = ctx.currentTime + 1;
    let noise = 0.003;
    let started = null;
    let quietSince = null;
    let levels = [];
    listen(({ time, level }) => {
      const at = time - begin;
      if (at < 0) noise = Math.max(noise, level * 1.8);
      if (at < spec.inhale) return;
      const on = level > noise;
      if (on) {
        started ??= time;
        quietSince = null;
        levels.push(level);
      } else if (started !== null) {
        quietSince ??= time;
        if (quietSince - started < 0.4) {
          started = quietSince = null; // just a click or a bump
          levels = [];
        } else if (time - quietSince > 0.35) return end(quietSince - started);
      }
      if (started !== null && time - started >= spec.out) return end(spec.out);
      if (started === null && at > spec.inhale + 8)
        finish(false, "I couldn't hear your “sss”. Move closer to the microphone and try again.");
    });
    function end(seconds) {
      const middle = median(levels);
      const even = levels.filter((v) => v > middle / 2 && v < middle * 2).length / levels.length;
      const long = seconds >= spec.out;
      finish(
        long,
        `You kept the air going for ${seconds.toFixed(1)} seconds` +
          (long ? ". " : ` (the goal is ${spec.out}). `) +
          (even > 0.8 ? "It was nicely even." : "Next time, try to keep it at one volume from start to end."),
      );
    }
    cleanup(
      everyFrame(() => {
        const at = ctx.currentTime - begin;
        const out = started === null ? 0 : ctx.currentTime - started;
        const size = at < 0 ? 0 : at < spec.inhale ? at / spec.inhale : 1 - out / spec.out;
        circle.style.transform = `scale(${0.35 + 0.65 * Math.max(0, size)})`;
        count.textContent =
          at < 0 ? "" : at < spec.inhale ? Math.ceil(spec.inhale - at) : Math.ceil(spec.out - out);
        say(
          at < 0
            ? "Get ready, and stay quiet for a moment…"
            : at < spec.inhale
              ? "Breathe in, low and slow"
              : "Now let it out on a long “sss”",
        );
      }),
    );
  },

  /** Slide through a stretch of pitch without breaking off. */
  glide(spec, { stage, finish, say, listen }) {
    const view = meter(stage);
    const up = spec.direction === "up";
    let from = null;
    let far;
    let previous;
    let gapSince = null;
    say(up ? "Start low on “woo” and slide up." : "Start high on “woo” and slide down.");
    listen(({ time, midi }) => {
      if (midi === null) {
        gapSince ??= time;
        if (from !== null && time - gapSince > 0.3) {
          say(`You covered ${Math.round(Math.abs(far - from))} semitones. Try again, a bit further.`);
          from = null;
          view.voice(null);
        }
        return;
      }
      gapSince = null;
      // A sudden leap is a break, not a slide, so measure from there.
      if (from === null || Math.abs(midi - previous) > 5) from = far = midi;
      previous = midi;
      if (up) {
        from = Math.min(from, midi);
        if (from === midi) far = midi;
        far = Math.max(far, midi);
      } else {
        from = Math.max(from, midi);
        if (from === midi) far = midi;
        far = Math.min(far, midi);
      }
      const covered = Math.abs(far - from);
      view.name(noteName(midi));
      view.voice(((covered / spec.span) * 8 - 4) * (up ? 1 : -1), true);
      view.progress(covered / spec.span);
      if (covered >= spec.span)
        finish(true, "Smooth slide. That's how your voice moves between low and high notes.");
    });
  },

  /** Hear a short tune, then sing it back, climbing a little each round. */
  pattern(spec, { stage, finish, say, listen, cleanup }) {
    const ctx = audioContext();
    const reach = Math.max(...spec.steps);
    const beat = spec.beat ?? 0.6;
    const root = rootFor(reach + spec.rounds - 1);
    const listenPart = [];
    const singPart = [];
    let clock = 1;
    for (let round = 0; round < spec.rounds; round++) {
      const lift = Math.min(round, Math.max(0, range().high - root - reach));
      for (const part of [listenPart, singPart]) {
        spec.steps.forEach((step, i) => {
          const length = beat * (i === spec.steps.length - 1 ? 2 : 1);
          part.push({
            start: clock,
            end: clock + length - 0.05,
            midi: root + lift + step,
            listen: part === listenPart,
          });
          clock += length;
        });
        clock += beat;
      }
    }
    const canvas = h("canvas.highway.small");
    stage.append(canvas);
    const highway = new Highway(canvas);
    highway.setNotes([...listenPart, ...singPart]);
    const scorer = new Scorer(singPart, null, state.settings.difficulty);
    const begin = ctx.currentTime + 0.2;
    const tones = [
      ...listenPart.map((n) => tone(n.midi, begin + n.start, n.end - n.start)),
      ...singPart.map((n) => tone(n.midi, begin + n.start, n.end - n.start, 0.05)),
    ];
    cleanup(() => tones.forEach((quiet) => quiet()));
    cleanup(() => highway.close());

    const trace = [];
    const singing = (at) => singPart.some((n) => at > n.start - 0.3 && at < n.end + 0.3);
    let live = null;
    listen(({ time, midi }) => {
      const at = time - begin - delays().total / 1000;
      const result = scorer.add(at, midi);
      live = result && singing(at) ? { ...result, label: noteName(midi) } : null;
      if (live) trace.push({ at, shown: result.shown, ok: result.ok });
    });
    cleanup(
      everyFrame(() => {
        const at = ctx.currentTime - begin - (ctx.outputLatency || 0);
        highway.draw(at, trace, live);
        say(singing(at) ? "Your turn, sing “la”" : "Listen…");
        if (at < clock) return;
        const { score, drift, sung } = scorer.summary();
        if (sung < 1) return finish(false, "I couldn't hear you singing. Check your microphone in Settings.");
        const lean =
          Math.abs(drift) < 0.2
            ? ""
            : drift > 0
              ? " You tend to land a little high."
              : " You tend to land a little low; imagine each note slightly higher.";
        finish(
          score >= 55,
          (score >= 80 ? `Excellent, ${score}%.` : score >= 55 ? `Good, ${score}%.` : `${score}%. Listen closely to each round and try again.`) + lean,
        );
      }),
    );
  },
};
