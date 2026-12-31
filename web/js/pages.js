// Home, lessons, voice, and settings pages.

import { Mic, audioContext, delayChanges, deviceName, micProblem, ownDelays, refreshDevices, soundProfile, tone } from "./audio.js";
import { delayTest } from "./delay.js";
import { allOutputs, arrange, beat, extraOutputs, offsetOf, offsetsWith } from "./outputs.js";
import { exerciseCard } from "./exercises.js";
import { LESSONS } from "./lessons.js";
import { pcPanel, phonePanel } from "./link.js";
import { noteName, voiceLabel } from "./music.js";
import { rangeWarning } from "./people.js";
import { keyboard } from "./range-test.js";
import { keyText, songRow } from "./songs.js";
import { profileRow } from "./sound-profiles.js";
import { updatePanel } from "./updates.js";
import { api, button, h, local, saveSettings, state, toast } from "./ui.js";

const nextLesson = () => LESSONS.find((l) => !state.lessons[l.id]);

function hero(title, text, ...actions) {
  return h("section.hero", h("h1", title), h("p", text), h(".row", actions));
}

export function home(page, go) {
  const tested = state.profile.low !== null;
  const next = nextLesson();
  const done = LESSONS.filter((l) => state.lessons[l.id]).length;

  let first;
  if (!tested) {
    first = hero(
      "Learn to sing, one note at a time",
      "Start with a one-minute voice test. The app finds the notes that suit you, then picks songs and keys to match. Put on headphones so it hears only you.",
      button("Test my voice", () => go("test"), "primary"),
      button("Skip to lessons", () => go("lessons")),
    );
  } else if (next) {
    first = hero(
      next.title,
      `Your next lesson. ${next.summary} It takes about ${next.minutes} minutes.`,
      button(done ? "Continue lessons" : "Start your first lesson", () => go(`lesson/${next.id}`), "primary"),
    );
  } else {
    first = hero(
      "What will you sing today?",
      "You've finished every lesson. Keep them as warm-ups and spend your time on songs.",
      button("Pick a song", () => go("songs"), "primary"),
    );
  }

  const picks = h(".list");
  page.append(
    first,
    h("section", h("h2", tested ? "Good songs for you" : "Easy songs to start with"), picks),
  );

  api("songs")
    .then((all) => {
      const order = { great: 0, ok: 1, hard: 2 };
      const rank = (s) => order[s.fit?.verdict] ?? 0;
      const ready = all.filter((s) => s.status.state === "ready" && !s.scale);
      ready.sort((a, b) => rank(a) - rank(b) || (a.level ?? 9) - (b.level ?? 9));
      picks.append(...ready.slice(0, 4).map((s) => songRow(s)));
      if (!ready.length)
        picks.append(h("p.quiet", h("a", { href: "#settings" }, "Connect to your PC"), " to get songs onto this phone."));
    })
    .catch((error) => toast(error.message));
}

export function lessons(page) {
  const next = nextLesson();
  const row = (lesson, i) => {
    const done = state.lessons[lesson.id];
    return h(
      "li",
      h(
        lesson === next ? "a.lesson-row.next" : "a.lesson-row",
        { href: `#lesson/${lesson.id}` },
        h("span.number", done ? "✓" : String(i + 1)),
        h("span.grow", h("strong", lesson.title), h("span", lesson.summary)),
        h("span.quiet", done ? "Finished" : `${lesson.minutes} min`),
      ),
    );
  };
  page.append(
    h("h1", "Lessons"),
    h("p.lead", "Ten short lessons, from your first sound to a whole song. Go in order, or jump to what you need."),
    h("ol.lessons", LESSONS.map(row)),
  );
}

