"""Makes web/icon.ico from web/icon.svg, in every size Windows asks for."""

import base64
import struct
from pathlib import Path

import webview

WEB = Path(__file__).resolve().parent.parent / "web"
SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
DRAW = """
(async () => {
  const image = new Image();
  image.src = "data:image/svg+xml;base64,%s";
  await image.decode();
  const encode = (bytes) => { let s = ""; for (const b of bytes) s += String.fromCharCode(b); return btoa(s); };
  const found = [];
  for (const size of %s) {
    const canvas = Object.assign(document.createElement("canvas"), { width: size, height: size });
    const pen = canvas.getContext("2d");
    pen.drawImage(image, 0, 0, size, size);
    found.push(size === 256 ? canvas.toDataURL("image/png").split(",")[1] : encode(pen.getImageData(0, 0, size, size).data));
  }
  pywebview.api.done(found);
})(); 0
"""


def bitmap(size, rgba):
    """A picture as icons store it: bottom row first, blue before red, then an unused mask."""
    rows = [rgba[y * size * 4 : (y + 1) * size * 4] for y in reversed(range(size))]
    pixels = bytearray(b"".join(rows))
    pixels[0::4], pixels[2::4] = pixels[2::4], pixels[0::4]
    mask = bytes((size + 31) // 32 * 4 * size)
    return struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0) + pixels + mask


class Api:
    def done(self, found):
        parts = [base64.b64decode(p) for p in found]
        parts = [p if size == 256 else bitmap(size, p) for size, p in zip(SIZES, parts)]
        head, at = struct.pack("<HHH", 0, 1, len(parts)), 6 + 16 * len(parts)
        for size, part in zip(SIZES, parts):
            head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(part), at)
            at += len(part)
        (WEB / "icon.ico").write_bytes(head + b"".join(parts))
        print(f"Made {WEB / 'icon.ico'}, {at} bytes")
        window.destroy()


window = webview.create_window("Icon", html="<p>", js_api=Api(), hidden=True)
picture = base64.b64encode((WEB / "icon.svg").read_bytes()).decode()
window.events.loaded += lambda: window.evaluate_js(DRAW % (picture, SIZES))
webview.start()
