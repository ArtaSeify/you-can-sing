// Playing through more than one output at once, such as headphones and speakers.
//
// Everything audible goes into one node. It leads to the main output (the one
// picked in Settings, or whatever Windows uses) and to one audio element per extra output. Outputs differ in how
// late they play, so each path has a delay that lines it up with the slowest.

import { state } from "./ui.js";

let bus; // {ctx, input, main: DelayNode, stream}
let main = ""; // name of the main output
let mainId = ""; // its id, or empty for whatever Windows uses
let sentTo = ""; // where the main output was last pointed
let moving = Promise.resolve();
let found = []; // every output: [{id, name}]
let available = []; // extra outputs that could be used: [{id, name}]
const playing = new Map(); // id -> {element, delay: DelayNode}

const wanted = () => {
  const ids = state.settings?.extra_outputs ?? [];
  return available.filter((o) => ids.includes(o.id));
};
const pair = (name) => `${main} + ${name}`;

/** How much earlier an extra output plays than the main one, in ms. Negative means later. */
export const offsetOf = (name) => state.settings.output_offsets?.[pair(name)] ?? 0;
export const offsetsWith = (name, ms) => ({ ...state.settings.output_offsets, [pair(name)]: ms });
export const extraOutputs = () => available;
export const allOutputs = () => found;

/** How long the main output waits for the slowest extra one, in ms. */
export const extraDelay = () => Math.max(0, ...wanted().map((o) => -offsetOf(o.name)));

/** The node everything audible connects to. */
export function speakers(ctx) {
  if (!bus) {
    const input = new GainNode(ctx);
    const wait = new DelayNode(ctx, { maxDelayTime: 1 });
    input.connect(wait).connect(ctx.destination);
    bus = { ctx, input, main: wait };
  }
  arrange();
  return bus.input;
}

/** Start and stop extra outputs, and line them all up, to match the settings. */
export function arrange() {
  if (!bus) return;
  const { ctx } = bus;
  const outputs = wanted();
  if (sentTo !== mainId) {
    const id = (sentTo = mainId);
    moving = moving.then(() => ctx.setSinkId(id)).catch((error) => {
      console.warn(`Main output: ${error.message}`);
      if (sentTo === id) sentTo = null; // the next call tries again
    });
  }
  for (const [id, { element, delay }] of playing) {
    if (outputs.some((o) => o.id === id)) continue;
    bus.input.disconnect(delay);
    element.pause();
    element.srcObject = null;
    playing.delete(id);
  }
  const longest = extraDelay();
  const set = (node, ms) => {
    if (Math.abs(node.delayTime.value - ms / 1000) > 1e-4) node.delayTime.value = ms / 1000;
  };
  set(bus.main, longest);
  for (const { id, name } of outputs) {
    let path = playing.get(id);
    if (!path) {
      const delay = new DelayNode(ctx, { maxDelayTime: 2 });
      const end = new MediaStreamAudioDestinationNode(ctx);
      bus.input.connect(delay).connect(end);
      const element = new Audio();
      element.srcObject = end.stream;
      path = { element, delay };
      playing.set(id, path);
      path.ready = element.setSinkId(id);
    }
    set(path.delay, longest + offsetOf(name));
    if (path.element.paused)
      // Before the first click the browser refuses; the next call tries again.
      path.ready.then(() => path.element.play()).catch((error) => console.warn(`${name}: ${error.message}`));
  }
}

/** Called with the current devices whenever they may have changed. usual: the name of
 * the output Windows uses. Returns the name of the main output. */
export function updateOutputs(devices, usual) {
  found = devices
    .filter((d) => d.kind === "audiooutput" && d.label && !["default", "communications"].includes(d.deviceId))
    .map((d) => ({ id: d.deviceId, name: d.label }));
  // While the picked output is unplugged, sound goes where Windows sends it.
  const picked = found.find((o) => o.id === state.settings?.output_id);
  main = picked?.name ?? usual;
  mainId = picked?.id ?? "";
  available = found.filter((o) => o.name !== main);
  arrange();
  return main;
}

/** A steady click on every output, to line them up by ear. Returns a function that stops it. */
export function beat(ctx) {
  const input = speakers(ctx);
  let next = ctx.currentTime + 0.1;
  const sounds = new Set();
  const timer = setInterval(add, 200);
  add();
  function add() {
    for (; next < ctx.currentTime + 0.5; next += 0.75) {
      const gain = new GainNode(ctx, { gain: 0 });
      const osc = new OscillatorNode(ctx, { frequency: 1100 });
      osc.connect(gain).connect(input);
      gain.gain.setValueAtTime(0.5, next);
      gain.gain.exponentialRampToValueAtTime(0.001, next + 0.05);
      osc.start(next);
      osc.stop(next + 0.06);
      sounds.add(osc);
      osc.onended = () => sounds.delete(osc);
    }
  }
  return () => {
    clearInterval(timer);
    for (const osc of sounds) osc.stop();
  };
}
