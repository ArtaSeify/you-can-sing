// Several people singing the same tune at once, each in their own octave.

import { Mic, audioContext, delays, refreshDevices } from "./audio.js";
import { place } from "./fit.js";
import { toHz, toMidi, voiceLabel } from "./music.js";
import { Scorer } from "./score.js";
import { api, button, dialog, h, local, saveSettings, state, toast } from "./ui.js";
import { VoiceTracker, voicesBlock } from "./voices.js";

export const MOST = 4;
const COLORS = ["#7FE3B0", "#76B5FF", "#FF86C3", "#FF9E5E"];
const MOVE_AFTER = { own: 1.2, shared: 2 }; // seconds in another octave before the notes follow
const FREE = 1.5; // semitones around the tune where a faint second voice is believed
const LOUD = 0.75; // how strong it must be, next to the first, to be believed anywhere else
const BLEED = 3; // times louder another microphone must be to call this one an echo of it

// --- Who is singing
const picked = () => (state.settings.group ?? []).filter(({ id }) => state.people.some((p) => p.id === id));

/** The people singing together, or none when singing alone. */
export function together() {
  if (!state.together || picked().length < 2) return [];
  return picked().map(({ id, mic }) => ({ ...state.people.find((p) => p.id === id), mic }));
}

/** The microphone chosen in Settings, or else the computer's own choice. */
function usualOf(found) {
  const named = found.filter((d) => d.deviceId !== "default" && d.deviceId !== "communications");
  const system = found.find((d) => d.deviceId === "default");
  return named.find((d) => d.deviceId === state.settings.mic_id) ?? named.find((d) => system && d.label === plain(system.label)) ?? system;
}
const plain = (label) => label.replace(/^Default - /, "");
async function microphones() {
  if (local) return [];
  const list = async () => (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput");
  let found = await list();
  if (found.length && !found.some((d) => d.label)) {
    // Names only appear once the microphone is allowed.
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true }).catch(() => null);
    stream?.getTracks().forEach((track) => track.stop());
    if (stream) found = await list();
  }
  return found.filter((d) => d.label);
}

/** Ask who is singing, and into what. Gives true if singing together was turned on or off, or changed. */
export async function chooseSingers() {
  if (state.people.length < 2) {
    const add = await dialog((close) => [
      h("h2", "Sing together"),
      h("p", "Each person needs their own profile, so the app knows their range. Add another singer first."),
      h(".row.end", button("Cancel", () => close()), button("Add a singer", () => close(true), "primary")),
    ]);
    if (add) location.hash = "people";
    return false;
  }
  const { hash } = location;
  const found = await microphones();
  if (location.hash !== hash) return false; // they left while Windows was asking about the microphone
  const usual = usualOf(found);
  const mics = found.filter((d) => !["default", "communications"].includes(d.deviceId));
  const before = new Map(picked().map(({ id, mic }) => [id, mic]));
  if (!before.size) before.set(state.current, "");

  const rows = state.people.map((person) => {
    const check = h("input", { type: "checkbox", checked: before.has(person.id), onchange: () => update() });
    const mic = h(
      "select",
      { ariaLabel: `${person.name}'s microphone`, onchange: () => update() },
      h("option", { value: "" }, usual ? `Usual (${plain(usual.label)})` : "Usual microphone"),
      mics.map((d) => h("option", { value: d.deviceId }, d.label)),
    );
    mic.value = before.get(person.id) ?? "";
    if (mic.selectedIndex < 0) mic.value = ""; // it was unplugged
    return { person, check, mic };
  });
  const note = h("p.quiet", { ariaLive: "polite" });
  const start = h("button.button.primary", { type: "button" }, "Sing together");
  const same = (value) => mics.find((d) => d.deviceId === value)?.label ?? (usual ? plain(usual.label) : "");
  function update() {
    const on = rows.filter((r) => r.check.checked);
    for (const { check, mic } of rows) {
      mic.disabled = !check.checked;
      check.disabled = !check.checked && on.length >= MOST;
    }
    start.disabled = on.length < 2;
    const shared = new Set(on.map((r) => same(r.mic.value))).size < on.length;
    note.textContent =
      on.length < 2
        ? "Pick at least two people."
        : shared
          ? "On a shared microphone, the app guesses who is who from each person's range. It can mix people up, and it can't tell people apart on exactly the same note, so those scores are estimates and aren't saved. Telling two people apart works best; more is harder."
          : "Everyone has their own microphone. Keep each one close to its singer, so it doesn't pick up the others.";
  }
  update();

  const answer = await dialog((close) => {
    start.onclick = () => close(rows.filter((r) => r.check.checked).map((r) => ({ id: r.person.id, mic: r.mic.value })));
    return [
      h("h2", "Who's singing?"),
      h("p", "Everyone sings the same tune. Each person's notes are shown in the octave that suits their voice, and move if they sing in another one."),
      h("ul.together", rows.map(({ person, check, mic }) =>
        h("li", h("label.check", check, person.name, h("span.quiet", voiceLabel(person))), local ? null : mic))),
      note,
      h(
        ".row.end",
        button("Cancel", () => close()),
        state.together ? button("Sing alone", () => close("alone")) : null,
        start,
      ),
    ];
  });
  if (!answer) return false;
  if (answer === "alone") {
    state.together = false;
    return true;
  }
  await saveSettings({ group: answer });
  state.together = true;
  return true;
}

