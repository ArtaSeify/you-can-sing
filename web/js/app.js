// Starts the app and switches between pages. Page address: #songs, #sing/<id>, ...

import { voiceLabel } from "./music.js";
import { stopExercise } from "./exercises.js";
import { free } from "./free.js";
import { home, lesson, lessons, settings, voice } from "./pages.js";
import { library } from "./library.js";
import { people } from "./people.js";
import { openLink } from "./link.js";
import { rangeTest } from "./range-test.js";
import { sing } from "./sing.js";
import { scales, songs } from "./songs.js";
import { lookForUpdate } from "./updates.js";
import { h, loadState, local, state, toast } from "./ui.js";

const PAGES = { home, lessons, lesson, scales, songs, library, sing, free, voice, test: rangeTest, settings, people };
const LINKS = [
  ["home", "Home"],
  ["lessons", "Lessons"],
  ["scales", "Scales"],
  ["songs", "Songs"],
  ["free", local ? "Free" : "Free mode"],
  ["voice", "My voice"],
  ["settings", "Settings"],
];
const PARENT = { lesson: "lessons", sing: "songs", test: "voice", library: "songs" };

const page = document.getElementById("page");
const nav = document.getElementById("nav");
let leave = null;

const go = (where) => {
  if (location.hash === `#${where}`) show();
  else location.hash = where;
};

function show() {
  const [name, id] = location.hash.slice(1).split("/");
  const known = Object.hasOwn(PAGES, name) ? name : "home";
  leave?.();
  leave = null;
  stopExercise();
  document.querySelectorAll("dialog").forEach((box) => box.close());
  page.replaceChildren();
  page.className = known;
  page.scrollTop = 0;
  const parent = known === "sing" && id?.startsWith("scale-") ? "scales" : (PARENT[known] ?? known);
  for (const link of nav.querySelectorAll("a:not(.brand)")) {
    if (link.hash === `#${parent}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  window.Phone?.awake(["sing", "lesson", "test", "free"].includes(known));
  leave = PAGES[known](page, go, id) ?? null;
}

const person = h("a.person", { href: "#people", title: "Switch singer" });
/** Show who is singing at the bottom of the menu. */
function showPerson() {
  const singer = state.people.find((p) => p.id === state.current);
  const { name } = singer;
  person.replaceChildren(h("span.badge", [...name][0].toUpperCase()), h("span.grow", h("strong", name), h("span", voiceLabel(singer) || "Switch singer")));
}

nav.append(
  h("a.brand", { href: "#home" }, h("img", { src: "icon.svg", alt: "" }), "You Can Sing!"),
  ...LINKS.map(([name, label]) => h("a", { href: `#${name}` }, label)),
  person,
);
window.addEventListener("unhandledrejection", (event) =>
  toast(event.reason?.message ?? "Something went wrong."),
);
window.addEventListener("personchange", showPerson);
await loadState();
showPerson();
// With several singers, ask who it is before anything gets scored.
if (state.people.length > 1 && !location.hash) history.replaceState(null, "", "#people");
window.addEventListener("hashchange", show);
show();
lookForUpdate(nav).catch((error) => console.warn(error.message)); // no news is fine
window.phoneSays = toast; // Android, when an update can't be installed
if (local) {
  // Opened from the PC's connect page, or with songs shared from another app.
  window.phoneStarted = () => {
    const link = window.Phone.started();
    if (link) openLink(link, go);
  };
  window.phoneStarted();
}