export function lesson(page, go, id) {
  const index = LESSONS.findIndex((l) => l.id === id);
  const current = LESSONS[index];
  if (!current) return void go("lessons");
  const following = LESSONS[index + 1];

  async function complete() {
    try {
      state.lessons = await api(`lessons/${current.id}`, "POST");
      go(following ? `lesson/${following.id}` : "songs");
    } catch (error) {
      toast(error.message);
    }
  }

  page.append(
    h("a.back", { href: "#lessons" }, "← All lessons"),
    h("h1", current.title),
    h("p.lead", current.summary),
  );
  if (state.profile.low === null && index > 1) {
    page.append(
      h("p.tip", "These exercises suit you better after the ", h("a", { href: "#test" }, "voice test"),
        ", because they'll use notes from your own range."),
    );
  }
  for (const part of current.parts) {
    page.append(
      Array.isArray(part)
        ? h("section.reading", h("h2", part[0]), h("p", part[1]))
        : exerciseCard(part),
    );
  }
  const label = following ? "Finish and go to the next lesson" : "Finish and pick a song";
  page.append(h(".row", button(label, complete, "primary")));
}

export function voice(page, go) {
  const { low, high, tested_at: when } = state.profile;
  if (low === null) {
    page.append(
      h("h1", "My voice"),
      h("p.lead", "You haven't tested your voice yet. It takes about a minute."),
      h(".row", button("Test my voice", () => go("test"), "primary")),
    );
    return;
  }
  const play = (midi) => () => tone(midi, audioContext().currentTime, 1.2);
  const tested = new Date(when * 1000).toLocaleDateString();
  const table = h(".list");
  page.append(
    h("h1", "My voice"),
    rangeWarning() ?? "",
    h(
      "section.panel.range",
      h(".big-note", voiceLabel({ low, high })),
      h("p", `${noteName(low)} – ${noteName(high)}, ${Math.round(high - low)} semitones. Tested ${tested}.`),
      h("p.quiet", "The voice type is the usual choir part closest to the middle of your range. It's a rough guide, and can change as your range grows."),
      keyboard(Math.round(low), Math.round(high)).strip,
      h(
        ".row",
        button("Test again", () => go("test"), "primary"),
        button("Hear my lowest", play(low)),
        button("Hear my highest", play(high)),
      ),
    ),
    h("h2", "Recent songs"),
    table,
  );
  if (!state.history.length) {
    table.append(h("p.quiet", "Your scores show up here after you sing a whole song."));
    return;
  }
  api("songs")
    .then((all) => {
      const titles = Object.fromEntries(all.map((s) => [s.id, s.title]));
      const row = (r) => {
        const how = [keyText(r.shift), r.difficulty];
        if (r.speed < 1) how.push(`${Math.round(r.speed * 100)}% speed`);
        return h(
          ".result-row",
          h("strong.grow", titles[r.song_id] ?? "Removed song"),
          h("span.quiet", how.join(", ")),
          h("span.quiet", new Date(r.at * 1000).toLocaleDateString()),
          h("strong", `${r.score}%`),
        );
      };
      table.append(...state.history.slice(-15).reverse().map(row));
    })
    .catch((error) => toast(error.message));
}