// --- Listening to everyone
const octaveText = (n) =>
  n === 0 ? "As written" : `${Math.abs(n) === 1 ? "An octave" : `${Math.abs(n)} octaves`} ${n < 0 ? "lower" : "higher"}`;

/** Every way to give `voices` to `people`, as lists of a voice number or -1 for each person. */
function* deals(people, voices, used = []) {
  if (used.length === people) return yield used;
  for (let v = -1; v < voices; v++) if (v < 0 || !used.includes(v)) yield* deals(people, voices, [...used, v]);
}

/**
 * The singers of one song. It also answers like a Scorer, for the group as a whole.
 */
export class Choir {
  constructor(people) {
    this.singers = people.map((person, i) => ({
      ...person, color: COLORS[i], octave: 0, moved: false, scorer: null, trace: [], live: null, votes: new Map(), off: 0, shares: false,
    }));
    this.mics = [];
    this.notes = [];
  }

  /** notes and contour in the key being sung, in the octave they were written in. */
  setSong(notes, contour, shift, original, difficulty) {
    Object.assign(this, { notes, contour });
    for (const singer of this.singers) {
      if (!singer.moved) singer.octave = place(original, shift, singer.low, singer.high)?.octave ?? 0;
      singer.scorer = new Scorer(...this.inOctave(singer.octave), difficulty);
      this.clear(singer);
    }
  }

  inOctave(octave) {
    const { notes, contour } = this;
    return [
      notes.map((n) => ({ ...n, midi: n.midi + 12 * octave })),
      { hop: contour.hop, midi: contour.midi.map((m) => (m === null ? null : m + 12 * octave)) },
    ];
  }

  clear(singer) {
    Object.assign(singer, { trace: [], live: null, off: 0 });
    singer.votes.clear();
  }

  reset() {
    for (const singer of this.singers) {
      singer.scorer?.reset();
      this.clear(singer);
    }
    for (const mic of this.mics) mic.tracker?.reset();
  }

