// Named sets of sound delays, shared by every singer on this computer or phone.

import { ownDelays, soundProfile } from "./audio.js";
import { button, dialog, h, saveSettings, state, toast } from "./ui.js";

const MOST = 30;
const all = () => state.settings.sound_profiles ?? [];

/** A list to pick a profile from. changed() is called after picking. */
export function profilePick(changed) {
  const pick = h("select", {
    ariaLabel: "Sound profile",
    onchange: () => {
      saveSettings({ sound_profile: pick.value }).catch((error) => toast(error.message));
      changed?.();
    },
  });
  pick.update = () => {
    pick.replaceChildren(
      h("option", { value: "" }, "Automatic"),
      ...all().map((p) => h("option", { value: p.id }, p.name)),
    );
    pick.value = soundProfile()?.id ?? "";
  };
  pick.update();
  return pick;
}

function askName(title, value, action) {
  return dialog((close) => {
    const name = h("input", { type: "text", value, maxLength: 40, placeholder: "Such as Bluetooth headphones" });
    const problem = h("p.status", { ariaLive: "polite" });
    const done = () => {
      const text = name.value.trim();
      if (!text) problem.textContent = "Give it a name.";
      else if (text !== value && all().some((p) => p.name.toLowerCase() === text.toLowerCase())) problem.textContent = "There's already one with that name.";
      else close(text);
    };
    name.addEventListener("keydown", (event) => event.key === "Enter" && done());
    return [
      h("h2", title),
      h("label.field", "Name", name),
      problem,
      h(".row.end", button("Cancel", () => close()), button(action, done, "primary")),
    ];
  });
}

/** Pick, make, rename, and delete profiles. changed() is called when the delays in use may be different. */
export function profileRow(changed) {
  const refresh = () => {
    pick.update();
    rename.hidden = remove.hidden = !soundProfile();
    add.disabled = all().length >= MOST;
    changed();
  };
  const store = async (changes) => {
    try {
      await saveSettings(changes);
    } catch (error) {
      toast(error.message);
    }
    refresh();
  };
  const pick = profilePick(() => refresh());
  const add = button("New profile", async () => {
    const name = await askName("New sound profile", "", "Create");
    if (!name) return;
    const { total, output } = ownDelays(); // start from what's in use now
    const id = Array.from(crypto.getRandomValues(new Uint8Array(6)), (b) => b.toString(16).padStart(2, "0")).join("");
    await store({ sound_profiles: [...all(), { id, name, total, output }], sound_profile: id });
  }, "small");
  const rename = button("Rename", async () => {
    const preset = soundProfile();
    const name = await askName("Rename sound profile", preset.name, "Save");
    if (name) await store({ sound_profiles: all().map((p) => (p.id === preset.id ? { ...p, name } : p)) });
  }, "small");
  const remove = button("Delete", async () => {
    const preset = soundProfile();
    const sure = await dialog((close) => [
      h("h2", `Delete “${preset.name}”?`),
      h("p", "It disappears for every singer. Delays saved for your headphones stay."),
      h(".row.end", button("Cancel", () => close()), button("Delete", () => close(true), "primary")),
    ]);
    if (sure) await store({ sound_profiles: all().filter((p) => p.id !== preset.id), sound_profile: "" });
  }, "small");
  rename.hidden = remove.hidden = !soundProfile();
  add.disabled = all().length >= MOST;
  return h(".row.bottom", h("label.field.grow", "Sound profile", pick), add, rename, remove);
}
