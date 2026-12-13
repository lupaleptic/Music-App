"""Run the app as a desktop window (used by the Mac app bundle).

Starts the server on a free local port and shows the interface in a native
window. Closing the window quits the app. If the native window library is
missing, it opens your default browser instead.
"""
from __future__ import annotations

import logging
import socket
import threading
import time
import urllib.request
import webbrowser

import uvicorn


def _free_port(preferred: int = 8765) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("no free port")


def _wait_until_up(url: str, timeout: float = 60) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url + "/api/meta", timeout=2)
            return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("the server did not start; see the log")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(uvicorn.Config("musicapp.api:app", host="127.0.0.1", port=port, log_level="info"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _wait_until_up(url)
    try:
        import webview
    except ImportError:
        webbrowser.open(url)
        thread.join()
        return
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
    webview.create_window("Riffsmith", url, width=1400, height=950, min_size=(900, 600),
                          text_select=True, background_color="#121417")
    # debug=True adds "Inspect Element" to the right-click menu, for diagnosing problems.
    webview.start(debug=True)
    server.should_exit = True


if __name__ == "__main__":
    main()
