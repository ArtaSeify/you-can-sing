"""Start the app: a local server plus a native window showing it."""

import os
import socket
import sys
import threading
import time

from . import store, updates

PORT = 8737


def port_free(port):
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def allow_microphone(origin):
    """Let our own page use the microphone without a browser-style prompt."""
    from webview.platforms import edgechromium

    original = edgechromium.EdgeChrome.on_webview_ready

    def on_webview_ready(self, sender, args):
        original(self, sender, args)
        if not args.IsSuccess:
            return
        from Microsoft.Web.WebView2.Core import (
            CoreWebView2PermissionKind,
            CoreWebView2PermissionState,
        )

        def on_permission(_, request):
            if request.PermissionKind == CoreWebView2PermissionKind.Microphone and str(
                request.Uri
            ).startswith(origin + "/"):
                request.State = CoreWebView2PermissionState.Allow

        sender.CoreWebView2.PermissionRequested += on_permission

    edgechromium.EdgeChrome.on_webview_ready = on_webview_ready


def message(text):
    import ctypes

    ctypes.windll.user32.MessageBoxW(0, text, "You Can Sing!", 0x40)


def main():
    store.DATA.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # started without a console
        log = open(store.DATA / "app.log", "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log

    serve_only = "--serve" in sys.argv
    port = int(os.environ.get("PORT", PORT))
    if not port_free(port):
        if not serve_only:
            message("You Can Sing! is already running.")
        else:
            print(f"Port {port} is already in use.")
        sys.exit(1)

    import uvicorn

    from .server import app

    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    if serve_only:
        print(f"Serving on http://127.0.0.1:{port}")
        server.run()
        return

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started and thread.is_alive():
        time.sleep(0.05)

    import webview

    from . import taskbar

    taskbar.claim()
    origin = f"http://127.0.0.1:{port}"
    try:
        allow_microphone(origin)
    except RuntimeError:  # Windows won't load parts that are marked as downloaded
        message(
            "Windows is blocking part of the app because it was downloaded.\n\nDelete this folder. "
            "Then right-click the zip, choose Properties, tick Unblock, press OK, and unpack it again."
        )
        raise
    webview.settings["ALLOW_FILE_URLS"] = False
    window = webview.create_window(
        "You Can Sing!", origin, width=1320, height=860, min_size=(1000, 680),
        background_color="#10201D",
    )  # fmt: skip
    updates.close_app = window.destroy
    window.events.loaded += updates.started

    def shown():
        try:
            taskbar.describe_window(window.native.Handle.ToInt64())
        except OSError as error:  # only pinning suffers
            print(f"Taskbar: {error}")

    window.events.shown += shown
    webview.start(icon=str(taskbar.ICON), private_mode=False, storage_path=str(store.DATA / "webview"))
    server.should_exit = True
    thread.join(timeout=5)


if __name__ == "__main__":
    main()
