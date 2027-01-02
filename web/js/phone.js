// The Android app's stand-in for the local server. Singers, scores, and finished
// songs live on the phone. Preparing and changing songs is passed on to the PC.
//
// window.Phone is the Android side (Bridge in phone/src/local/youcansing/MainActivity.java).

import { bestFit } from "./fit.js";

const { Phone } = window;
const SETTINGS = {
  mic_id: "", latency_ms: 60, delays: {}, sound_profiles: [], sound_profile: "", group: [], find_lyrics: true, check_updates: true,
  difficulty: "easy", karaoke: false, hide_singing: false, hide_notes: false, vocals_volume: 0.6, backing_volume: 0.9,
};
const DEVICE = ["mic_id", "latency_ms", "delays", "sound_profiles", "sound_profile", "group", "check_updates"];
const AWAY = "Your PC can't be reached. Check that You Can Sing! is open on it, and that your phone is on the same Wi-Fi.";

const read = (name, fallback) => JSON.parse(Phone.read(name) || "null") ?? fallback;
const write = (name, value) => Phone.write(name, JSON.stringify(value));
const now = () => Date.now() / 1000;
const copy = (value) => JSON.parse(JSON.stringify(value));

// --- Asking the Android side, which answers later
const waiting = new Map();
let tickets = 0;
window.phoneReply = (ticket, status, text) => {
  waiting.get(ticket)?.({ status, text });
  waiting.delete(ticket);
};
const ask = (method, ...args) =>
  new Promise((resolve) => {
    waiting.set(++tickets, resolve);
    Phone[method](tickets, ...args);
  });

function answer({ status, text }) {
  let data = null;
  try {
    data = JSON.parse(text);
  } catch {}
  if (status >= 200 && status < 300) return data;
  const error = new Error(status === 0 ? AWAY : typeof data?.detail === "string" ? data.detail : "Something went wrong. Try again.");
  error.away = status === 0;
  throw error;
}
const pc = async (path, method = "GET", body) =>
  answer(await ask("call", method, `/api/${path}`, body === undefined ? "" : JSON.stringify(body)));

/** Lets pages react: "songs" when the list changes, "link" when the PC connection does. */
export const events = new EventTarget();
const tell = (name) => events.dispatchEvent(new Event(name));

// --- Singers
let everyone = read("people.json", null);
if (!everyone) {
  everyone = { current: "me", people: [{ id: "me", name: "Me" }] };
  write("people.json", everyone);
}
const DEFAULTS = { profile: { low: null, high: null, tested_at: null }, lessons: {}, history: [], settings: {} };
const mine = (name, id = everyone.current) => read(`${id}-${name}.json`, copy(DEFAULTS[name]));
const keep = (name, value, id = everyone.current) => {
  write(`${id}-${name}.json`, value);
  return value;
};
const settings = () => ({ ...SETTINGS, ...mine("settings"), ...read("device.json", {}) });

const who = () => ({
  current: everyone.current,
  people: everyone.people.map((p) => {
    const { low, high } = mine("profile", p.id);
    return { ...p, low, high };
  }),
});
const all = () => ({
  profile: mine("profile"), settings: settings(), lessons: mine("lessons"), history: mine("history"), ...who(),
});
function savePeople(next) {
  everyone = next;
  write("people.json", next);
}
function cleanName(body, own) {
  const name = body.name.trim().slice(0, 40);
  if (!name) throw new Error("Type a name first.");
  if (everyone.people.some((p) => p.name.toLowerCase() === name.toLowerCase() && p.id !== own))
    throw new Error(`There's already a profile called ${name}.`);
  return name;
}

// --- Songs
// here: {id: summary + notes for the fit}. wanted: ids to fetch from the PC once they're ready.
let here = read("songs.json", {});
let wanted = new Set(read("wanted.json", []));
let onPc = []; // the PC's list, when it was last reached
let away = false;
let moving = null; // {id, share} of the song being copied now
const TRIES = 3;
const failures = new Map(); // copies that went wrong; after a few tries they wait until asked for
const gaveUp = (id) => (failures.get(id) ?? 0) >= TRIES;
let sending = 0;

