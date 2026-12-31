// Singer profiles. Songs are shared; range, lessons, scores, and difficulty are personal.

import { noteName, voiceLabel } from "./music.js";
import { api, button, confirmBox, dialog, h, state, toast } from "./ui.js";

/** A note for ranges saved when the voice test could mistake electrical hum for singing. */
export function rangeWarning() {
  const { low, high } = state.profile;
  if (low === null || (low > 36 && high - low < 30)) return null;
  if (low > 36)
    return h(
      "p.tip",
      `Your saved range, ${noteName(low)} – ${noteName(high)}, is wider than nearly anyone can sing comfortably, so almost every song looks reachable. The voice test is now stricter. `,
      h("a", { href: "#test" }, "Test your voice again"),
      " to get honest song matches.",
    );
  return h(
    "p.tip",
    `Your saved lowest note, ${noteName(low)}, is deeper than almost anyone sings. The voice test used to mistake electrical hum for a low note, which makes nearly every song look reachable. `,
    h("a", { href: "#test" }, "Test your voice again"),
    " to fix it.",
  );
}

function use(saved) {
  Object.assign(state, saved);
  window.dispatchEvent(new Event("personchange"));
}

function askName(title, value = "") {
  return dialog((close) => {
    const input = h("input", { type: "text", value, maxLength: 40, placeholder: "Name" });
    const done = () => input.value.trim() && close(input.value.trim());
    input.addEventListener("keydown", (event) => event.key === "Enter" && done());
    return [
      h("h2", title),
      h("label.field", "Name", input),
      h(".row.end", button("Cancel", () => close()), button("Save", done, "primary")),
    ];
  });
}

export function people(page, go) {
  const run = (work) => work().catch((error) => toast(error.message));

  const add = () =>
    run(async () => {
      const name = await askName("Add a singer");
      if (!name) return;
      use(await api("people", "POST", { name }));
      go("test");
    });

  const card = (person) => {
    const choose = () =>
      run(async () => {
        if (person.id !== state.current) use(await api(`people/${person.id}/select`, "POST"));
        go("home");
      });
    const rename = () =>
      run(async () => {
        const name = await askName("Rename singer", person.name);
        if (!name) return;
        use(await api(`people/${person.id}`, "PATCH", { name }));
        go("people");
      });
    const remove = () =>
      run(async () => {
        const sure = await confirmBox(
          `Delete ${person.name}'s profile?`,
          "This permanently deletes their range, lesson progress, and scores. The songs stay.",
          "Delete profile",
        );
        if (!sure) return;
        use(await api(`people/${person.id}`, "DELETE"));
        go("people");
      });
    return h(
      "li.singer",
      h(
        "button.singer-pick",
        { type: "button", onclick: choose },
        h("span.badge", [...person.name][0].toUpperCase()),
        h(
          "span.grow",
          h("strong", person.name),
          h("span", person.low === null ? "Voice not tested yet" : `${voiceLabel(person)} · ${noteName(person.low)} – ${noteName(person.high)}`),
        ),
        person.id === state.current ? h("span.quiet", "Singing now") : null,
      ),
      button("Rename", rename, "small"),
      state.people.length > 1 ? button("Delete", remove, "small") : null,
    );
  };

  page.append(
    h("h1", "Who's singing?"),
    h("p.lead", "Everyone gets their own voice range, lessons, and scores. The songs are shared."),
    h("ul.singers", state.people.map(card)),
    h(".row", button("Add a singer", add, "primary")),
  );
}
