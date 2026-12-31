// Measures how late sound arrives, which matters most with Bluetooth headphones.
//
// First you tap along with a beat: that shows when you hear it. Then you clap
// along: that shows when the app gets back what you do. No need to hold a
// headphone against the microphone.

import { Mic, audioContext, delayChanges, deviceName, micProblem, soundProfile } from "./audio.js";
import { median } from "./music.js";
import { button, dialog, h, saveSettings, state } from "./ui.js";

const GAP = 0.75; // seconds between beats
const COUNT = 12;
const SKIP = 3; // beats to find the rhythm, not counted
const EARLY = 0.2;

/** Times of sudden sounds, from [{end, peak}] about every 12 ms. */
export function claps(frames) {
  const loud = [...frames].sort((a, b) => b.peak - a.peak);
  const strong = [];
  for (const f of loud) {
    if (strong.every((s) => Math.abs(s.end - f.end) > 0.3)) strong.push(f);
    if (strong.length === COUNT) break;
  }
  const typical = median(strong.map((f) => f.peak));
  if (!(typical > 0.01)) return [];
  const found = [];
  for (const f of frames)
    if (f.peak > typical * 0.3 && !(f.end - found.at(-1) < 0.3)) found.push(f.end - 0.006);
  return found;
}

/** The typical delay in ms between beats and the taps or claps, or null if they're too uneven. */
export function lateness(beats, hits) {
  const offsets = beats
    .slice(SKIP)
    .map((beat) => hits.map((t) => t - beat).filter((d) => d >= -EARLY && d < GAP - EARLY)[0])
    .filter((d) => d !== undefined);
  if (offsets.length < 6) return null;
  const middle = median(offsets);
  const steady = offsets.filter((d) => Math.abs(d - middle) < 0.07);
  if (steady.length < 6 || steady.length < offsets.length * 0.6) return null;
  return Math.max(0, Math.round((1000 * steady.reduce((a, b) => a + b, 0)) / steady.length));
}

function click(at) {
  const ctx = audioContext();
  const gain = new GainNode(ctx, { gain: 0 });
  const osc = new OscillatorNode(ctx, { frequency: 1100 });
  osc.connect(gain).connect(ctx.destination); // the main output only, without any wait for others
  gain.gain.setValueAtTime(0.5, at);
  gain.gain.exponentialRampToValueAtTime(0.001, at + 0.07);
  osc.start(at);
  osc.stop(at + 0.08);
}

/** Runs the test in a dialog. Resolves to true once a delay is saved. */
export function delayTest() {
  return dialog((close) => {
    let mic;
    let frames = null;
    let taps = null;
    let gone = false;
    const title = h("h2", "Match the delay of your headphones");
    const text = h("p", "Sound reaches you a little late, especially over Bluetooth. This takes about 20 seconds. Put your headphones on, with the volume at a normal level.");
    const pad = h("button.tap", { type: "button", hidden: true }, "Tap here, or press Space");
    const note = h("p.status", { ariaLive: "polite" });
    const go = button("Start", start, "primary");
    const cancel = button("Cancel", () => close(false));

    const tap = (event) => {
      if (event.type === "keydown" && (event.code !== "Space" || event.repeat)) return;
      event.preventDefault();
      if (!taps) return;
      taps.push(audioContext().currentTime);
      pad.classList.add("hit");
      setTimeout(() => pad.classList.remove("hit"), 90);
    };
    pad.addEventListener("pointerdown", tap);
    document.addEventListener("keydown", tap);

    async function beat() {
      const first = audioContext().currentTime + 0.8;
      const beats = Array.from({ length: COUNT }, (_, i) => first + i * GAP);
      beats.forEach(click);
      await new Promise((done) => setTimeout(done, (0.8 + COUNT * GAP + 0.4) * 1000));
      return beats;
    }

    async function start() {
      go.hidden = true;
      note.textContent = "";
      try {
        // Some headphones change their delay while their microphone is on, so open it first.
        mic ??= await Mic.open(state.settings.mic_id, (frame) => frames?.push(frame));
        if (gone) return mic.close();
        title.textContent = "1 of 2: tap with the beat";
        text.textContent = "Tap exactly when you hear each click. Go by your ears, not the screen.";
        pad.hidden = false;
        taps = [];
        let beats = await beat();
        const output = lateness(beats, taps);
        taps = null;
        pad.hidden = true;
        if (gone) return;
        if (output === null) return again("Those taps were too uneven to measure. Listen to a few clicks first, then tap along.");
        title.textContent = "2 of 2: clap with the beat";
        text.textContent = "Now clap, or say “ta”, exactly when you hear each click.";
        await new Promise((done) => setTimeout(done, 1800));
        if (gone) return;
        frames = [];
        beats = await beat();
        const heard = frames;
        frames = null;
        if (gone) return;
        const total = lateness(beats, claps(heard));
        if (total === null) return again("The microphone couldn't pick out steady claps. Clap closer to it, or say “ta” loudly.");
        await save(Math.max(total, output), output);
      } catch (error) {
        if (!gone) again(error.name === "Error" ? error.message : micProblem(error));
      }
    }

    function again(message) {
      title.textContent = "Let's try that again";
      text.textContent = message;
      pad.hidden = true;
      go.textContent = "Try again";
      go.hidden = false;
    }

    async function save(total, output) {
      const preset = soundProfile();
      const name = preset ? `the sound profile “${preset.name}”` : deviceName();
      await saveSettings(delayChanges(total, output));
      title.textContent = "Delay matched";
      text.textContent = `You hear sound ${output} ms late, and your singing arrives ${total} ms late. Songs now make up for both.`;
      note.textContent = name ? `Saved for ${name}.${preset ? "" : " If you switch headphones, run this again for the new ones."}` : "";
      cancel.textContent = "Done";
      cancel.onclick = () => close(true);
    }

    // However the dialog closes, stop listening.
    queueMicrotask(() =>
      title.closest("dialog").addEventListener("close", () => {
        gone = true;
        taps = null;
        document.removeEventListener("keydown", tap);
        mic?.close();
      }),
    );
    return [title, text, pad, note, h(".row.end", cancel, go)];
  });
}