const saveHere = () => write("songs.json", here);
const saveWanted = () => write("wanted.json", [...wanted]);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function summary(song) {
  const { low, high } = mine("profile");
  const { notes, ...rest } = song;
  return { ...rest, outdated: false, fit: bestFit(notes, low, high) };
}

/** What the page shows for a song that isn't on the phone. */
function remote(song) {
  const { low, high } = mine("profile");
  let status = song.status;
  if (moving?.id === song.id) status = { state: "processing", stage: "Copying to your phone", progress: moving.share };
  else if (status.state === "ready") status = { state: wanted.has(song.id) && !gaveUp(song.id) ? "queued" : "pc" };
  return { ...song, status, fit: low === null ? null : song.fit };
}

/** Every song on the phone, and those only the PC has. */
export function list() {
  const local = Object.values(here).map(summary);
  const others = onPc.filter((s) => !here[s.id]).map(remote);
  return [...local, ...others].sort(
    (a, b) => b.created - a.created || (a.level ?? 0) - (b.level ?? 0) || a.title.localeCompare(b.title),
  );
}

let refreshing = null;
/** Ask the PC for its list, then copy whatever is wanted and ready. */
function refresh() {
  refreshing ??= (async () => {
    try {
      const songs = await pc("songs");
      onPc = songs;
      away = false;
      copyWanted();
    } catch (error) {
      away = true;
      if (!error.away) throw error;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

let copying = false;
async function copyWanted() {
  if (copying) return;
  copying = true;
  try {
    for (;;) {
      const next = onPc.find(
        (s) =>
          s.status.state === "ready" && !gaveUp(s.id) &&
          (here[s.id] ? !same(here[s.id].changed, s.changed) : wanted.has(s.id) || s.starter),
      );
      if (!next) break;
      try {
        await fetchSong(next.id);
      } catch (error) {
        if (error.away) break; // the next refresh carries on
        failures.set(next.id, (failures.get(next.id) ?? 0) + 1);
        console.warn(`Copying ${next.id} failed: ${error.message}`);
      }
    }
  } finally {
    copying = false;
    moving = null;
    tell("songs");
  }
}
window.phoneProgress = (id, share) => {
  if (moving?.id !== id) return;
  moving.share = share;
  tell("songs");
};

/** Copy one finished song to the phone, or bring its copy up to date. */
async function fetchSong(id) {
  moving = { id, share: 0 };
  tell("songs");
  const song = await pc(`songs/${id}`);
  if (!song.analysis) throw new Error("This song isn't ready yet.");
  const sameSound = here[id] && here[id].changed?.[2] === song.changed[2];
  const { low, high } = mine("profile");
  const shifts = [...new Set([0, bestFit(song.analysis.notes, low, high)?.shift ?? 0])];
  const files = [];
  if (song.details?.cover) files.push("cover");
  const hasSheet = song.sheet || song.attached;
  for (const shift of shifts) {
    if (!sameSound) for (const stem of ["vocals", "backing"]) files.push(`audio/${stem}?shift=${shift}&speed=1`);
    if (hasSheet) files.push(`sheet?shift=${shift}`);
  }
  const { fit, ...kept } = song;
  answer(await ask("copySong", id, JSON.stringify(kept), JSON.stringify(files), !sameSound));
  remember(kept);
  moving = null;
}

function remember({ analysis, fit, ...song }) {
  const notes = analysis.notes.map(({ start, end, midi, listen }) => ({ start, end, midi, listen }));
  here = { ...here, [song.id]: { ...song, notes } };
  saveHere();
  wanted.delete(song.id);
  saveWanted();
  tell("songs");
}

/** A song page's data. Songs that aren't on the phone are copied first. */
async function open(id) {
  if (!here[id]) {
    want([id]);
    await fetchSong(id);
  }
  const song = JSON.parse(Phone.readSong(id));
  return { ...song, ...summary(here[id]), analysis: song.analysis };
}

function want(ids) {
  for (const id of ids) {
    failures.delete(id);
    wanted.add(id);
  }
  saveWanted();
}

/** Changes made on the PC come back as the whole song; bring the copy up to date. */
async function changeOnPc(id, path, method, body) {
  await pc(path, method, body);
  await fetchSong(id);
  return open(id);
}

/** Let the user pick files and send them to the PC. Resolves to its answers. */
async function send(path, many) {
  const results = answer(await ask("pick", `/api/${path}`, many));
  return results.map(({ status, text }) => {
    try {
      return { value: answer({ status, text }) };
    } catch (error) {
      return { error };
    }
  });
}

export async function addSongs() {
  await arrived(await send("songs", true));
}
async function arrived(results) {
  want(results.filter((r) => r.value).map((r) => r.value.id));
  const wrong = results.find((r) => r.error)?.error;
  await refresh();
  tell("songs");
  if (wrong) throw wrong;
}
/** Songs sent here with Android's Share button. */
window.phoneShared = (text) => arrived(JSON.parse(text).map(({ status, text }) => {
  try {
    return { value: answer({ status, text }) };
  } catch (error) {
    return { error };
  }
}));
window.phoneSending = (count) => {
  sending = count;
  tell("songs");
};
export const sendingNow = () => sending;

/** Send a sheet for a song. Resolves to false if nothing was picked. */
export async function sendSheet(id) {
  const [result] = await send(`songs/${id}/sheet`, false);
  if (!result) return false;
  if (result.error) throw result.error;
  await fetchSong(id);
  return true;
}

export function getSongs(ids) {
  want(ids);
  tell("songs");
  return refresh();
}

// --- The PC
export const link = () => ({ name: Phone.pc(), away });

export async function connect({ hosts, port, code }) {
  const fresh = !Phone.pc() && everyone.people.length === 1 && mine("profile").low === null;
  const reply = answer(await ask("pair", JSON.stringify(hosts), Number(port), code));
  failures.clear();
  if (fresh && reply.people.length) {
    // A new phone starts with the PC's singers, scores, and finished lessons.
    for (const { id, name, low, high, ...saved } of reply.people)
      for (const [kind, value] of Object.entries(saved)) if (kind in DEFAULTS) write(`${id}-${kind}.json`, value);
    savePeople({ current: reply.current, people: reply.people.map(({ id, name }) => ({ id, name })) });
  }
  tell("link");
  await refresh();
  return { name: reply.pc, copied: fresh, range: mine("profile").low !== null };
}
export function disconnect() {
  Phone.forget();
  onPc = [];
  tell("link");
  tell("songs");
}

// --- The same addresses the PC app answers
const ROUTES = [
  ["GET", /^state$/, () => all()],
  ["PUT", /^profile$/, (body) => {
    if (body.high - body.low < 3) throw new Error("The highest note must be above the lowest note.");
    return keep("profile", { ...body, tested_at: now() });
  }],
  ["PUT", /^settings$/, (body) => {
    const next = { ...settings(), ...body };
    const pick = (yes) => Object.fromEntries(Object.entries(next).filter(([k]) => DEVICE.includes(k) === yes));
    write("device.json", pick(true));
    keep("settings", pick(false));
    return next;
  }],
  ["POST", /^lessons\/([a-z0-9-]+)$/, (_, id) => keep("lessons", { ...mine("lessons"), [id]: now() })],
  ["POST", /^history$/, ({ person = everyone.current, ...body }) => {
    if (!everyone.people.some((p) => p.id === person)) throw new Error("That profile doesn't exist any more.");
    return keep("history", [...mine("history", person), { ...body, at: now() }].slice(-1000), person);
  }],
  ["POST", /^people$/, (body) => {
    const person = { id: Array.from(crypto.getRandomValues(new Uint8Array(6)), (b) => b.toString(16).padStart(2, "0")).join(""), name: cleanName(body) };
    savePeople({ current: person.id, people: [...everyone.people, person] });
    return all();
  }],
  ["POST", /^people\/([a-z0-9-]+)\/select$/, (_, id) => {
    savePeople({ ...everyone, current: id });
    return all();
  }],
  ["PATCH", /^people\/([a-z0-9-]+)$/, (body, id) => {
    const name = cleanName(body, id);
    savePeople({ ...everyone, people: everyone.people.map((p) => (p.id === id ? { ...p, name } : p)) });
    return who();
  }],
  ["DELETE", /^people\/([a-z0-9-]+)$/, (_, id) => {
    const people = everyone.people.filter((p) => p.id !== id);
    if (!people.length) throw new Error("Keep at least one profile.");
    savePeople({ people, current: everyone.current === id ? people[0].id : everyone.current });
    for (const kind of Object.keys(DEFAULTS)) Phone.write(`${id}-${kind}.json`, "");
    return all();
  }],
  ["GET", /^update(\?look=true)?$/, async (_, look) => {
    const { number, name, address } = JSON.parse(Phone.release());
    const found = { number, name, state: "unknown", next: null };
    if (!address) return { ...found, state: "off" };
    if (!look) return found;
    let next;
    try {
      next = answer(await ask("lookForUpdate"));
    } catch (error) {
      return { ...found, state: "problem", problem: error.message };
    }
    if (next.number <= number) return { ...found, state: "current" };
    return { ...found, state: "available", next: { ...next, size: next.phone.size } };
  }],
  ["POST", /^update$/, async () => answer(await ask("installUpdate"))],
  // The list appears at once; news from the PC follows as a "songs" event.
  ["GET", /^songs$/, () => {
    if (Phone.pc()) refresh().then(() => tell("news"), (error) => console.warn(error.message));
    return list();
  }],
  ["GET", /^songs\/([a-z0-9-]+)$/, (_, id) => open(id)],
  ["DELETE", /^songs\/([a-z0-9-]+)$/, (_, id) => {
    const { [id]: gone, ...rest } = here;
    here = rest;
    saveHere();
    wanted.delete(id);
    saveWanted();
    if (gone) Phone.removeSong(id);
    return { ok: true };
  }],
  ["PATCH", /^songs\/([a-z0-9-]+)$/, (body, id) => changeOnPc(id, `songs/${id}`, "PATCH", body)],
  ["POST", /^songs\/([a-z0-9-]+)\/sheet\/([a-z0-9-]+)$/, (body, id, sheet) => changeOnPc(id, `songs/${id}/sheet/${sheet}`, "POST")],
  ["DELETE", /^songs\/([a-z0-9-]+)\/sheet$/, (body, id) => changeOnPc(id, `songs/${id}/sheet`, "DELETE")],
  ["GET", /^library\?/, async (_, ...rest) => {
    const { low, high } = mine("profile");
    const range = low === null ? "" : `&low=${low}&high=${high}`;
    const found = await pc(rest.at(-1) + range);
    return { ...found, songs: found.songs.map((s) => ({ ...s, added: Boolean(here[s.id]), fit: low === null ? null : s.fit })) };
  }],
  ["POST", /^library\/([a-z0-9-]+)$/, async (_, id) => {
    const song = await pc(`library/${id}`, "POST");
    want([id]);
    await fetchSong(id);
    return song;
  }],
];

export async function api(path, method = "GET", body) {
  for (const [verb, pattern, work] of ROUTES) {
    const match = verb === method && pattern.exec(path);
    if (match) return copy((await work(body, ...match.slice(1), path)) ?? null);
  }
  const result = await pc(path, method, body);
  return result;
}

/** Is there news worth waiting for: a song being prepared or copied? */
export const busy = () =>
  Boolean(moving) || sending > 0 || (!away && onPc.some((s) => ["queued", "processing"].includes(s.status.state)));

// Android cuts off apps in the background, so catch up on coming back.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && Phone.pc()) refresh().then(() => tell("news"), (error) => console.warn(error.message));
});
