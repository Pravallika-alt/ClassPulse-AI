"""Launch ClassPulse AI offline full-stack server."""

import os
import sys
import webbrowser
import threading

from backend.server import run_server


def main() -> None:
    port = int(os.environ.get("CLASSPULSE_PORT", "8080"))
    host = os.environ.get("CLASSPULSE_HOST", "127.0.0.1")
    url = f"http://{host}:{port}"
    if "--no-browser" not in sys.argv:
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()
    run_server(host=host, port=port)


if __name__ == "__main__":
    main()
