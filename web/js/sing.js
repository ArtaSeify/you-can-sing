// The sing-along page.

import { attachSheet } from "./attach.js";
import { Mic, Player, audioContext, delays, micProblem } from "./audio.js";
import { delayTest } from "./delay.js";
import { groupKey } from "./fit.js";
import { Choir, chooseSingers, delayFor, saveScores, scoreboard, together } from "./group.js";
import { Highway } from "./highway.js";
import { clock, noteName, rightToLeft } from "./music.js";
import { Scorer } from "./score.js";
import { SheetView } from "./score-sheet.js";
import { profilePick } from "./sound-profiles.js";
import { cover, fitText, keyText, signed } from "./songs.js";
import { api, button, dialog, everyFrame, h, local, saveSettings, state, toast } from "./ui.js";

const RUN_UP = 1.5; // seconds to get ready before the start or a practiced line
const COUNTDOWN = 3; // seconds counted down before a practiced line
const MAX_SHIFT = 6;
const PLAY = "▶  Sing";
const PAUSE = "❚❚  Pause";
const DETAILS = [
  ["album", "Album"], ["album_artist", "Album artist"], ["year", "Year"], ["genre", "Genre"],
  ["track", "Track"], ["disc", "Disc"], ["composer", "Composer"], ["lyricist", "Lyricist"],
  ["conductor", "Conductor"], ["label", "Label"], ["bpm", "Tempo (BPM)"], ["key", "Key"],
  ["language", "Language"], ["copyright", "Copyright"], ["isrc", "ISRC"], ["comment", "Comment"],
  ["format", "File"],
];
let showSheet = true; // remembered while the app is open

export function sing(page, go, id) {
  let closed = false;
  let cleanup = () => {};
  page.append(h("p.quiet", "Loading the song…"));
  api(`songs/${id}`)
    .then((song) => {
      if (closed) return;
      if (!song.analysis) return go("songs");
      page.replaceChildren();
      cleanup = stage(page, song, go);
    })
    .catch((error) => {
      if (closed) return;
      toast(error.message);
      go("songs");
    });
  return () => {
    closed = true;
    cleanup();
  };
}

/** What the fit means for this singer, in a sentence or two. */
function advice(fit) {
  if (!fit) return "";
  const parts = [`${fitText(fit)}${fit.verdict === "great" ? "." : " in the original key."}`];
  if (fit.shift) parts.push(`Set to ${keyText(fit.shift)}, which is ${fit.better === "great" ? "comfortable" : "easier"}.`);
  else if (fit.verdict === "hard") parts.push("Skip any notes that strain.");
  if (fit.sing_octave) parts.push(`You'll sing an octave ${fit.sing_octave < 0 ? "below" : "above"} the recording.`);
  return parts.join(" ");
}