  /** Open each microphone once. hear(mic, frame) gets its sound; frame.time is when it was sung. */
  async open(hear) {
    const found = await microphones();
    const usualId = usualOf(found)?.deviceId;
    const groups = new Map();
    for (const singer of this.singers) {
      const known = found.some((d) => d.deviceId === singer.mic);
      const id = (known && singer.mic) || usualId || "";
      groups.set(id, [...(groups.get(id) ?? []), singer]);
    }
    const mics = [...groups].map(([id, singers]) => ({ id, singers, level: 0, midi: null, time: -Infinity }));
    const { sampleRate } = audioContext();
    const opened = await Promise.allSettled(
      mics.map(async (mic) => {
        const shared = mic.singers.length > 1;
        if (shared) mic.tracker = new VoiceTracker(sampleRate, mic.singers.length);
        for (const singer of mic.singers) singer.shares = shared;
        mic.source = await Mic.open(mic.id, (frame) => hear(mic, frame), {
          samples: shared ? voicesBlock : 0,
          name: mic.singers.map((s) => s.name).join(" and "),
        });
      }),
    );
    this.mics = mics.filter((mic) => mic.source);
    const failed = opened.find((o) => o.status === "rejected");
    if (failed) {
      this.close();
      throw failed.reason;
    }
    await refreshDevices().catch(() => {});
  }

  close() {
    for (const mic of this.mics) mic.source.close();
    this.mics = [];
  }

  /** One moment from a microphone. position: where in the song it was sung. Gives true if somebody's octave moved. */
  hear(mic, frame, position) {
    if (!this.notes.length || position < 0) return false;
    const { singers } = mic;
    const tune = this.notes[singers[0].scorer.nearest(position)].midi;
    let voices;
    if (mic.tracker) {
      const lowest = tune + 12 * Math.min(...singers.map((s) => s.octave));
      const { voices: found } = mic.tracker.next(frame.block, frame.time, toHz(lowest));
      voices = found.map((v) => ({ midi: toMidi(v.hz), strength: v.strength })).filter(({ midi, strength }, i) => {
        const away = midi - tune - 12 * Math.round((midi - tune) / 12);
        return i === 0 || Math.abs(away) < FREE || strength > LOUD * found[0].strength;
      });
    } else {
      Object.assign(mic, { level: frame.level, midi: frame.midi, time: frame.time });
      voices = frame.midi === null || this.echo(mic) ? [] : [{ midi: frame.midi }];
    }
    const dealt = this.deal(singers, voices, tune);
    let moved = false;
    singers.forEach((singer, i) => {
      const midi = dealt[i];
      const result = singer.scorer.add(position, midi);
      singer.live = result;
      if (result) singer.trace.push({ at: position, shown: result.shown, ok: result.ok });
      moved = this.follow(singer, midi, tune, position) || moved;
    });
    return moved;
  }

  /** Is this just somebody else's voice, reaching this microphone from across the room? */
  echo(mic) {
    return this.mics.some((other) => {
      if (other === mic || other.midi === null || Math.abs(other.time - mic.time) > 0.1) return false;
      const apart = (mic.midi - other.midi) / 12;
      return other.level > BLEED * mic.level && Math.abs(apart - Math.round(apart)) * 12 < 0.7;
    });
  }

  /** Which pitch belongs to whom: one for each singer, or null. */
  deal(singers, voices, tune) {
    if (singers.length === 1) return [voices[0]?.midi ?? null];
    if (!voices.length) return singers.map(() => null);
    const cost = ({ octave, off, low, high }, { midi }) => {
      const outside = low === null ? 0 : Math.max(0, low - midi, midi - high);
      return Math.min(14, Math.abs(midi - tune - 12 * octave - off)) + 0.3 * outside;
    };
    let best = null;
    for (const deal of deals(singers.length, voices.length)) {
      let total = 0;
      deal.forEach((v, i) => (total += v < 0 ? 30 : cost(singers[i], voices[v])));
      if (!best || total < best.total) best = { total, deal };
    }
    return best.deal.map((v, i) => {
      if (v >= 0) return voices[v].midi;
      // Two people on the same note sound like one, so both are taken to be singing it.
      const twin = best.deal.findIndex((w, j) => w >= 0 && singers[j].octave === singers[i].octave);
      return twin < 0 ? null : voices[best.deal[twin]].midi;
    });
  }

