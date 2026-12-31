// Free sheet music that can be added with one click.

import { fitTag } from "./songs.js";
import { api, button, h, state, toast } from "./ui.js";

const KINDS = {
  popular: "Popular songs up to 1930, folk songs, hymns, and carols. Each has the tune and chords, and nearly all have lyrics.",
  classical: "Art songs by Schubert, Schumann, Fauré, and many others, with full piano parts. Most are in German or French. These download when you add them.",
};

export function library(page, go) {
  let kind = "popular";
  let closed = false;
  let request = 0;
  let timer;
  const query = h("input.search", {
    type: "search",
    placeholder: "Search by title, writer, or year",
    ariaLabel: "Search free songs",
    oninput: () => {
      clearTimeout(timer);
      timer = setTimeout(load, 200);
    },
  });
  const fits = h("input", { type: "checkbox", onchange: load });
  const fitChoice = h("label.check", fits, "Only songs I can reach");
  const tabs = h(".tabs", { role: "group", ariaLabel: "Kind of song" });
  const about = h("p.quiet");
  const count = h("p.quiet", { role: "status" });
  const list = h(".list");
  for (const [value, label] of [["popular", "Popular & traditional"], ["classical", "Classical"]]) {
    const choose = () => {
      kind = value;
      load();
    };
    const tab = h("button.tab", { type: "button", onclick: choose }, label);
    tab.dataset.value = value;
    tabs.append(tab);
  }

  function row(song) {
    const add = button(song.added ? "Sing" : "Add", async () => {
      add.disabled = true;
      add.textContent = "Adding…";
      try {
        if (!song.added) await api(`library/${song.id}`, "POST");
        song.added = true;
        if (!closed) add.textContent = "Sing";
        add.onclick = () => go(`sing/${song.id}`);
      } catch (error) {
        toast(error.message);
        add.textContent = "Add";
      }
      add.disabled = false;
    }, "small");
    if (song.added) add.onclick = () => go(`sing/${song.id}`);
    return h(
      ".song.waiting",
      h("span.grow", h("strong", song.title), h("span", [song.artist, song.year].filter(Boolean).join("  ·  "))),
      song.lyrics === false ? h("span.quiet", "No lyrics") : null,
      fitTag(song.fit),
      add,
    );
  }

  async function load() {
    const mine = ++request;
    for (const tab of tabs.children) tab.setAttribute("aria-pressed", tab.dataset.value === kind);
    about.textContent = KINDS[kind];
    fitChoice.hidden = kind !== "popular" || state.profile.low === null;
    const params = new URLSearchParams({ q: query.value, kind, fits: !fitChoice.hidden && fits.checked });
    try {
      const { total, songs } = await api(`library?${params}`);
      if (closed || mine !== request) return;
      count.textContent =
        total > songs.length ? `${total} songs. Showing the first ${songs.length}; search to narrow it down.` : `${total} ${total === 1 ? "song" : "songs"}`;
      list.replaceChildren(...songs.map(row));
    } catch (error) {
      if (!closed) toast(error.message);
    }
  }

  page.append(
    h("a.back", { href: "#songs" }, "← Songs"),
    h("h1", "Free songs"),
    h(".row", tabs, fitChoice),
    query,
    about,
    count,
    list,
  );
  load();
  return () => {
    closed = true;
    clearTimeout(timer);
  };
}
