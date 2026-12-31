// Connecting a phone and a PC: the settings panel on each side.

import { api, button, confirmBox, dialog, h, local, toast } from "./ui.js";

/** On the PC: turn the phone link on, and show the code to scan. */
export function phonePanel() {
  let timer;
  let shown = "";
  const body = h("div.link");
  const toggle = h("input", { type: "checkbox", onchange: () => update(api("phone", "PUT", { on: toggle.checked })) });

  function draw(now) {
    toggle.checked = now.on;
    const key = JSON.stringify(now);
    if (key === shown) return;
    shown = key;
    body.replaceChildren();
    if (now.problem) body.append(h("p.error", now.problem));
    if (now.on && !now.problem) {
      const picture = document.adoptNode(new DOMParser().parseFromString(now.picture, "image/svg+xml").documentElement);
      picture.setAttribute("role", "img");
      picture.setAttribute("aria-label", "Code for your phone's camera");
      body.append(
        h(
          ".pairing",
          h(".qr", picture),
          h(
            "div",
            h(
              "ol.steps",
              h("li", "Put your Android phone on the same Wi-Fi as this PC."),
              h("li", "Point its camera at this code and open the link."),
              h("li", "Tap Download, install the app, then come back to that page and tap Connect."),
            ),
            h("p.quiet", "Or type these into the app's settings: address ", h("strong", now.address), ", code ", h("strong.code", now.code)),
            h("p.quiet", "If Windows asks about the firewall, allow the app, or your phone can't reach it."),
          ),
        ),
      );
    }
    if (now.phones.length)
      body.append(
        h("h3", "Connected phones"),
        ...now.phones.map((phone) =>
          h(".row", h("span.grow", phone.name), h("span.quiet", phone.safe ? `Added ${new Date(phone.added * 1000).toLocaleDateString()}` : "Waiting for the app on it to be updated"),
            button("Remove", () => remove(phone), "small")),
        ),
      );
  }

  async function update(request) {
    clearTimeout(timer);
    try {
      draw(await request);
    } catch (error) {
      toast(error.message);
    }
    if (body.isConnected) timer = setTimeout(() => update(api("phone")), 3000);
  }
  async function remove(phone) {
    const sure = await confirmBox(`Remove ${phone.name}?`, "It keeps the songs it already has, but can't get new ones until you connect it again.", "Remove phone");
    if (sure) update(api(`phone/${phone.id}`, "DELETE"));
  }

  queueMicrotask(() => update(api("phone")));
  return h(
    "section.panel",
    h("h2", "Android phone"),
    h("p", "Sing on your phone with songs from its own storage. This PC prepares them while it's on; after that, they work anywhere."),
    h("label.check", toggle, "Let my phone connect"),
    body,
  );
}

/** On the phone: which PC it uses. */
export function pcPanel(go) {
  const { name } = local.link();
  if (name)
    return h(
      "section.panel",
      h("h2", "Your PC"),
      h("p", "Connected to ", h("strong", name), ". It prepares songs you add, while You Can Sing! is open on it and you're on the same Wi-Fi."),
      button("Disconnect", async () => {
        const sure = await confirmBox(`Disconnect from ${name}?`, "Songs already on this phone stay. You can't add new ones until you connect again.", "Disconnect");
        if (!sure) return;
        local.disconnect();
        go("settings");
      }),
    );
  const address = h("input", { type: "text", placeholder: "192.168.1.20:8747", autocapitalize: "off", autocomplete: "off", inputMode: "url" });
  const code = h("input", { type: "text", placeholder: "8 letters and numbers", autocapitalize: "characters", autocomplete: "off", maxLength: 12 });
  const submit = () => {
    const [host, port = "8747"] = address.value.trim().replace(/^https?:\/\//, "").replace(/\/.*$/, "").split(":");
    if (!host || !code.value.trim()) return toast("Fill in both the address and the code.");
    join({ hosts: [host], port, code: code.value }, go);
  };
  return h(
    "section.panel",
    h("h2", "Connect to your PC"),
    h("p", "Your PC finds the notes and lyrics in songs you add. In You Can Sing! on your PC, open Settings › Android phone, turn it on, and scan the code with your camera. Or type in what it shows:"),
    h("label.field", "Address", address),
    h("label.field", "Code", code),
    button("Connect", submit, "primary"),
  );
}

async function join(target, go) {
  let shut;
  const wait = dialog((close) => {
    shut = close;
    return [h("h2", "Connecting…"), h("p", "This takes a few seconds.")];
  });
  try {
    const { name, copied, range } = await local.connect(target);
    shut();
    await wait;
    toast(copied && range ? `Connected to ${name}. Your voice range and scores came along.` : `Connected to ${name}.`);
    // Everything may have changed: singers, range, and songs.
    location.hash = "#songs";
    if (copied) location.reload();
    else go("songs");
  } catch (error) {
    shut();
    toast(error.message);
  }
}

/** A connect link opened from the PC's page. Asks first, because any page could make one. */
export async function openLink(link, go) {
  let query;
  try {
    const url = new URL(link);
    if (url.protocol !== "singingapp:") return;
    query = url.searchParams;
  } catch {
    return;
  }
  const hosts = (query.get("hosts") ?? "").split(",").filter((x) => /^[\w.-]{1,80}$/.test(x)).slice(0, 8);
  const port = Number(query.get("port"));
  const code = query.get("code") ?? "";
  if (!hosts.length || !port || !code) return;
  const old = local.link().name;
  const yes = await dialog((close) => [
    h("h2", "Connect to your PC?"),
    h("p", `You Can Sing! at ${hosts[0]} will prepare songs you add on this phone.${old ? ` It replaces ${old}.` : ""}`),
    h(".row.end", button("Cancel", () => close(false)), button("Connect", () => close(true), "primary")),
  ]);
  if (yes) join({ hosts, port, code }, go);
}
