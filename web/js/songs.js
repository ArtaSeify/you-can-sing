// The song library: adding, browsing, and removing songs.

import { chooseSingers, together } from "./group.js";
import { clock, noteName } from "./music.js";
import { rangeWarning } from "./people.js";
import { api, button, confirmBox, h, local, state, toast } from "./ui.js";

const ACCEPT = ".mp3,.wav,.flac,.m4a,.aac,.ogg,.opus,.wma,.aiff,.aif,.mp4,.webm,.mkv,.mov,.mxl,.musicxml,.xml,.mid,.midi,.kar";

export const signed = (shift) => `${shift > 0 ? "+" : "−"}${Math.abs(shift)}`;
export const keyText = (shift) => (shift ? `key ${signed(shift)}` : "original key");

/** Whether a song suits this voice in its own key. */
export const fitText = ({ verdict, problem }) =>
  verdict === "great"
    ? "In your range"
    : {
        ok: { high: "A bit high for you", low: "A bit low for you", wide: "Stretches your range" },
        hard: { high: "Too high for you", low: "Too low for you", wide: "Too wide for your range" },
      }[verdict][problem];

/** Whether this voice can reach the notes, and what has to change so it can. */
export function fitTag(fit) {
  if (!fit) return null;
  const mark = { great: "●●●", ok: "●●○", hard: "●○○" }[fit.verdict];
  const text = fitText(fit);
  const how = [];
  // The better key may also need another octave than the original does.
  const far =
    fit.sing_octave === fit.octave ? "" : fit.sing_octave ? `, an octave ${fit.sing_octave < 0 ? "lower" : "higher"}` : ", at its own height";
  if (fit.octave) how.push(`sung an octave ${fit.octave < 0 ? "lower" : "higher"}`);
  if (fit.shift) how.push(`${fit.better === "great" ? "comfortable" : "easier"} in ${keyText(fit.shift)}${far}`);
  return h(
    `span.fit.${fit.verdict}`,
    h("span", { ariaHidden: "true" }, `${mark} `),
    text,
    how.length ? h("span.how", how.join(", ")) : null,
  );
}

export const cover = (song) =>
  song.details?.cover
    ? h("img.cover", { src: `api/songs/${song.id}/cover`, alt: "", loading: "lazy" })
    : h("span.cover", { ariaHidden: "true" }, song.sheet || song.attached ? "𝄞" : "♪");