export function settings(page, go) {
  let mic = null;
  let closed = false;
  const save = (changes) => saveSettings(changes).catch((error) => toast(error.message));

  // --- Microphone
  const picker = h("select", { onchange: () => save({ mic_id: picker.value }).then(listen) });
  const bar = h(".level-fill");
  const heard = h("span.quiet", "Starting your microphone…");

  async function listen() {
    mic?.close();
    mic = null;
    try {
      const opened = await Mic.open(state.settings.mic_id, (frame) => {
        const loudness = 100 + 28 * Math.log10(frame.level + 1e-5);
        bar.style.width = `${Math.min(100, Math.max(0, loudness))}%`;
        heard.textContent =
          frame.midi === null ? "Sing something to check it" : `Hearing ${noteName(frame.midi)}`;
      });
      if (closed) return opened.close();
      mic = opened;
      showDelay();
      showOutputs();
      const devices = await navigator.mediaDevices.enumerateDevices();
      const inputs = devices.filter(
        (d) => d.kind === "audioinput" && !["default", "communications"].includes(d.deviceId),
      );
      picker.replaceChildren(
        h("option", { value: "" }, local ? "Chosen by your phone" : "Windows default"),
        ...inputs.map((d) => h("option", { value: d.deviceId }, d.label)),
      );
      const chosen = state.settings.mic_id;
      picker.value = inputs.some((d) => d.deviceId === chosen) ? chosen : "";
    } catch (error) {
      heard.textContent = micProblem(error);
    }
  }

  // --- Sound delay
  const slider = (key, label) => {
    const value = h("span.value");
    const input = h("input", {
      type: "range",
      min: 0,
      max: 600,
      step: 5,
      ariaLabel: label,
      oninput: () => (value.textContent = `${input.value} ms`),
      onchange: () => {
        const { total, output } = { ...ownDelays(), [key]: Number(input.value) };
        save(delayChanges(total, output)).then(showDelay);
      },
    });
    return { input, value, row: h(".row", h("span.delay-name", label), input, value) };
  };
  const singing = slider("total", "Your singing");
  const picture = slider("output", "The picture");
  const device = h("p.quiet");
  function showDelay() {
    const now = ownDelays();
    for (const [part, ms] of [[singing, now.total], [picture, now.output]]) {
      part.input.value = ms;
      part.value.textContent = `${ms} ms`;
    }
    const preset = soundProfile();
    device.textContent = preset
      ? `Using “${preset.name}”, for every singer. The test and the sliders change this profile.`
      : now.measured
      ? `Saved for ${deviceName()}.`
      : "Not measured for these headphones yet, so this is a guess.";
  }
  async function measureDelay() {
    mic?.close();
    mic = null;
    await delayTest();
    if (closed) return;
    showDelay();
    listen();
  }

  // --- Outputs
  const speaker = h("select", {
    onchange: async () => {
      await save({ output_id: speaker.value });
      audioContext();
      await refreshDevices().catch((error) => toast(error.message));
      if (closed) return;
      showDelay();
      showOutputs();
    },
  });
  function showSpeaker() {
    const id = state.settings.output_id;
    const found = allOutputs();
    speaker.replaceChildren(
      h("option", { value: "" }, "Windows default"),
      ...found.map((o) => h("option", { value: o.id }, o.name)),
      ...(id && !found.some((o) => o.id === id) ? [h("option", { value: id }, "Not connected (using Windows default)")] : []),
    );
    speaker.value = id;
  }
  const outputs = h(".outputs");
  const beatButton = button("Play a beat", () => {
    if (stopBeat) return hushBeat();
    stopBeat = beat(audioContext());
    beatButton.textContent = "Stop the beat";
  }, "small");
  let stopBeat = null;
  function hushBeat() {
    stopBeat?.();
    stopBeat = null;
    beatButton.textContent = "Play a beat";
  }
  function showOutputs() {
    showSpeaker();
    const found = extraOutputs();
    const chosen = state.settings.extra_outputs ?? [];
    const rows = found.map(({ id, name }) => {
      const box = h("input", {
        type: "checkbox",
        checked: chosen.includes(id),
        onchange: async () => {
          const others = (state.settings.extra_outputs ?? []).filter((x) => x !== id);
          await save({ extra_outputs: box.checked ? [...others, id] : others });
          audioContext();
          arrange();
          showOutputs();
        },
      });
      const parts = [h("label.check", box, name)];
      if (box.checked) {
        const value = h("span.value", `${offsetOf(name)} ms`);
        const input = h("input", {
          type: "range",
          min: -500,
          max: 500,
          step: 5,
          ariaLabel: `Timing of ${name}`,
          oninput: () => {
            value.textContent = `${input.value} ms`;
            state.settings.output_offsets = offsetsWith(name, Number(input.value));
            arrange();
          },
          onchange: () => save({ output_offsets: offsetsWith(name, Number(input.value)) }),
        });
        input.value = offsetOf(name);
        parts.push(h(".row", h("span.delay-name", "Timing"), input, value));
      }
      return h("div", parts);
    });
    const any = found.some((o) => chosen.includes(o.id));
    if (!any) hushBeat();
    outputs.replaceChildren(
      ...(rows.length ? rows : [h("p.quiet", "No other outputs were found. Connect one and it appears here.")]),
      ...(any
        ? [
            h(".row", beatButton),
            h("p.quiet", "To line them up, play the beat and listen to both. If the ticked output comes too early, move its slider right. If it's too late, move it left."),
            h("p.quiet", "Your microphone can hear speakers and may score the song's singer as you. Keep them quiet, or away from the microphone."),
          ]
        : []),
    );
  }
  const devicesChanged = () => setTimeout(() => closed || showOutputs(), 500);
  navigator.mediaDevices?.addEventListener("devicechange", devicesChanged);

  const lookUp = h("input", {
    type: "checkbox",
    checked: state.settings.find_lyrics,
    onchange: () => save({ find_lyrics: lookUp.checked }),
  });

  // --- Difficulty
  const level = ([value, label, text]) =>
    h(
      "label.choice",
      h("input", {
        type: "radio",
        name: "difficulty",
        value,
        checked: state.settings.difficulty === value,
        onchange: () => save({ difficulty: value }),
      }),
      h("span", h("strong", label), h("span", text)),
    );

  page.append(...[
    h("h1", "Settings"),
    local ? pcPanel(go) : null,
    h(
      "section.panel",
      h("h2", "Microphone"),
      h("p", "Wear headphones when you sing along. Otherwise the microphone also hears the singer and scores them instead of you."),
      h("label.field", "Use this microphone", picker),
      h(".level", bar),
      heard,
    ),
    local ? null : h(
      "section.panel",
      h("h2", "Sound output"),
      h("label.field", "Play through", speaker),
      h("p.quiet", "Every singer uses this. If it's unplugged, sound goes where Windows sends it until it's back."),
      h("h3", "Also play on"),
      h("p", "Tick others to play there too, such as speakers alongside your headphones."),
      outputs,
    ),
    h(
      "section.panel",
      h("h2", "Sound delay"),
      h("p", "Bluetooth headphones play sound a moment late, which makes good singing look off. The test takes about 20 seconds: tap along to a beat, then clap along."),
      profileRow(showDelay),
      h("p.quiet", "Automatic remembers a delay for each pair of headphones. Make a profile for a setup you want to switch to by name. Every singer can use it."),
      h(".row", button("Test the delay", measureDelay, "primary")),
      device,
      h("p.quiet", "Fine-tuning: if your line looks late, raise the first. If the notes scroll past before you hear them, raise the second."),
      singing.row,
      picture.row,
    ),
    local ? null : phonePanel(),
    local ? null : h(
      "section.panel",
      h("h2", "Lyrics"),
      h("label.check", lookUp, "Look up published lyrics for songs I add"),
      h("p.quiet", "Sends the song's title and artist to lrclib.net, a free lyrics database. They're only used when they match what's sung. Without this, the app writes down what it hears."),
    ),
    h(
      "section.panel",
      h("h2", "How close counts as in tune"),
      h(
        ".choices",
        [
          ["easy", "Easy", "Within one semitone"],
          ["normal", "Normal", "Within about half a semitone"],
          ["strict", "Strict", "Within about a third of a semitone"],
        ].map(level),
      ),
    ),
    updatePanel(),
  ].filter(Boolean));
  showDelay();
  showOutputs();
  listen();
  return () => {
    closed = true;
    hushBeat();
    navigator.mediaDevices?.removeEventListener("devicechange", devicesChanged);
    mic?.close();
  };
}
