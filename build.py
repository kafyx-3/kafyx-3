#!/usr/bin/env python3
"""Build static site into _site/ from app.py + posts/*.md for GitHub Pages."""

from pathlib import Path
import shutil

from app import POSTS_DIR, render_index, render_post_page, render_posts_page
from blog import list_posts

CUSTOM_DOMAIN = "kafyx3.loc.cc"
OUT_DIR = Path(__file__).resolve().parent / "_site"


def main() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Home
    (OUT_DIR / "index.html").write_bytes(render_index())

    # Blog index
    posts_out = OUT_DIR / "posts"
    posts_out.mkdir(parents=True, exist_ok=True)
    (posts_out / "index.html").write_bytes(render_posts_page(show_admin_link=False))

    # Individual posts
    posts = list_posts(POSTS_DIR)
    for post in posts:
        post_dir = posts_out / post.slug
        post_dir.mkdir(parents=True, exist_ok=True)
        (post_dir / "index.html").write_bytes(render_post_page(post))

    (OUT_DIR / "CNAME").write_text(f"{CUSTOM_DOMAIN}\n", encoding="utf-8")
    (OUT_DIR / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Built _site/ with {len(posts)} post(s) for {CUSTOM_DOMAIN}")


if __name__ == "__main__":
    main()
