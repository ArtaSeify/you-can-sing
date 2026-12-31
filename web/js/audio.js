// Microphone, song playback, and guide tones. All times are AudioContext times.

import { median, toHz, toMidi } from "./music.js";
import { extraDelay, speakers, updateOutputs } from "./outputs.js";
import { state, toast } from "./ui.js";

let context;
let workletReady;

export function audioContext() {
  if (!context) {
    context = new AudioContext({ latencyHint: "interactive" });
    nameDevices().catch(() => {}); // sends sound to the picked output, even if the microphone stays off
  }
  if (context.state === "suspended") context.resume();
  speakers(context); // so extra outputs start inside a click too
  return context;
}

// Each pair of headphones has its own delay, so measured delays are kept per device.
let devices = "";
const pairs = new Map(); // microphone id -> name of the output and that microphone
async function nameDevices() {
  const all = (await navigator.mediaDevices?.enumerateDevices()) ?? [];
  if (window.Phone) return (devices = window.Phone.output());
  const label = (kind, id) => all.find((d) => d.kind === kind && d.deviceId === id)?.label ?? "";
  const output = updateOutputs(all, label("audiooutput", "default").replace(/^Default - /, ""));
  const chosen = state.settings?.mic_id;
  const input = (chosen && label("audioinput", chosen)) || label("audioinput", "default").replace(/^Default - /, "");
  pairs.clear();
  for (const d of all) if (d.kind === "audioinput" && output && d.label) pairs.set(d.deviceId, `${output} + ${d.label.replace(/^Default - /, "")}`);
  devices = output && `${output} + ${input}`;
  return devices;
}
navigator.mediaDevices?.addEventListener("devicechange", nameDevices);
window.phoneDevices = nameDevices; // Android tells us about headphones itself
export const refreshDevices = nameDevices;
export const deviceName = () => devices;

/** The delays songs have to make up for, including any wait for a slower second output.
 * micId: a microphone other than the usual one. */
export function delays(micId) {
  const { total, output, measured } = ownDelays(micId);
  return { total: total + extraDelay(), output: output + extraDelay(), measured };
}

/**
 * Delays of the main output, in milliseconds. output: from playing a sound to hearing it.
 * total: from playing a sound to getting back what was sung along to it.
 */
export function ownDelays(micId) {
  const preset = soundProfile();
  if (preset) return { total: preset.total, output: preset.output, measured: true };
  const known = state.settings.delays?.[pairs.get(micId) ?? devices];
  if (known) return { ...known, measured: true };
  const output = Math.round((context?.outputLatency || 0) * 1000);
  return { total: Math.max(state.settings.latency_ms, output), output, measured: false };
}

/** The sound profile everyone is using, if one is picked. Without one, delays follow the headphones. */
export const soundProfile = () => state.settings.sound_profiles?.find((p) => p.id === state.settings.sound_profile);

/** The settings to save for new delays: in the picked profile, or else for these headphones. */
export function delayChanges(total, output) {
  const preset = soundProfile();
  if (preset)
    return { sound_profiles: state.settings.sound_profiles.map((p) => (p === preset ? { ...p, total, output } : p)) };
  return {
    latency_ms: Math.min(600, total),
    ...(devices ? { delays: { ...state.settings.delays, [devices]: { total, output } } } : {}),
  };
}

export function micProblem(error) {
  if (error.name === "NotAllowedError" && window.Phone)
    return "The app isn't allowed to use your microphone. Open your phone's Settings › Apps › You Can Sing! › Permissions, and allow the microphone.";
  if (error.name === "NotAllowedError")
    return "The app isn't allowed to use your microphone. In Windows, open Settings › Privacy & security › Microphone and turn on access for desktop apps.";
  if (error.name === "NotFoundError") return "No microphone was found. Plug one in and try again.";
  if (error.name === "NotReadableError")
    return "Your microphone is busy. Close other apps that might be using it and try again.";
  return `The microphone didn't start: ${error.message}`;
}

/**
 * Listens to the singer. Calls onPitch({time, midi or null, level}) about 90 times a second.
 * With samples, it calls onPitch({time, block}) with that many samples instead.
 */
export class Mic {
  static async open(deviceId, onPitch, { samples = 0, name = "" } = {}) {
    const ctx = audioContext();
    const options = { echoCancellation: false, noiseSuppression: false, autoGainControl: false };
    const ask = (extra) => navigator.mediaDevices.getUserMedia({ audio: { ...options, ...extra } });
    let stream;
    try {
      stream = await ask(deviceId ? { deviceId: { exact: deviceId } } : {});
    } catch (error) {
      // The chosen microphone may be unplugged; fall back to the default.
      if (!deviceId || error.name === "NotAllowedError") throw error;
      stream = await ask({});
    }
    try {
      workletReady ??= ctx.audioWorklet.addModule("js/pitch-worklet.js");
      await workletReady;
    } catch (error) {
      workletReady = undefined;
      stream.getTracks().forEach((track) => track.stop());
      throw error;
    }
    await nameDevices().catch(() => {}); // names are only visible once the microphone is allowed
    return new Mic(ctx, stream, onPitch, samples, name);
  }