function stage(page, song, go) {
  const { analysis } = song;
  const { lines } = analysis;
  const settings = state.settings;
  const player = new Player(song.id);
  const parts = lines.length ? lines : analysis.phrases;
  const written = song.sheet ?? song.attached; // sheet music, if there is any
  const hasSheet = Boolean(written) && analysis.notes.some((n) => n.id);
  const singer = song.sheet || song.starter ? "Melody" : "Singer";
  const group = together();
  const choir = group.length ? new Choir(group) : null;
  const board = choir && scoreboard(choir);
  const octave = choir ? 0 : (song.fit?.sing_octave ?? 0);
  let shift = choir ? groupKey(analysis.notes, group) : (song.fit?.shift ?? 0);
  let speed = 1;
  let scorer = null;
  let trace = [];
  let live = null;
  let loop = null; // the line being repeated
  let counting = null; // the line being counted down to
  let hold = 0; // seconds of silence before the music starts
  let mic = null;
  let ended = false;
  let unseen = false; // a song ended during karaoke, and its score can still be shown
  let closed = false;
  let from = -RUN_UP; // where this run started
  let whole = true; // only full runs at one setting count toward saved scores
  player.position = from;

  // --- Layout
  const canvas = h("canvas.highway");
  const highway = new Highway(canvas);
  highway.rtl = rightToLeft(lines.map((line) => line.text).join(" "));
  const lineNow = h("p.lyric");
  const lineNext = h("p.lyric.next");
  const scoreText = h("strong.score", "–");
  const playButton = button(PLAY, toggle, "primary");
  const time = h("span.quiet.time");
  const seek = h("input.seek", {
    type: "range",
    min: 0,
    max: analysis.duration,
    step: 0.1,
    value: 0,
    ariaLabel: "Position in the song",
    oninput: () => moveTo(Number(seek.value)),
  });
  const keyLabel = h("span.value");
  // The buttons only choose. Nothing loads until "Change key" is pressed.
  let picked = shift;
  const keyButton = (label, by, mark) =>
    h("button.icon", { type: "button", ariaLabel: label, onclick: () => pickKey(picked + by) }, mark);
  const keyApply = button("Change key", () => setSound(picked, speed), "small");
  function pickKey(value) {
    picked = Math.max(-MAX_SHIFT, Math.min(MAX_SHIFT, value));
    keyLabel.textContent = picked ? signed(picked) : "Original";
    keyDown.disabled = picked <= -MAX_SHIFT;
    keyUp.disabled = picked >= MAX_SHIFT;
    keyApply.disabled = picked === shift && Boolean(player.buffers);
    keyApply.classList.toggle("primary", !keyApply.disabled);
  }
  const keyDown = keyButton("Lower the key", -1, "−");
  const keyUp = keyButton("Raise the key", 1, "+");
  const speedPick = h(
    "select",
    { ariaLabel: "Speed", onchange: () => setSound(picked, Number(speedPick.value)) },
    [1, 0.9, 0.75, 0.5].map((v) =>
      h("option", { value: v }, v === 1 ? "Full speed" : `${Math.round(v * 100)}%`),
    ),
  );
  const volume = (stem, label) => {
    const key = `${stem}_volume`;
    const saved = () => !(settings.karaoke && stem === "vocals"); // karaoke's silence is only for karaoke
    const usual = () => {
      slider.value = saved() ? settings[key] : 0;
      player.volume(stem, Number(slider.value));
    };
    const slider = h("input", {
      type: "range",
      min: 0,
      max: 1,
      step: 0.05,
      oninput: () => player.volume(stem, Number(slider.value)),
      onchange: () =>
        saved() && saveSettings({ [key]: Number(slider.value) }).catch((error) => toast(error.message)),
    });
    usual();
    return { usual, box: h("label.volume", label, slider) };
  };
  const vocals = volume("vocals", singer);
  const backing = volume("backing", "Music");
  const option = (key, label) => {
    const box = h("input", {
      type: "checkbox",
      checked: settings[key],
      onchange: () => {
        settings[key] = box.checked; // at once, so the page follows even if saving fails
        if (key === "karaoke") vocals.usual();
        showOptions();
        saveSettings({ [key]: box.checked }).catch((error) => toast(error.message));
        if (key === "hide_notes" && hasSheet) setSheet(showSheet);
        if (key === "hide_notes" && !settings.hide_notes && canLookBack())
          player.seek(analysis.notes.find((n) => n.start >= from)?.start ?? 0); // the start of what was sung
        if (unseen && !settings.karaoke) results();
      },
    });
    return h("label.check", box, label);
  };
  const hideNotes = option("hide_notes", "Hide the notes to sing");
  const hideSinging = option("hide_singing", choir ? "Hide our notes" : "Hide my notes");
  function showOptions() {
    page.classList.toggle("karaoke", settings.karaoke);
    page.classList.toggle("hide-singing", settings.hide_singing);
    page.classList.toggle("hide-notes", settings.hide_notes);
    highway.plain = settings.hide_singing;
    highway.blind = settings.hide_notes;
    if (settings.hide_singing) sheetView?.clear();
  }
  const sheetBox = h(".sheet", { tabIndex: 0, role: "img", ariaLabel: "Sheet music" });
  const sheetView = hasSheet ? new SheetView(sheetBox, song.id, jumpTo) : null;
  const sheetToggle = h("button.tab", { type: "button", onclick: () => setSheet(!showSheet) }, "Sheet music");
  function setSheet(on) {
    showSheet = on;
    sheetToggle.setAttribute("aria-pressed", on);
    const visible = on && !settings.hide_notes; // the sheet would give the notes away
    sheetToggle.disabled = settings.hide_notes;
    sheetBox.hidden = !visible;
    canvas.classList.toggle("short", visible);
    if (visible) sheetView.load(shift).then(() => (marked = 0)).catch((error) => toast(error.message));
  }
  /** Go to a clicked note: the next time it's sung after now, or else the first. */
  function jumpTo(noteId) {
    const times = analysis.notes.filter((n) => n.id === noteId).map((n) => n.start);
    if (!times.length) return;
    const now = player.heard();
    moveTo(Math.max(0, (times.find((t) => t > now) ?? times[0]) - 0.3));
  }
  // After the song, the picture can be dragged to look back over it.
  let dragged = null;
  canvas.addEventListener("pointerdown", (event) => {
    if (!canLookBack()) return;
    dragged = event.clientX;
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (dragged === null || !canLookBack()) return;
    const by = ((dragged - event.clientX) / highway.perSecond) * (highway.rtl ? -1 : 1);
    dragged = event.clientX;
    moveTo(Math.max(0, Math.min(analysis.duration, player.position + by)));
  });
  for (const name of ["pointerup", "pointercancel"]) canvas.addEventListener(name, () => (dragged = null));
  const lookTip = h("p.tip", { hidden: true }, "Drag the picture or the slider to look back over how you sang.");
  let marked = 0; // notes already coloured on the sheet
  const busy = h(".busy", "Getting the song ready…");
  const count = h(".count", { hidden: true, ariaHidden: "true" });
  const stopLoop = button("Stop repeating", () => setLoop(null), "small");
  const rows = new Map(
    parts.map((part, i) => {
      const score = h("span.part-score");
      const row = h(
        "li",
        h(
          "button.part",
          { type: "button", onclick: () => practice(part) },
          h("span.quiet.fixed", clock(part.start)),
          h("span.grow", { dir: "auto" }, part.text ?? `Phrase ${i + 1}`),
          score,
        ),
      );
      return [part, { row, score }];
    }),
  );

  page.append(
    h(
      "header.song-head",
      song.scale ? h("a.back", { href: "#scales" }, "← Scales") : h("a.back", { href: "#songs" }, "← Songs"),
      cover(song),
      h(
        ".grow",
        h("h1", song.title),
        h("p.quiet", [song.artist, choir ? groupAdvice() : advice(song.fit)].filter(Boolean).join("  ·  ")),
      ),
      hasSheet ? sheetToggle : null,
      button(choir ? "Change singers" : "Sing together", singers, "small"),
      song.starter || song.sheet
        ? null
        : button(song.attached ? "Change sheet" : "Add sheet music", sheetMusic, "small"),
      song.starter ? null : button("Edit song", edit, "small"),
      h(".score-box", h("span.quiet", choir ? "Together" : "Score"), scoreText),
    ),
    board?.box ?? "",
    h(
      ".board",
      canvas,
      busy,
      count,
      h(
        highway.rtl ? ".legend.left" : ".legend",
        h("span.k-singer", song.sheet || song.starter ? "The tune" : "Singer's notes"),
        choir
          ? h("span.k-group", "Thick line: in tune")
          : [h("span.k-hit", "You, in tune"), h("span.k-you", "You, off")],
      ),
    ),
  );
  page.append(lookTip);
  if (hasSheet) page.append(sheetBox);
  if (lines.length) page.append(h(".lyrics", lineNow, lineNext));
  const delayTip = h("p.tip", { hidden: true },
    "Is your line late, or do the notes pass before you hear them? ",
    button("Match my headphones' delay", testDelay, "small"));
  if (song.lyrics?.source === "lrclib") page.append(h("p.quiet.centre", "Lyrics from ", h("a", { href: "https://lrclib.net", target: "_blank" }, "LRCLIB")));
  if (song.status.warning) page.append(h("p.tip", song.status.warning));
  page.append(
    h(
      ".transport",
      playButton,
      button("Start over", () => restart(-RUN_UP)),
      time,
      seek,
    ),
    h(
      ".controls",
      h(".control", h("span", "Key"), h(".row.tight", keyDown, keyLabel, keyUp, keyApply)),
      h(".control", h("span", "Speed"), speedPick),
      vocals.box,
      backing.box,
      settings.sound_profiles?.length ? h(".control", h("span", "Sound"), profilePick(() => (delayTip.hidden = delays().measured))) : null,
      h(".control.options", option("karaoke", "Karaoke mode"), hideNotes, hideSinging),
    ),
    delayTip,
    h(
      "section.practice",
      h(".row", h("h2", "Practice a line"), stopLoop),
      h("ol.parts", [...rows.values()].map((r) => r.row)),
    ),
  );

  const facts = DETAILS.filter(([name]) => song.details?.[name]);
  if (facts.length)
    page.append(
      h(
        "section",
        h("h2", "About this song"),
        h("dl.facts", facts.map(([name, label]) => h(".fact", h("dt", label), h("dd", song.details[name])))),
      ),
    );

  // --- Key and speed
  let ticket = 0;
  async function setSound(nextShift, nextSpeed) {
    if (Math.abs(nextShift) > MAX_SHIFT) return;
    const mine = ++ticket;
    const wanted = () => !closed && mine === ticket;
    busy.hidden = false;
    playButton.disabled = true;
    try {
      if (!(await player.load(nextShift, nextSpeed, wanted))) return;
      apply(nextShift, nextSpeed);
    } catch (error) {
      if (!wanted()) return;
      // Without the PC, a phone may only have the song in its own key.
      if (!player.buffers && nextShift) return setSound(0, 1);
      toast(error.message);
      speedPick.value = speed;
      pickKey(shift);
    }
    busy.hidden = Boolean(player.buffers);
    playButton.disabled = !player.buffers;
  }

  function apply(nextShift, nextSpeed) {
    // Changing anything partway makes it a mixed run, scored from here on.
    unseen = false;
    if (player.position > 0) whole = false;
    from = player.position;
    [shift, speed] = [nextShift, nextSpeed];
    const moved = shift + 12 * octave;
    const notes = analysis.notes.map((n) => ({ ...n, midi: n.midi + moved }));
    const contour = {
      hop: analysis.contour.hop,
      midi: analysis.contour.midi.map((m) => (m === null ? null : m + moved)),
    };
    if (choir) {
      choir.setSong(notes, contour, shift, analysis.notes, settings.difficulty);
      scorer = choir;
      showLanes();
    } else {
      scorer = new Scorer(notes, contour, settings.difficulty);
      highway.setNotes(notes, contour, {
        beats: analysis.beats,
        bars: analysis.bars,
        words: labels(notes),
        filled: (i) => scorer.noteScore(i),
      });
    }
    trace = [];
    marked = 0;
    if (hasSheet && showSheet) sheetView.load(shift).catch((error) => toast(error.message));
    pickKey(shift);
    speedPick.value = speed;
  }

  /** The notes in every octave being sung, with the words under the lowest. */
  function showLanes(glide = false) {
    const lanes = choir.lanes();
    highway.setLanes(lanes, { beats: analysis.beats, bars: analysis.bars, words: labels(lanes[0].notes), glide });
  }

  /** Syllables from the sheet, or else the words, each at the height of its note. */
  function labels(notes) {
    const sung = notes.filter((n) => n.text);
    const wordy = song.lyrics?.source === undefined || song.lyrics.source === "sheet";
    if (sung.length && wordy)
      return sung.map((n, i) => ({
        at: n.start,
        midi: n.midi,
        text: n.text + (sung[i + 1]?.inside && !n.text.endsWith("-") ? "-" : ""),
      }));
    // A word starts on its vowel, so it belongs to the note that begins closest
    // to it. A word in the middle of a longer note stays where it is sung.
    let from = 0;
    return lines.flatMap((line) =>
      line.words.map((w) => {
        while (from > 0 && notes[from].start > w.start - 0.5) from -= 1;
        while (from < notes.length - 1 && notes[from].end < w.start - 0.2) from += 1;
        let best = notes[from];
        for (let i = from; i < notes.length && notes[i].start < w.start + 0.25; i++)
          if (Math.abs(notes[i].start - w.start) < Math.abs(best.start - w.start)) best = notes[i];
        const starts = Math.abs(best.start - w.start) < 0.18;
        const under = starts ? best : notes[scorer.nearest(w.start + 0.05)];
        return { at: starts ? best.start : w.start, text: w.text, midi: under.midi };
      }),
    );
  }

  // --- Playing and listening
  let opening = false;
  async function toggle() {
    if (player.playing) {
      player.pause();
      playButton.textContent = PLAY;
      return;
    }
    if (playButton.disabled || opening) return;
    audioContext(); // wakes the audio up while we're inside a click
    await listen();
    if (closed || playButton.disabled) return;
    if (ended) restart(-RUN_UP);
    player.play(hold);
    hold = 0;
    playButton.textContent = PAUSE;
  }

  /** Open the microphone. Karaoke uses it too, so the score is there once karaoke is turned off. */
  async function listen() {
    if (mic || opening) return;
    opening = true;
    try {
      const opened = choir ? await openAll() : await Mic.open(settings.mic_id, hear);
      if (closed) opened.close();
      else {
        mic = opened;
        delayTip.hidden = delays().measured;
      }
    } catch (error) {
      toast(`${micProblem(error)} The song still plays, without a score.`);
    }
    opening = false;
  }

  async function openAll() {
    await choir.open((from, frame) => {
      if (!player.playing || !scorer) return;
      if (choir.hear(from, frame, player.at(frame.time - delayFor(from)))) showLanes(true);
    });
    return choir; // closes like a microphone
  }

  function hear({ time: at, midi }) {
    live = null;
    if (!player.playing || !scorer) return;
    const position = player.at(at - delays().total / 1000);
    if (position < 0) return;
    const result = scorer.add(position, midi);
    if (!result) return;
    live = { ...result, label: noteName(midi) };
    trace.push({ at: position, shown: result.shown, ok: result.ok });
  }

  // --- Moving around
  /** Whether a finished run is still there to look back over. */
  const canLookBack = () => ended && (choir ? choir.singers.some((s) => s.trace.length) : trace.length) > 0;
  /** Go to a place in the song: to sing from there, or just to look once the song is over. */
  function moveTo(position) {
    if (canLookBack()) player.seek(position);
    else restart(position, { full: false });
  }
  function restart(position, { full = position <= 0, part = null } = {}) {
    ended = false;
    unseen = false;
    counting = null;
    hold = 0;
    whole = full;
    from = position;
    trace = [];
    live = null;
    scorer?.reset();
    sheetView?.clear();
    marked = 0;
    player.seek(position);
    setLoop(part);
  }
  function setLoop(part) {
    loop = part;
    stopLoop.hidden = !part;
    for (const [p, { row }] of rows) row.classList.toggle("looping", p === part);
  }
  function practice(part) {
    if (player.playing) toggle();
    restart(part.start - RUN_UP * speed, { full: false, part });
    counting = part;
    hold = COUNTDOWN - RUN_UP; // the music joins in partway through the count
    toggle();
  }
  const partSummary = (part) => scorer.summary(part.start - 0.1, part.end);
  function showPartScore(part) {
    const { count, score } = partSummary(part);
    if (count) rows.get(part).score.textContent = `${score}%`;
  }

  // --- Every frame
  let shownLyric = null;
  function lyrics(position) {
    const next = lines.findIndex((line) => position < line.end + 0.3);
    const index = loop ? Math.max(next, lines.indexOf(loop)) : next; // not the line before it
    const line = lines[index];
    const started = line ? line.words.filter((w) => w.start <= position).length : 0;
    const key = `${index}:${started}`;
    if (key === shownLyric) return;
    shownLyric = key;
    const way = (text) => (rightToLeft(text ?? "", highway.rtl) ? "rtl" : "ltr");
    lineNow.dir = way(line?.text);
    lineNext.dir = way(line && lines[index + 1]?.text);
    const kind = (i) => (i < started - 1 ? "span.sung" : i === started - 1 ? "span.now" : "span");
    lineNow.replaceChildren(...(line?.words ?? []).flatMap((w, i) => [h(kind(i), w.text), " "]));
    lineNext.textContent = (line && lines[index + 1]?.text) || "";
  }

  /** 3, 2, 1, with the line starting right after the 1. */
  function countDown(position) {
    if (!counting) return;
    const left = Math.ceil((counting.start - position) / speed);
    if (left <= 0) counting = null;
    count.hidden = left <= 0 || !player.playing;
    const text = String(Math.min(COUNTDOWN, left));
    if (count.textContent !== text) count.textContent = text;
  }

  const stopFrames = everyFrame(() => {
    const position = player.heard();
    if (choir) highway.drawAll(position, choir.voices(player.playing));
    else highway.draw(position, trace, player.playing ? live : null);
    countDown(position);
    lyrics(position);
    seek.value = Math.max(0, position);
    time.textContent = `${clock(position)} / ${clock(analysis.duration)}`;
    lookTip.hidden = !canLookBack();
    canvas.classList.toggle("look", !lookTip.hidden);
    if (hasSheet && !sheetBox.hidden && scorer) followSheet(position);
    if (!scorer || !player.playing) return;

    // Leave out the note being sung now, or the score would dip on every new note.
    const current = scorer.notes[scorer.nearest(position - 0.3)];
    const soFar = scorer.summary(from, current?.start);
    scoreText.textContent = soFar.count ? `${soFar.score}%` : "–";
    board?.update(from, current?.start);

    if (loop && position > loop.end + 0.5) {
      showPartScore(loop);
      restart(loop.start - RUN_UP * speed, { full: false, part: loop });
    } else if (position >= analysis.duration) {
      player.pause();
      ended = true;
      playButton.textContent = "▶  Sing again";
      if (settings.karaoke) unseen = true;
      else results();
    }
  });

  function followSheet(position) {
    const { notes } = scorer;
    let i = scorer.nearest(position);
    if (i > 0 && position < notes[i].start) i -= 1;
    const [here, next] = [notes[i], notes[i + 1]];
    const near = position > here.start - 1 && position < (next ? Math.min(next.start, here.end + 2) : here.end + 0.5);
    const share = next ? Math.max(0, Math.min(1, (position - here.start) / (next.start - here.start))) : 0;
    sheetView.follow(near ? here.id : null, next?.id, share);
    if (!(player.playing || canLookBack()) || !mic || settings.hide_singing) return;
    while (marked < notes.length && (ended || notes[marked].end < position - 0.3)) {
      if (notes[marked].start >= from) sheetView.mark(notes[marked].id, scorer.noteScore(marked) >= 0.5);
      marked += 1;
    }
  }

  async function results() {
    unseen = false;
    const total = scorer.summary(from);
    if (total.sung < 3) {
      if (mic) toast("I didn't hear any singing. Check your microphone in Settings.");
      return;
    }
    scoreText.textContent = `${total.score}%`;
    const covered = parts.filter((part) => part.start >= from);
    covered.forEach(showPartScore);
    if (choir) return groupResults(total, covered);
    if (whole) {
      const entry = {
        song_id: song.id,
        score: total.score,
        shift,
        speed,
        difficulty: settings.difficulty,
      };
      try {
        state.history = await api("history", "POST", entry);
      } catch (error) {
        toast(error.message);
      }
    }
    if (closed) return;
    const hardest = covered
      .map((part) => ({ part, ...partSummary(part) }))
      .filter((p) => p.count >= 2)
      .sort((a, b) => a.score - b.score)[0];
    let lean = "You're centered on the notes, not leaning high or low.";
    if (total.drift > 0.15) lean = "You lean a little high. Try singing more softly.";
    if (total.drift < -0.15)
      lean = "You lean a little low. Imagine each note slightly higher, and keep the air moving.";
    const heading =
      total.score >= 80 ? "Beautifully done" : total.score >= 55 ? "Nice singing" : "Good start";
    dialog((close) => {
      const practiceHardest = () => {
        close();
        practice(hardest.part);
      };
      return [
        h("h2", heading),
        h("p.big-score", `${total.score}%`),
        h("p", `You hit ${total.hit} of ${total.count} notes. ${lean}`),
        whole ? "" : h("p.quiet", "This score isn't saved, because you skipped around or changed the key or speed partway."),
        h(
          ".row.end",
          button("Close", () => close()),
          compareButton(close),
          hardest?.score < 85 ? button("Practice the hardest line", practiceHardest, "primary") : null,
        ),
      ];
    });
  }

  /** After singing with the notes hidden: show them, next to what was sung. */
  const compareButton = (close) =>
    settings.hide_notes &&
    button("Compare with the notes", () => {
      close();
      for (const label of [hideSinging, hideNotes]) if (label.control.checked) label.control.click();
    });

  async function groupResults(total, covered) {
    board.update(from);
    const entry = { song_id: song.id, shift, speed, difficulty: settings.difficulty };
    const saved = whole ? await saveScores(choir, from, entry) : [];
    if (closed) return;
    const hardest = covered
      .map((part) => ({ part, ...partSummary(part) }))
      .filter((p) => p.count >= 2)
      .sort((a, b) => a.score - b.score)[0];
    const shares = choir.singers.some((s) => s.shares);
    let note = "";
    if (!whole) note = "These scores aren't saved, because you skipped around or changed the key or speed partway.";
    else if (shares)
      note = `Scores from a shared microphone are estimates, so they aren't saved.${saved.length ? ` Saved for ${saved.map((s) => s.name).join(" and ")}.` : ""}`;
    dialog((close) => [
      h("h2", total.score >= 80 ? "Beautifully done" : total.score >= 55 ? "Nice singing" : "Good start"),
      h("ul.choir", choir.singers.map((singer) => {
        const { score, hit, count: all, sung } = singer.scorer.summary(from);
        const heard = sung >= 3;
        const row = h("li", h("span.grow", h("strong", singer.name), h("span.quiet", heard ? `${hit} of ${all} notes` : "Not heard")), h("strong.score", heard ? `${score}%` : "–"));
        row.style.setProperty("--singer", singer.color);
        return row;
      })),
      h("p", `Together: ${total.score}%`),
      note ? h("p.quiet", note) : "",
      h(
        ".row.end",
        button("Close", () => close()),
        compareButton(close),
        hardest?.score < 85
          ? button("Practice the hardest line", () => {
              close();
              practice(hardest.part);
            }, "primary")
          : null,
      ),
    ]);
  }

  function groupAdvice() {
    const unknown = group.filter((p) => p.low === null).map((p) => p.name);
    const key = shift ? `Set to ${keyText(shift)}, which suits you all better.` : "In the original key.";
    return unknown.length ? `${key} Test ${unknown.join(" and ")}'s voice for a better match.` : key;
  }

  async function singers() {
    if (player.playing) toggle();
    if ((await chooseSingers()) && !closed) go(`sing/${song.id}`);
  }

  async function testDelay() {
    if (player.playing) toggle();
    mic?.close();
    mic = null;
    if ((await delayTest()) && !closed) delayTip.hidden = true;
  }

  async function sheetMusic() {
    if (player.playing) toggle();
    if ((await attachSheet(song)) && !closed) go(`sing/${song.id}`);
  }

  async function edit() {
    if (player.playing) toggle();
    const text = (value, extra) => h("input", { type: "text", value, maxLength: 200, dir: "auto", ...extra });
    const title = text(song.title);
    const artist = text(song.artist);
    const album = text(song.details?.album ?? "");
    const year = text(song.details?.year ?? "", { maxLength: 20 });
    const genre = text(song.details?.genre ?? "", { maxLength: 100 });
    const partPick = written && h("select", written.parts.map((name, i) =>
      h("option", { value: i, selected: i === written.part }, name)));
    const tempo = song.sheet && h("input", { type: "number", min: 30, max: 300, value: song.sheet.bpm });
    const words = lines.map((line) => text(line.text, { ariaLabel: `Line at ${clock(line.start)}` }));
    const again = song.sheet
      ? null
      : h("input", { type: "checkbox", checked: false });
    const changes = await dialog((close) => {
      const save = () =>
        close({
          again: again?.checked,
          title: title.value.trim() || song.title,
          artist: artist.value.trim(),
          album: album.value.trim(),
          year: year.value.trim(),
          genre: genre.value.trim(),
          ...(song.sheet
            ? { bpm: Math.min(300, Math.max(30, Math.round(Number(tempo.value)) || song.sheet.bpm)) }
            : {}),
          ...(written ? { part: Number(partPick.value) } : {}),
          ...(lines.length ? { lyrics: words.map((w) => w.value) } : {}),
        });
      return [
        h("h2", "Edit song"),
        h("label.field", "Title", title),
        h("label.field", "Artist", artist),
        h(".fields", h("label.field", "Album", album), h("label.field", "Year", year), h("label.field", "Genre", genre)),
        written
          ? h(
              ".fields",
              written.parts.length > 1 ? h("label.field", "Part to sing", partPick) : "",
              tempo ? h("label.field", "Beats per minute", tempo) : "",
            )
          : "",
        again
          ? h("label.check", again, "Find the lyrics again, using this title and artist")
          : "",
        lines.length ? h("p.quiet", song.sheet ? "Fix any lyrics here. Clear a line to remove it. Changing the part or tempo starts the lyrics over from the sheet." : "Fix any lyrics here. Clear a line to remove it.") : "",
        h(".lyric-edit", words),
        h(".row.end", button("Cancel", () => close()), button("Save", save, "primary")),
      ];
    });
    if (!changes || closed) return;
    try {
      const { again: redo, ...fields } = changes;
      if (redo) delete fields.lyrics;
      await api(`songs/${song.id}`, "PATCH", fields);
      if (redo) {
        await api(`songs/${song.id}/redo?job=lyrics`, "POST");
        toast("Finding the lyrics again. This takes about half a minute.");
        return go("songs");
      }
      if (!closed) go(`sing/${song.id}`);
    } catch (error) {
      toast(error.message);
    }
  }

  // Space plays and pauses, unless it would press something else.
  const onKey = (event) => {
    if (event.code !== "Space" || document.querySelector("dialog")) return;
    if (/^(SELECT|BUTTON|A)$/.test(event.target.tagName)) return;
    event.preventDefault();
    toggle();
  };
  document.addEventListener("keydown", onKey);
  // On a phone, leaving the app stops the song.
  const onHide = () => {
    if (local && document.hidden && player.playing) toggle();
  };
  document.addEventListener("visibilitychange", onHide);
  setLoop(null);
  showOptions();
  if (hasSheet) setSheet(showSheet);
  setSound(shift, speed);

  return () => {
    closed = true;
    stopFrames();
    page.classList.remove("karaoke", "hide-singing", "hide-notes");
    document.removeEventListener("keydown", onKey);
    document.removeEventListener("visibilitychange", onHide);
    mic?.close();
    player.close();
    highway.close();
    sheetView?.close();
  };
}
