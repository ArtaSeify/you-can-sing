// Shows real sheet music and follows along on it.

/** Turn the server's drawing into an element, leaving out anything that could run code. */
function parse(text) {
  const svg = new DOMParser().parseFromString(text, "image/svg+xml").documentElement;
  if (svg.nodeName !== "svg") throw new Error("The sheet music couldn't be shown.");
  svg.querySelectorAll("script, foreignObject, a, image").forEach((e) => e.remove());
  for (const element of [svg, ...svg.querySelectorAll("*")])
    for (const { name } of [...element.attributes])
      if (/^on/i.test(name)) element.removeAttribute(name);
  return document.adoptNode(svg);
}

export class SheetView {
  /** onPick(id) is called when a note is clicked. */
  constructor(box, songId, onPick) {
    this.box = box;
    this.songId = songId;
    this.ticket = 0;
    this.cursor = document.createElement("div");
    this.cursor.className = "playhead";
    this.notes = new Map();
    box.addEventListener("click", (event) => {
      const note = event.target.closest?.("g.note[id]");
      if (note) onPick(note.id);
    });
    this.observer = new ResizeObserver(() => this.places.clear());
    this.places = new Map();
    this.observer.observe(box);
  }

  /** Draw the sheet in a key. */
  async load(shift) {
    if (shift === this.shift) return;
    this.shift = shift;
    const mine = ++this.ticket;
    const response = await fetch(`api/songs/${this.songId}/sheet?shift=${shift}`);
    if (!response.ok) throw new Error("The sheet music couldn't be drawn.");
    const svg = parse(await response.text());
    if (mine !== this.ticket) return;
    this.box.replaceChildren(svg, this.cursor);
    this.notes = new Map([...svg.querySelectorAll("g.note[id]")].map((n) => [n.id, n]));
    this.places.clear();
    this.now = null;
  }

  /** Where a note is on the page: its middle, and the line of music it belongs to. */
  place(id) {
    if (!this.places.has(id)) {
      const note = this.notes.get(id);
      const head = (note?.querySelector(".notehead") ?? note)?.getBoundingClientRect();
      if (!head?.width) return null; // hidden or missing
      const line = (note.closest("g.staff") ?? note).getBoundingClientRect();
      const outer = this.box.getBoundingClientRect();
      const down = this.box.scrollTop - outer.top;
      this.places.set(id, {
        x: head.left + head.width / 2 - outer.left,
        top: line.top + down - 6,
        height: line.height + 12,
      });
    }
    return this.places.get(id);
  }

  /** Move the playhead: `share` of the way from one note to the next. */
  follow(id, nextId, share) {
    if (id !== this.now) {
      this.notes.get(this.now)?.classList.remove("now");
      this.now = id;
      this.notes.get(id)?.classList.add("now");
    }
    const here = id && this.place(id);
    this.cursor.hidden = !here;
    if (!here) return;
    const next = nextId && this.place(nextId);
    const sameLine = next && Math.abs(next.top - here.top) < here.height && next.x > here.x;
    const x = here.x + (sameLine ? (next.x - here.x) * share : 0);
    this.cursor.style.transform = `translate(${x}px, ${here.top}px)`;
    this.cursor.style.height = `${here.height}px`;
    if (here.top === this.line) return;
    this.line = here.top;
    this.box.scrollTo({ top: here.top - this.box.clientHeight * 0.25, behavior: "smooth" });
  }

  /** Colour a finished note by whether it was hit. */
  mark(id, hit) {
    const note = this.notes.get(id);
    note?.classList.toggle("hit", hit);
    note?.classList.toggle("missed", !hit);
  }

  clear() {
    for (const note of this.notes.values()) note.classList.remove("hit", "missed");
  }

  close() {
    this.observer.disconnect();
  }
}