  constructor(ctx, stream, onPitch, samples, name) {
    this.stream = stream;
    this.source = ctx.createMediaStreamSource(stream);
    this.node = new AudioWorkletNode(ctx, "pitch", { channelCount: 1, channelCountMode: "explicit", processorOptions: { samples } });
    // Browsers only run audio nodes that lead to the output, so connect it silently.
    this.silent = new GainNode(ctx, { gain: 0 });
    this.source.connect(this.node).connect(this.silent).connect(ctx.destination);
    const recent = [];
    let silentSince = null;
    this.node.port.onmessage = ({ data }) => {
      // Even a quiet room makes some noise. Exact zeros mean the microphone is muted.
      if (data.peak > 0) silentSince = Infinity;
      silentSince ??= data.time;
      if (data.time - silentSince > 2) {
        silentSince = Infinity;
        toast(`${name ? `${name}'s` : "Your"} microphone is sending no sound at all. Check whether it's muted, or pick another one${name ? "" : " in Settings"}.`);
      }
      if (data.block) return onPitch(data);
      const midi = data.hz ? toMidi(data.hz) : null;
      if (midi === null) recent.length = 0;
      else recent.push(midi);
      if (recent.length > 5) recent.shift();
      // The median hides single-frame octave slips.
      onPitch({ time: data.time, end: data.end, peak: data.peak, level: data.level, midi: midi === null ? null : median(recent) });
    };
  }

  close() {
    this.node.port.onmessage = null;
    this.source.disconnect();
    this.node.disconnect();
    this.silent.disconnect();
    this.stream.getTracks().forEach((track) => track.stop());
  }
}

/** A soft guide tone. Returns a function that silences it early. */
export function tone(midi, when, length, volume = 0.25) {
  const ctx = audioContext();
  const start = Math.max(when, ctx.currentTime);
  const out = new GainNode(ctx, { gain: 0 });
  out.connect(speakers(ctx));
  out.gain.setValueAtTime(0, start);
  out.gain.linearRampToValueAtTime(volume, start + 0.03);
  out.gain.setValueAtTime(volume, Math.max(start + 0.03, start + length - 0.06));
  out.gain.linearRampToValueAtTime(0, start + length);
  const parts = [1, 0.4, 0.2, 0.08].map((size, i) => {
    const osc = new OscillatorNode(ctx, { frequency: toHz(midi) * (i + 1) });
    osc.connect(new GainNode(ctx, { gain: size * 0.6 })).connect(out);
    osc.start(start);
    osc.stop(start + length + 0.05);
    return osc;
  });
  return () => {
    out.gain.cancelScheduledValues(0);
    out.gain.setTargetAtTime(0, ctx.currentTime, 0.02);
    parts.forEach((osc) => osc.stop(ctx.currentTime + 0.1));
  };
}

/** Plays the vocal and backing tracks in sync. Positions are seconds in the original song. */
export class Player {
  constructor(songId) {
    this.ctx = audioContext();
    this.songId = songId;
    this.gains = {};
    for (const stem of ["vocals", "backing"]) {
      this.gains[stem] = new GainNode(this.ctx);
      this.gains[stem].connect(speakers(this.ctx));
    }
    this.sources = [];
    this.playing = false;
    this.position = 0;
    this.speed = 1;
  }

  /** Switch key and speed. Returns false if stillWanted() says a newer change replaced this one. */
  async load(shift, speed, stillWanted) {
    const buffers = await Promise.all(
      ["vocals", "backing"].map(async (stem) => {
        const url = `api/songs/${this.songId}/audio/${stem}?shift=${shift}&speed=${speed}`;
        const response = await fetch(url);
        if (response.status === 503)
          throw new Error("This key or speed isn't on your phone yet. Get on the same Wi-Fi as your PC, with You Can Sing! open on it, to add it.");
        if (!response.ok) throw new Error("The song's audio couldn't be loaded.");
        return this.ctx.decodeAudioData(await response.arrayBuffer());
      }),
    );
    if (!stillWanted()) return false;
    const resume = this.playing;
    this.pause();
    this.buffers = { vocals: buffers[0], backing: buffers[1] };
    this.speed = speed;
    if (resume) this.play();
    return true;
  }

  volume(stem, value) {
    this.gains[stem].gain.setTargetAtTime(value, this.ctx.currentTime, 0.02);
  }

  /** Song position at a given audio time. */
  at(time) {
    return this.playing ? this.position + (time - this.startedAt) * this.speed : this.position;
  }

  /** What is coming out of the speakers right now, for drawing. */
  heard() {
    return this.at(this.ctx.currentTime - delays().output / 1000);
  }

  /** hold: seconds to wait first. The position counts up to the start meanwhile. */
  play(hold = 0) {
    if (this.playing || !this.buffers) return;
    this.startedAt = this.ctx.currentTime + 0.06 + hold;
    // A negative position is a silent run-up before the song starts.
    const wait = Math.max(0, -this.position) / this.speed;
    const offset = Math.max(0, this.position) / this.speed;
    this.sources = Object.entries(this.buffers).map(([stem, buffer]) => {
      const source = new AudioBufferSourceNode(this.ctx, { buffer });
      source.connect(this.gains[stem]);
      source.start(this.startedAt + wait, offset);
      return source;
    });
    this.playing = true;
  }

  pause() {
    if (!this.playing) return;
    this.position = this.at(this.ctx.currentTime);
    this.playing = false;
    this.sources.forEach((source) => source.stop());
    this.sources = [];
  }

  seek(position) {
    const resume = this.playing;
    this.pause();
    this.position = position;
    if (resume) this.play();
  }

  close() {
    this.pause();
    Object.values(this.gains).forEach((gain) => gain.disconnect());
    this.buffers = null;
  }
}
