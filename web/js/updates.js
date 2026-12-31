// Finding and installing new versions of the app.

import { api, button, dialog, h, local, saveSettings, state, toast } from "./ui.js";

const size = (bytes) => (bytes < 1e6 ? "less than 1 MB" : `${Math.round(bytes / 1e6)} MB`);

/** Say how the last update went. It's only told once. */
function tellResult({ result }) {
  if (!result) return;
  toast(
    result.ok
      ? `Updated to version ${result.name}.`
      : `Version ${result.name} didn't work on this computer, so the app went back to the version you had. Nothing was lost.`,
  );
}

async function offer(found) {
  const { next } = found;
  const full = found.state === "full";
  const go = await dialog((close) => [
    h("h2", `Version ${next.name} is ready`),
    h("p", `You have version ${found.name}.`),
    next.notes ? h("p.notes", next.notes) : "",
    h(
      "p.quiet",
      full
        ? "This one is too big a change to update in place. Download the whole app again from its page, then copy your data folder into the new one."
        : local
          ? `Android will ask you to confirm. Your songs and scores stay. The download is ${size(next.size)}.`
          : `The app closes and opens again by itself, which takes about half a minute. Your songs and scores stay. The download is ${size(next.size)}.`,
    ),
    h(
      ".row.end",
      button("Later", () => close()),
      full
        ? h("a.button.primary", { href: next.page, target: "_blank", onclick: () => close() }, "Open the download page")
        : button(local ? "Update" : "Update and restart", () => close(true), "primary"),
    ),
  ]);
  if (!go) return;
  toast("Downloading the update…");
  try {
    await api("update", "POST");
    if (!local) toast("Restarting…");
  } catch (error) {
    toast(error.message);
  }
}

const canUpdate = (found) => ["available", "full"].includes(found.state);

/** On starting the app: put a button in the menu if there is a new version. */
export async function lookForUpdate(nav) {
  tellResult(await api("update"));
  if (!state.settings.check_updates) return;
  const found = await api("update?look=true");
  if (canUpdate(found)) nav.append(h("button.button.small.update-ready", { type: "button", onclick: () => offer(found) }, "Update available"));
}

/** The part of Settings about versions. */
export function updatePanel() {
  const text = h("p.quiet", "");
  const more = h(".row");
  const show = (found) => {
    text.textContent = {
      off: "Updates aren't set up for this copy yet.",
      current: "This is the newest version.",
      source: `Version ${found.next?.name} is out. This is the copy that updates are made from, so it isn't updated this way.`,
      available: `Version ${found.next?.name} is ready.`,
      full: `Version ${found.next?.name} is ready.`,
      problem: found.problem,
    }[found.state] ?? "";
    more.replaceChildren(
      ...(found.state === "off" ? [] : [button("Check for updates", check, "small")]),
      ...(canUpdate(found) ? [button("Update", () => offer(found), "small primary")] : []),
    );
  };
  const check = async () => {
    text.textContent = "Checking…";
    try {
      show(await api("update?look=true"));
    } catch (error) {
      text.textContent = error.message;
    }
  };
  const version = h("p", "");
  const auto = h("input", {
    type: "checkbox",
    checked: state.settings.check_updates,
    onchange: () => saveSettings({ check_updates: auto.checked }).catch((error) => toast(error.message)),
  });
  api("update").then((found) => {
    version.textContent = `You have version ${found.name}.`;
    show(found);
  }, (error) => (text.textContent = error.message));
  return h(
    "section.panel",
    h("h2", "Updates"),
    version,
    text,
    more,
    h("label.check", auto, "Look for updates when the app starts"),
  );
}
