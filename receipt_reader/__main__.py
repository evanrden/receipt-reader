"""
Start the app:  python -m receipt_reader   (or double-click run.bat)

Opens http://127.0.0.1:8000 in the browser. Only this computer can reach it.
Settings come from .env next to this folder (see .env.example).
"""

import os
import threading
import webbrowser
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
HOST, PORT = "127.0.0.1", int(os.getenv("RECEIPT_PORT", "8000"))


def load_env(path: Path):
    """KEY=value lines; values already set in the environment win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main():
    load_env(ROOT / ".env")
    from .web import create_app

    app = create_app(Path(os.getenv("RECEIPT_DATA", ROOT / "appdata")))
    url = f"http://{HOST}:{PORT}"
    print(f"Receipt Reader: {url}  (Ctrl+C to stop)")
    if os.getenv("RECEIPT_NO_BROWSER") != "1":
        threading.Timer(1.5, webbrowser.open, [url]).start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
