from __future__ import annotations

import sys
import webbrowser
from pathlib import Path


def _html_path() -> Path:
    bundled_html = getattr(sys, "_MEIPASS", None)
    if bundled_html:
        html_path = Path(bundled_html) / "dauerstrom_app.html"
        if html_path.exists():
            return html_path

    workspace_html = Path(__file__).resolve().parent / "output" / "dauerstrom_app.html"
    if workspace_html.exists():
        return workspace_html
    raise FileNotFoundError("dauerstrom_app.html wurde nicht gefunden")


def launch_dauerstrom() -> None:
    webbrowser.open(_html_path().as_uri())


if __name__ == "__main__":
    launch_dauerstrom()