  /** Move a singer's notes once they've clearly been singing in another octave. */
  follow(singer, midi, tune, position) {
    const step = Math.max(0, Math.min(0.1, position - (singer.at ?? position)));
    singer.at = position;
    const { votes } = singer;
    if (midi === null) return false;
    const octave = Math.max(-3, Math.min(3, Math.round((midi - tune) / 12)));
    const away = midi - tune - 12 * octave;
    if (Math.abs(away) > 2) return false; // off the tune, so it says nothing about the octave
    if (octave === singer.octave) singer.off += (away - singer.off) * Math.min(1, step);
    for (const [other, time] of votes) votes.set(other, Math.max(0, time - (other === octave ? 0 : step)));
    if (octave === singer.octave) return false;
    votes.set(octave, (votes.get(octave) ?? 0) + step);
    if (votes.get(octave) < (singer.shares ? MOVE_AFTER.shared : MOVE_AFTER.own)) return false;
    const by = 12 * (octave - singer.octave);
    Object.assign(singer, { octave, moved: true, off: 0 });
    votes.clear();
    [singer.scorer.notes, singer.scorer.contour] = this.inOctave(octave);
    for (const point of singer.trace) point.shown += by;
    if (singer.live) singer.live = null;
    return true;
  }

  /** The notes to draw: once for each octave somebody sings in, lowest first. */
  lanes() {
    const octaves = [...new Set(this.singers.map((s) => s.octave))].sort((a, b) => a - b);
    return octaves.map((octave) => {
      const singers = this.singers.filter((s) => s.octave === octave);
      const { notes, contour } = singers[0].scorer;
      return { notes, contour, fills: singers.map((s) => ({ color: s.color, share: (i) => s.scorer.noteScore(i) })) };
    });
  }

  voices(playing) {
    return this.singers.map((s) => ({ trace: s.trace, live: playing ? s.live : null, color: s.color, label: s.name }));
  }

  // --- The group as a whole
  nearest(position) {
    return this.singers[0].scorer.nearest(position);
  }

  noteScore(i) {
    return this.singers.reduce((sum, s) => sum + s.scorer.noteScore(i), 0) / this.singers.length;
  }

  summary(from, to) {
    const all = this.singers.map((s) => s.scorer.summary(from, to));
    const mean = (name) => all.reduce((sum, s) => sum + s[name], 0) / all.length;
    return { ...all[0], score: Math.round(mean("score")), hit: Math.round(mean("hit")), sung: Math.max(...all.map((s) => s.sung)) };
  }
}

/** Name, octave, and live score of everyone. Returns {box, update(from, to)}. */
export function scoreboard(choir) {
  const rows = choir.singers.map((singer) => {
    const octave = h("span.quiet");
    const score = h("strong.score", "–");
    const row = h("li", h("span.grow", h("strong", singer.name), octave), score);
    row.style.setProperty("--singer", singer.color);
    return { singer, octave, score, row };
  });
  const put = (element, text) => element.textContent !== text && (element.textContent = text);
  return {
    box: h("ul.choir", rows.map((r) => r.row)),
    update(from, to) {
      for (const { singer, octave, score } of rows) {
        if (!singer.scorer) continue;
        const { count, score: value } = singer.scorer.summary(from, to);
        put(octave, octaveText(singer.octave));
        put(score, count ? `${value}%` : "–");
      }
    },
  };
}

/** Save the scores of everyone who had a microphone to themselves and was heard. */
export async function saveScores(choir, from, entry) {
  const own = choir.singers.filter((s) => !s.shares && s.scorer.summary(from).sung >= 3);
  for (const singer of own) {
    try {
      const saved = await api("history", "POST", { ...entry, score: singer.scorer.summary(from).score, person: singer.id });
      if (singer.id === state.current) state.history = saved;
    } catch (error) {
      toast(`${singer.name}'s score wasn't saved: ${error.message}`);
    }
  }
  return own;
}

export const delayFor = (mic) => delays(mic.id).total / 1000;
