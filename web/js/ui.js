// Tiny helpers for building pages and talking to the local server.

/** On Android, the part that stands in for the local server. On the PC, null. */
export const local = window.Phone ? await import("./phone.js") : null;

/** h("p.note", {onclick}, "text", child) makes an element. Text is never parsed as HTML. */
export function h(tag, ...children) {
  const [name, ...classes] = tag.split(".");
  const element = document.createElement(name || "div");
  if (classes.length) element.className = classes.join(" ");
  const first = children[0];
  if (first && typeof first === "object" && !(first instanceof Node) && !Array.isArray(first)) {
    children.shift();
    for (const [key, value] of Object.entries(first)) {
      if (value == null) continue;
      if (key in element) element[key] = value;
      else if (value !== false) element.setAttribute(key, value === true ? "" : value);
    }
  }
  element.append(...children.flat(3).filter((c) => c != null && c !== false));
  return element;
}

export const button = (label, onclick, kind = "") =>
  h(`button.button${kind && "." + kind}`, { type: "button", onclick }, label);

export async function api(path, method = "GET", body) {
  if (local) return local.api(path, method, body);
  const form = body instanceof FormData;
  const response = await fetch(`api/${path}`, {
    method,
    headers: body && !form ? { "Content-Type": "application/json" } : {},
    body: body && !form ? JSON.stringify(body) : body,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(typeof detail === "string" ? detail : "Something went wrong. Try again.");
  }
  return data;
}

/** Saved things the whole interface needs: profile, settings, lessons, history. */
export const state = {};
export const loadState = async () => Object.assign(state, await api("state"));

export async function saveSettings(changes) {
  Object.assign(state.settings, changes);
  await api("settings", "PUT", changes);
}

let toastTimer;
export function toast(message) {
  const box = document.getElementById("toast");
  box.textContent = message;
  box.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove("show"), 6000);
}

/** A modal box. build(close) returns its content; the promise gives what close() got. */
export function dialog(build) {
  return new Promise((resolve) => {
    const box = h("dialog.dialog");
    box.addEventListener("close", () => {
      box.remove();
      resolve(box.result);
    });
    const close = (result) => {
      box.result = result;
      box.close();
    };
    box.append(...[build(close)].flat());
    document.body.append(box);
    box.showModal();
  });
}

export const confirmBox = (title, text, action) =>
  dialog((close) => [
    h("h2", title),
    h("p", text),
    h(".row.end", button("Cancel", () => close(false)), button(action, () => close(true), "danger")),
  ]);

/** Run fn every frame until the returned function is called. */
export function everyFrame(fn) {
  let id = requestAnimationFrame(function next() {
    id = requestAnimationFrame(next);
    fn();
  });
  return () => cancelAnimationFrame(id);
}