/** Text without capitals, accents, or punctuation, so "dont" finds "Don't". */
const plain = (text) =>
  text.normalize("NFD").replace(/[\p{M}'’]/gu, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

/** Whether every word typed is somewhere in the song's title, artist, album, year, or genre. */
export function matches(song, typed) {
  const { album, year, genre } = song.details ?? {};
  const title = plain(song.title);
  // The title without spaces too: files are often named like "MySongTitle".
  const text = [title, title.replaceAll(" ", ""), plain([song.artist, album, year, genre].filter(Boolean).join(" "))].join(" ");
  return plain(typed).split(" ").every((word) => text.includes(word));
}

/** One song in a list. Pass refresh to allow removing and retrying it. */
export function songRow(song, refresh) {
  const { status } = song;
  const about = [song.artist || "Unknown artist", song.details?.album, song.details?.year];
  const name = [
    cover(song),
    h("span.grow", h("strong", song.title), h("span", about.filter(Boolean).join("  ·  "))),
  ];
  const removeButton = (label) =>
    h("button.icon", { type: "button", onclick: remove, title: label, ariaLabel: `${label}: ${song.title}` }, "✕");

  if (status.state === "ready") {
    const scores = state.history.filter((r) => r.song_id === song.id).map((r) => r.score);
    return h(
      ".song",
      h(
        "a.song-link",
        { href: `#sing/${song.id}` },
        name,
        fitTag(song.fit),
        h("span.quiet.fixed", song.range ? `${noteName(song.range.low)} – ${noteName(song.range.high)}` : ""),
        h("span.quiet.fixed", clock(song.duration)),
        h("span.fixed", scores.length ? `Best ${Math.max(...scores)}%` : ""),
      ),
      refresh && !song.starter ? removeButton("Remove song") : null,
    );
  }

  // Only on a phone: the PC has this song, and it can be copied over.
  if (status.state === "pc")
    return h(
      ".song.waiting",
      name,
      fitTag(song.fit),
      button("Get", () => local.getSongs([song.id]).catch((error) => toast(error.message)), "small"),
    );

  if (status.state === "error") {
    const retry = () =>
      api(`songs/${song.id}/retry`, "POST").then(refresh, (error) => toast(error.message));
    return h(
      ".song.waiting",
      name,
      h("span.error", status.error),
      button("Try again", retry, "small"),
      local ? null : removeButton("Remove song"),
    );
  }

  return h(
    ".song.waiting",
    name,
    h(
      "span.progress",
      h("span", status.state === "queued" ? "Waiting its turn" : status.stage),
      h("progress", { max: 1, value: status.progress ?? 0 }),
    ),
    refresh && !local ? removeButton("Cancel") : null,
  );

  async function remove() {
    const sure = await confirmBox(
      `Remove “${song.title}”?`,
      local
        ? "This removes it from your phone. If your PC still has it, you can get it again."
        : "This deletes the app's copy of the song. Your original file isn't touched.",
      "Remove song",
    );
    if (!sure) return;
    await api(`songs/${song.id}`, "DELETE").catch((error) => toast(error.message));
    refresh();
  }
}

/** The scales, easiest first. */
export function scales(page) {
  let timer;
  let closed = false;
  const list = h(".list");
  page.append(
    h("h1", "Scales"),
    h("p.lead", "Good for warming up and for training your ear. They're sung on do-re-mi, where “do” is the first note of the scale in any key."),
    list,
  );
  const draw = (all) => {
    const found = all.filter((s) => s.scale);
    list.replaceChildren(
      ...(found.length
        ? found.map((s) => songRow(s))
        : [h("p.quiet", h("a", { href: "#settings" }, "Connect to your PC"), " to get the scales onto this phone.")]),
    );
  };
  const refresh = async () => {
    try {
      const all = await api("songs");
      if (closed) return;
      draw(all);
      if (local) timer = setTimeout(refresh, 15000);
    } catch (error) {
      if (!closed) toast(error.message);
    }
  };
  const news = () => draw(local.list());
  local?.events.addEventListener("songs", news);
  refresh();
  return () => {
    closed = true;
    clearTimeout(timer);
    local?.events.removeEventListener("songs", news);
  };
}

export function songs(page, go) {
  let timer;
  let closed = false;
  let filter = "all";
  let all = [];

  const input = h("input", {
    type: "file",
    accept: ACCEPT,
    multiple: true,
    hidden: true,
    onchange: () => add(input.files),
  });
  const drop = h(
    "section.drop",
    h(
      ".grow",
      h("h2", "Add a song"),
      h("p", "Drop in a song (MP3, FLAC, M4A…) or sheet music (MusicXML or MIDI). Songs take a minute or two while the app finds the singer's notes and lyrics. Sheet music is ready in seconds, with the app playing the tune."),
    ),
    h("a.button", { href: "#library" }, "Find free songs"),
    button("Choose files", () => input.click(), "primary"),
    input,
  );
  const pcNote = h("p.tip", { hidden: true });
  const phoneAdd = local && h(
    "section.drop",
    h(".grow", h("h2", "Add a song"), h("p", "Pick songs saved on your phone. Your PC finds the singer's notes and lyrics, which takes a minute or two each.")),
    h("a.button", { href: "#library" }, "Find free songs"),
    button("Choose songs", () => local.addSongs().catch((error) => toast(error.message)), "primary"),
  );
  const query = h("input.search", {
    type: "search",
    placeholder: "Search by title, artist, album, or year",
    ariaLabel: "Search songs",
    oninput: () => draw(),
  });
  const nothing = h("p.quiet", { role: "status", hidden: true });
  const filters = h(".tabs", { role: "group", ariaLabel: "Filter songs" });
  const mine = h(".list");
  // Everything the app plays itself, easiest first.
  const groups = [
    ["Starter songs", "", (s) => s.level < 4],
    ["Beginner+ songs", "A small step up: wider ranges, bigger jumps, and trickier rhythms.", (s) => s.level >= 4],
  ].map(([title, about, has]) => {
    const list = h(".list");
    return { title, has, list, parts: [h("h2", title), about ? h("p.quiet", about) : null, list].filter(Boolean) };
  });
  const update = h(".update");
  const names = together().map((p) => p.name).join(", ");
  const singers = button(names ? "Change singers" : "Sing together", async () => {
    if (await chooseSingers()) go("songs");
  });
  const heading = h(".row", h("h1.grow", "Songs"), names ? h("span.quiet", `Singing together: ${names}`) : null, singers);
  page.append(heading, local ? phoneAdd : drop, pcNote, update, query, filters, nothing, mine);
  for (const { parts } of groups) page.append(...parts);

  if (state.profile.low === null) {
    filters.append(
      h("p.tip", h("a", { href: "#test" }, "Test your voice"), " to see which songs fit you and in which key."),
    );
  } else {
    const choices = [
      ["all", "All songs"],
      ["original", "In my range"],
      ["fits", "In my range with a key change"],
    ];
    for (const [value, label] of choices) {
      const choose = () => {
        filter = value;
        draw();
      };
      const tab = h("button.tab", { type: "button", onclick: choose }, label);
      tab.dataset.value = value;
      filters.append(tab);
    }
    const { low, high } = state.profile;
    filters.after(
      rangeWarning() ??
        h("p.quiet", `Matched to your range, ${noteName(low)} – ${noteName(high)}. “In your range” means comfortable for a whole song, so it leaves out the very ends of your range.`),
    );
  }

  function shown(song) {
    if (!matches(song, query.value)) return false;
    if (filter === "all" || song.status.state !== "ready") return true;
    if (!song.fit) return false;
    return (filter === "fits" ? song.fit.better : song.fit.verdict) !== "hard";
  }

  /** On a phone: whether the PC can be reached, and what's waiting there. */
  function drawPc() {
    const { name, away } = local.link();
    const sending = local.sendingNow();
    const there = all.filter((s) => s.status.state === "pc" && !s.starter); // starter songs come by themselves
    const lines = [];
    if (!name) lines.push(h("a", { href: "#settings" }, "Connect to your PC"), " to add songs and get the ones it has.");
    else if (sending) lines.push(`Sending ${sending} ${sending === 1 ? "song" : "songs"} to your PC. Keep the app open.`);
    else if (away) lines.push(`${name} can't be reached right now. You can still sing everything on your phone.`);
    else if (there.length > 1)
      lines.push(`${there.length} songs on ${name} aren't on your phone yet. `,
        button("Get them all", () => local.getSongs(there.map((s) => s.id)).catch((error) => toast(error.message)), "small"));
    pcNote.replaceChildren(...lines);
    pcNote.hidden = !lines.length;
  }

  function draw() {
    if (local) drawPc();
    for (const tab of filters.querySelectorAll(".tab"))
      tab.setAttribute("aria-pressed", tab.dataset.value === filter);
    const rows = (list, empty) => {
      const found = list.filter(shown).map((s) => songRow(s, refresh));
      return found.length ? found : [h("p.quiet", empty)];
    };
    const own = all.filter((s) => !s.starter);
    const old = local ? [] : own.filter((s) => s.outdated); // the PC takes care of its own songs
    update.replaceChildren(
      ...(old.length
        ? [
            h(
              "p.tip",
              `${old.length} ${old.length === 1 ? "song was" : "songs were"} added before the app got better at finding notes and timing lyrics. Updating takes up to a minute or two per song. Lyrics you corrected yourself stay. `,
              button(old.length === 1 ? "Update it" : "Update them", () => redo(old), "small"),
            ),
          ]
        : []),
    );
    // A search only shows the parts of the page where it found something.
    const searching = query.value.trim() !== "";
    mine.replaceChildren(
      ...rows(own, own.length ? "None of your songs match this filter." : "Songs you add appear here."),
    );
    mine.hidden = searching && !own.some(shown);
    for (const { title, has, list, parts } of groups) {
      const songs = all.filter((s) => s.starter && !s.scale && has(s));
      list.replaceChildren(...rows(songs, `No ${title.toLowerCase()} match this filter.`));
      for (const part of parts) part.hidden = searching && !songs.some(shown);
    }
    const none = searching && mine.hidden && groups.every(({ list }) => list.hidden);
    nothing.hidden = !none;
    nothing.replaceChildren(
      ...(none
        ? [`No songs match “${query.value.trim()}”${filter === "all" ? "" : " with this filter"}. You can also look in the `, h("a", { href: "#library" }, "free songs"), "."]
        : []),
    );
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      all = await api("songs");
      if (closed) return;
      draw();
      const busy = all.some((s) => ["queued", "processing"].includes(s.status.state));
      clearTimeout(timer);
      if (busy || local) timer = setTimeout(refresh, local && !local.busy() ? 15000 : 1500);
    } catch (error) {
      if (!closed) toast(error.message);
    }
  }

  async function redo(old) {
    for (const song of old)
      await api(`songs/${song.id}/redo`, "POST").catch((error) => toast(error.message));
    if (!closed) refresh();
  }

  async function add(files) {
    if (files.length) query.value = ""; // so the new songs show up
    for (const file of [...files]) {
      const form = new FormData();
      form.append("file", file);
      try {
        await api("songs", "POST", form);
      } catch (error) {
        toast(error.message);
      }
    }
    input.value = "";
    if (!closed) refresh();
  }

  const over = (event) => {
    event.preventDefault();
    drop.classList.add("over");
  };
  const out = (event) => {
    if (!event.relatedTarget) drop.classList.remove("over");
  };
  const dropped = (event) => {
    event.preventDefault();
    drop.classList.remove("over");
    if (event.dataTransfer.files.length) add(event.dataTransfer.files);
  };
  const news = () => {
    all = local.list();
    draw();
  };
  local?.events.addEventListener("songs", news);
  local?.events.addEventListener("news", news);
  document.addEventListener("dragover", over);
  document.addEventListener("dragleave", out);
  document.addEventListener("drop", dropped);
  refresh();
  return () => {
    closed = true;
    clearTimeout(timer);
    local?.events.removeEventListener("songs", news);
    local?.events.removeEventListener("news", news);
    document.removeEventListener("dragover", over);
    document.removeEventListener("dragleave", out);
    document.removeEventListener("drop", dropped);
  };
}
