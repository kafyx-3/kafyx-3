#!/usr/bin/env python3
"""Build static site into _site/ from app.py + posts/*.md for GitHub Pages."""

import html
import shutil
from pathlib import Path

from app import (
    POSTS_DIR,
    PROFILE,
    STATIC_DIR,
    TEMPLATES_DIR,
    THEME_INIT_JS,
    render_404,
    render_index,
    render_post_page,
    render_posts_page,
    render_robots,
    render_rss,
    render_sitemap,
)
from blog import list_posts

CUSTOM_DOMAIN = "kafyx3.loc.cc"
GITHUB_REPO = "kafyx-3/kafyx-3"
OUT_DIR = Path(__file__).resolve().parent / "_site"


def render_static_admin() -> bytes:
    template = (TEMPLATES_DIR / "admin_static.html").read_text(encoding="utf-8")
    css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
    rendered = (
        template.replace("{{NAME}}", html.escape(PROFILE["name"]))
        .replace("{{THEME_INIT}}", THEME_INIT_JS)
        .replace("{{STYLE}}", css)
        .replace("{{REPO}}", html.escape(GITHUB_REPO))
    )
    return rendered.encode("utf-8")


def main() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Home & Custom 404
    (OUT_DIR / "index.html").write_bytes(render_index())
    (OUT_DIR / "404.html").write_bytes(render_404())

    # Favicon
    fav = STATIC_DIR / "favicon.svg"
    if fav.is_file():
        shutil.copy2(fav, OUT_DIR / "favicon.svg")

    # Blog index (keep Write -> /admin/ link active!)
    posts_out = OUT_DIR / "posts"
    posts_out.mkdir(parents=True, exist_ok=True)
    (posts_out / "index.html").write_bytes(render_posts_page(show_admin_link=True))

    # Individual posts
    posts = list_posts(POSTS_DIR)
    for post in posts:
        post_dir = posts_out / post.slug
        post_dir.mkdir(parents=True, exist_ok=True)
        (post_dir / "index.html").write_bytes(render_post_page(post))

    # Static Admin UI powered by GitHub Contents API
    admin_out = OUT_DIR / "admin"
    admin_out.mkdir(parents=True, exist_ok=True)
    (admin_out / "index.html").write_bytes(render_static_admin())

    # SEO, RSS & Google Search Console verification files
    (OUT_DIR / "robots.txt").write_bytes(render_robots())
    (OUT_DIR / "sitemap.xml").write_bytes(render_sitemap())
    (OUT_DIR / "rss.xml").write_bytes(render_rss())
    for verify_file in Path(__file__).resolve().parent.glob("google*.html"):
        shutil.copy2(verify_file, OUT_DIR / verify_file.name)

    (OUT_DIR / "CNAME").write_text(f"{CUSTOM_DOMAIN}\n", encoding="utf-8")
    (OUT_DIR / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Built _site/ with {len(posts)} post(s) + /admin/ + RSS + 404 for {CUSTOM_DOMAIN}")


if __name__ == "__main__":
    main()
