#!/usr/bin/env python3
"""Build static site into _site/ from app.py for GitHub Pages."""

from pathlib import Path

from app import render_index

CUSTOM_DOMAIN = "kafyx3.loc.cc"
OUT_DIR = Path(__file__).resolve().parent / "_site"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "index.html").write_bytes(render_index())
    (OUT_DIR / "CNAME").write_text(f"{CUSTOM_DOMAIN}\n", encoding="utf-8")
    (OUT_DIR / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Built {OUT_DIR / 'index.html'} for {CUSTOM_DOMAIN}")


if __name__ == "__main__":
    main()
