// Adding sheet music to a song that was made from a recording.

import { api, button, dialog, h, local } from "./ui.js";

/** Opens a dialog. Resolves to true if the song's sheet music changed. */
export function attachSheet(song) {
  return dialog((close) => {
    const status = h("p.status", { ariaLive: "polite" });
    const input = h("input", {
      type: "file",
      accept: ".mxl,.musicxml,.xml,.mid,.midi,.kar",
      hidden: true,
      onchange: () => {
        if (!input.files.length) return;
        const form = new FormData();
        form.append("file", input.files[0]);
        input.value = "";
        send(() => api(`songs/${song.id}/sheet`, "POST", form));
      },
    });
    const query = h("input.search", {
      type: "search",
      value: song.title,
      ariaLabel: "Search free sheet music",
      onchange: search,
    });
    const found = h(".list.short");
    const choose = button("Choose a file", local ? fromPhone : () => input.click(), "primary");

    async function send(work, message = "Lining the sheet up with the recording…") {
      status.textContent = message;
      box.inert = true;
      try {
        await work();
        close(true);
      } catch (error) {
        status.textContent = error.message;
        box.inert = false;
      }
    }

    async function fromPhone() {
      status.textContent = "";
      try {
        if (await local.sendSheet(song.id)) close(true);
      } catch (error) {
        status.textContent = error.message;
      }
    }

    async function search() {
      try {
        const params = (kind) => new URLSearchParams({ q: query.value, kind });
        const lists = await Promise.all(["popular", "classical"].map((k) => api(`library?${params(k)}`)));
        const songs = lists.flatMap((l) => l.songs).slice(0, 6);
        found.replaceChildren(
          ...(songs.length
            ? songs.map((s) =>
                h(
                  ".song.waiting",
                  h("span.grow", h("strong", s.title), h("span", [s.artist, s.year].filter(Boolean).join("  ·  "))),
                  button("Use this", () => send(() => api(`songs/${song.id}/sheet/${s.id}`, "POST")), "small"),
                ),
              )
            : [h("p.quiet", "Nothing in the free library matches.")]),
        );
      } catch (error) {
        status.textContent = error.message;
      }
    }

    const box = h(
      "div",
      h("p", "The app lines the sheet up with the recording, even in another key or tempo. You then see the written notes, syllables, and bar lines while you sing, and get scored on them."),
      h(".row", choose, h("span.quiet", "MusicXML (.mxl, .musicxml, .xml) or MIDI"), input),
      h("h3", "Or use one from the free library"),
      query,
      found,
    );
    search();
    return [
      h("h2", song.attached ? "Change the sheet music" : "Add sheet music"),
      box,
      status,
      h(
        ".row.end",
        song.attached
          ? button("Remove the sheet", () => send(() => api(`songs/${song.id}/sheet`, "DELETE"), "Removing…"))
          : null,
        button("Cancel", () => close(false)),
      ),
    ];
  });
}
