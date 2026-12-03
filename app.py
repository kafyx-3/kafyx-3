#!/usr/bin/env python3
"""Minimal zero-dependency WSGI Python portfolio + Markdown blog + Admin API for kafyx-3."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import mimetypes
import os
import time
from datetime import date, datetime, timezone
from email.utils import format_datetime
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import parse_qs, quote
from wsgiref.simple_server import make_server

from blog import Post, delete_post, estimate_read_time, get_post, list_posts, render_markdown, save_post

_FILE_DIR = Path(__file__).resolve().parent
BASE_DIR = _FILE_DIR if (_FILE_DIR / "templates").is_dir() else Path.cwd()
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"
POSTS_DIR = BASE_DIR / "posts"

SESSION_COOKIE_NAME = "kafyx_session"
SESSION_TTL_SECONDS = 60 * 60 * 24  # 24 hours
MAX_BODY_BYTES = 1024 * 1024  # 1 MB

SITE_URL = "https://kafyx3.loc.cc"
THEME_INIT_JS = "(function(){try{var t=localStorage.getItem('kafyx_theme');if(t==='dark'||t==='light')document.documentElement.dataset.theme=t;}catch(e){}})();"

PROFILE = {
    "name": "kafyx-3",
    "github_label": "github.com/kafyx-3",
    "github_url": "https://github.com/kafyx-3",
    "description": "kafyx-3 — Web Dev (PHP, Laravel, Vue), Backend & Scraping (Python, PHP, Playwright), Cyber Security (Web Pentester, Reverse Engineer).",
    "roles": [
        ("Web Dev", "PHP, Laravel, Vue"),
        ("Backend & Scraping", "Python, PHP, Playwright"),
        ("Cyber Security", "Web Pentester, Reverse Engineer"),
    ],
}


def _load_dotenv() -> None:
    env_path = BASE_DIR / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()


def _get_config() -> dict[str, str]:
    return {
        "admin_user": os.environ.get("ADMIN_USER", "admin"),
        "admin_password": os.environ.get("ADMIN_PASSWORD", "admin123"),
        "api_token": os.environ.get("ADMIN_API_TOKEN", "kafyx-agent-token"),
        "session_secret": os.environ.get("SESSION_SECRET", "local-dev-secret-change-in-prod"),
    }


def _sign_session(username: str) -> str:
    secret = _get_config()["session_secret"].encode("utf-8")
    exp = int(time.time()) + SESSION_TTL_SECONDS
    payload = f"{username}:{exp}".encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def _verify_session(token: str) -> str | None:
    if not token or "." not in token:
        return None
    payload_b64, sig = token.rsplit(".", 1)
    secret = _get_config()["session_secret"].encode("utf-8")
    expected_sig = hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None

    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        username, exp_str = decoded.rsplit(":", 1)
        if int(exp_str) < int(time.time()):
            return None
        return username
    except Exception:
        return None


def _check_credentials(username: str, password: str) -> bool:
    cfg = _get_config()
    u_ok = hmac.compare_digest(username.strip(), cfg["admin_user"])
    p_ok = hmac.compare_digest(password, cfg["admin_password"])
    return u_ok and p_ok


def _authenticate_request(environ: dict) -> str | None:
    # 1. Check Authorization: Bearer <token>
    auth_header = environ.get("HTTP_AUTHORIZATION", "").strip()
    if auth_header.lower().startswith("bearer "):
        bearer = auth_header[7:].strip()
        cfg = _get_config()
        if cfg["api_token"] and hmac.compare_digest(bearer, cfg["api_token"]):
            return cfg["admin_user"]
        user = _verify_session(bearer)
        if user:
            return user

    # 2. Check signed session cookie
    raw_cookie = environ.get("HTTP_COOKIE", "")
    if raw_cookie:
        jar = SimpleCookie()
        jar.load(raw_cookie)
        morsel = jar.get(SESSION_COOKIE_NAME)
        if morsel:
            user = _verify_session(morsel.value)
            if user:
                return user

    return None


def _read_css() -> str:
    return (STATIC_DIR / "style.css").read_text(encoding="utf-8")


def _read_body(environ: dict) -> bytes:
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return b""
    if length <= 0:
        return b""
    if length > MAX_BODY_BYTES:
        raise ValueError("Request body too large.")
    return environ["wsgi.input"].read(length)


def _parse_json_or_form(environ: dict) -> dict[str, str]:
    raw = _read_body(environ).decode("utf-8", errors="replace")
    ctype = (environ.get("CONTENT_TYPE") or "").lower()
    if "application/json" in ctype:
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object.")
        return {str(k): ("" if v is None else str(v)) for k, v in data.items()}

    parsed = parse_qs(raw, keep_blank_values=True)
    return {k: vals[0] if vals else "" for k, vals in parsed.items()}


def _safe_json_ld(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def render_robots() -> bytes:
    content = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin/\n"
        "Disallow: /api/\n"
        f"Sitemap: {SITE_URL}/sitemap.xml\n"
    )
    return content.encode("utf-8")


def render_sitemap() -> bytes:
    posts = list_posts(POSTS_DIR)
    latest = posts[0].date if posts else date.today().isoformat()
    urls = [
        f"  <url><loc>{SITE_URL}/</loc><lastmod>{latest}</lastmod><priority>1.0</priority></url>",
        f"  <url><loc>{SITE_URL}/posts/</loc><lastmod>{latest}</lastmod><priority>0.8</priority></url>",
    ]
    for p in posts:
        urls.append(
            f"  <url><loc>{SITE_URL}/posts/{html.escape(p.slug)}/</loc>"
            f"<lastmod>{html.escape(p.date)}</lastmod><priority>0.7</priority></url>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>\n"
    )
    return xml.encode("utf-8")


def render_rss() -> bytes:
    posts = list_posts(POSTS_DIR)
    items = []
    for p in posts:
        try:
            dt = datetime.fromisoformat(p.date).replace(tzinfo=timezone.utc)
            pub_date = format_datetime(dt)
        except ValueError:
            pub_date = format_datetime(datetime.now(timezone.utc))
        link = f"{SITE_URL}/posts/{html.escape(p.slug)}/"
        items.append(
            "    <item>\n"
            f"      <title>{html.escape(p.title)}</title>\n"
            f"      <link>{link}</link>\n"
            f"      <guid>{link}</guid>\n"
            f"      <pubDate>{pub_date}</pubDate>\n"
            f"      <description>{html.escape(p.summary or p.title)}</description>\n"
            "    </item>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        f"    <title>{html.escape(PROFILE['name'])}</title>\n"
        f"    <link>{SITE_URL}/</link>\n"
        f"    <description>{html.escape(PROFILE['description'])}</description>\n"
        f'    <atom:link href="{SITE_URL}/rss.xml" rel="self" type="application/rss+xml" />\n'
        + "\n".join(items)
        + "\n  </channel>\n</rss>\n"
    )
    return xml.encode("utf-8")


def render_404() -> bytes:
    template = (TEMPLATES_DIR / "404.html").read_text(encoding="utf-8")
    css = _read_css()
    rendered = (
        template.replace("{{NAME}}", html.escape(PROFILE["name"]))
        .replace("{{THEME_INIT}}", THEME_INIT_JS)
        .replace("{{STYLE}}", css)
    )
    return rendered.encode("utf-8")


def render_index() -> bytes:
    template = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    css = _read_css()
    roles_html = "\n".join(
        f'        <li><span class="role">{html.escape(role)}</span>'
        f'<span class="sep">—</span>'
        f'<span class="stack">{html.escape(stack)}</span></li>'
        for role, stack in PROFILE["roles"]
    )
    person_ld = _safe_json_ld(
        {
            "@context": "https://schema.org",
            "@type": "Person",
            "name": PROFILE["name"],
            "url": f"{SITE_URL}/",
            "sameAs": [PROFILE["github_url"]],
            "description": PROFILE["description"],
        }
    )
    posts = list_posts(POSTS_DIR)
    if posts:
        latest = posts[0]
        latest_html = (
            f'    <a class="latest-post" href="/posts/{html.escape(latest.slug)}/">\n'
            f'      <span class="latest-label">Latest</span>\n'
            f'      <span class="latest-title">{html.escape(latest.title)}</span>\n'
            f'      <span class="latest-arrow">&rarr;</span>\n'
            f"    </a>"
        )
    else:
        latest_html = ""

    rendered = (
        template.replace("{{NAME}}", html.escape(PROFILE["name"]))
        .replace("{{META_DESC}}", html.escape(PROFILE["description"]))
        .replace("{{CANONICAL}}", f"{SITE_URL}/")
        .replace("{{JSON_LD}}", person_ld)
        .replace("{{THEME_INIT}}", THEME_INIT_JS)
        .replace("{{STYLE}}", css)
        .replace("{{ROLES}}", roles_html)
        .replace("{{GITHUB_URL}}", html.escape(PROFILE["github_url"]))
        .replace("{{GITHUB_LABEL}}", html.escape(PROFILE["github_label"]))
        .replace("{{LATEST_POST_HTML}}", latest_html)
    )
    return rendered.encode("utf-8")


def _format_display_date(iso_date: str) -> str:
    try:
        dt = date.fromisoformat(iso_date.strip())
        return dt.strftime("%b %d, %Y").replace(" 0", " ")
    except ValueError:
        return iso_date


def render_posts_page(show_admin_link: bool = True) -> bytes:
    template = (TEMPLATES_DIR / "posts.html").read_text(encoding="utf-8")
    css = _read_css()
    posts = list_posts(POSTS_DIR)
    author = html.escape(PROFILE["name"])
    initial = html.escape(PROFILE["name"][0].lower()) if PROFILE["name"] else "k"

    all_tags: list[str] = []
    if posts:
        items = []
        for p in posts:
            for t in p.tags:
                if t not in all_tags:
                    all_tags.append(t)
            summary_html = f'<p class="story-excerpt">{html.escape(p.summary)}</p>' if p.summary else ""
            read_time = html.escape(estimate_read_time(p.content))
            pretty_date = html.escape(_format_display_date(p.date))
            tags_attr = html.escape(",".join(p.tags))
            tag_pills = "".join(f'<span class="story-tag">{html.escape(t)}</span>' for t in p.tags)
            foot_tags = f'<span class="story-tags">{tag_pills}</span>' if tag_pills else ""
            items.append(
                f'      <a class="story-card" href="/posts/{html.escape(p.slug)}/" data-tags="{tags_attr}">\n'
                f'        <div class="story-author-row">\n'
                f'          <span class="mini-avatar" aria-hidden="true">{initial}</span>\n'
                f'          <span class="story-author">{author}</span>\n'
                f'          <span class="story-dot">&middot;</span>\n'
                f'          <time class="story-date">{pretty_date}</time>\n'
                f'        </div>\n'
                f'        <h2 class="story-title">{html.escape(p.title)}</h2>\n'
                f'        {summary_html}\n'
                f'        <div class="story-foot"><span>{read_time}</span>{foot_tags}</div>\n'
                f'      </a>'
            )
        posts_html = "\n".join(items)
    else:
        posts_html = '      <p class="empty">Belum ada post.</p>'

    if all_tags:
        chips = ['        <button class="tag-filter active" data-tag="all" type="button">All</button>']
        for t in all_tags:
            chips.append(
                f'        <button class="tag-filter" data-tag="{html.escape(t)}" type="button">{html.escape(t)}</button>'
            )
        tag_filters_html = '      <div class="tag-bar" role="group" aria-label="Filter by tag">\n' + "\n".join(chips) + "\n      </div>"
    else:
        tag_filters_html = ""

    if not show_admin_link:
        template = template.replace('<a class="nav-link muted" href="/admin/">Write</a>', "")

    breadcrumb_ld = _safe_json_ld(
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": PROFILE["name"], "item": f"{SITE_URL}/"},
                {"@type": "ListItem", "position": 2, "name": "Posts", "item": f"{SITE_URL}/posts/"},
            ],
        }
    )

    rendered = (
        template.replace("{{NAME}}", author)
        .replace("{{META_DESC}}", html.escape(f"Stories, notes, and posts by {PROFILE['name']}."))
        .replace("{{CANONICAL}}", f"{SITE_URL}/posts/")
        .replace("{{BREADCRUMB_LD}}", breadcrumb_ld)
        .replace("{{THEME_INIT}}", THEME_INIT_JS)
        .replace("{{STYLE}}", css)
        .replace("{{TAG_FILTERS_HTML}}", tag_filters_html)
        .replace("{{POSTS_HTML}}", posts_html)
    )
    return rendered.encode("utf-8")


def render_post_page(post: Post) -> bytes:
    template = (TEMPLATES_DIR / "post.html").read_text(encoding="utf-8")
    css = _read_css()
    body_html = render_markdown(post.content)
    author = html.escape(PROFILE["name"])
    initial = html.escape(PROFILE["name"][0].lower()) if PROFILE["name"] else "k"
    summary_text = post.summary or post.title
    canonical = f"{SITE_URL}/posts/{post.slug}/"
    post_ld = _safe_json_ld(
        {
            "@context": "https://schema.org",
            "@type": "BlogPosting",
            "headline": post.title,
            "description": summary_text,
            "datePublished": post.date,
            "url": canonical,
            "author": {"@type": "Person", "name": PROFILE["name"], "url": f"{SITE_URL}/"},
        }
    )
    breadcrumb_ld = _safe_json_ld(
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": PROFILE["name"], "item": f"{SITE_URL}/"},
                {"@type": "ListItem", "position": 2, "name": "Posts", "item": f"{SITE_URL}/posts/"},
                {"@type": "ListItem", "position": 3, "name": post.title, "item": canonical},
            ],
        }
    )
    others = [p for p in list_posts(POSTS_DIR) if p.slug != post.slug][:2]
    if others:
        cards = "\n".join(
            f'          <a class="related-card" href="/posts/{html.escape(o.slug)}/">\n'
            f'            <span class="related-title">{html.escape(o.title)}</span>\n'
            f'            <span class="related-meta">{html.escape(_format_display_date(o.date))} &middot; {html.escape(estimate_read_time(o.content))}</span>\n'
            f"          </a>"
            for o in others
        )
        related_html = (
            '      <section class="related-section">\n'
            '        <h2 class="related-heading">More Posts</h2>\n'
            '        <div class="related-grid">\n'
            f"{cards}\n"
            "        </div>\n"
            "      </section>"
        )
    else:
        related_html = ""

    post_tags_html = (
        '        <div class="article-tags">'
        + "".join(f'<span class="story-tag">{html.escape(t)}</span>' for t in post.tags)
        + "</div>"
        if post.tags
        else ""
    )

    rendered = (
        template.replace("{{NAME}}", author)
        .replace("{{STYLE}}", css)
        .replace("{{THEME_INIT}}", THEME_INIT_JS)
        .replace("{{GITHUB_URL}}", html.escape(PROFILE["github_url"]))
        .replace("{{AUTHOR_INITIAL}}", initial)
        .replace("{{CANONICAL}}", html.escape(canonical))
        .replace("{{POST_DATE_ISO}}", html.escape(post.date))
        .replace("{{JSON_LD}}", post_ld)
        .replace("{{BREADCRUMB_LD}}", breadcrumb_ld)
        .replace("{{POST_TAGS_HTML}}", post_tags_html)
        .replace("{{POST_TITLE}}", html.escape(post.title))
        .replace("{{POST_SUMMARY}}", html.escape(summary_text))
        .replace("{{POST_DATE}}", html.escape(_format_display_date(post.date)))
        .replace("{{READ_TIME}}", html.escape(estimate_read_time(post.content)))
        .replace("{{POST_BODY}}", body_html)
        .replace("{{RELATED_HTML}}", related_html)
    )
    return rendered.encode("utf-8")


def render_admin_login(error: str = "") -> bytes:
    template = (TEMPLATES_DIR / "admin_login.html").read_text(encoding="utf-8")
    css = _read_css()
    error_html = f'    <p class="notice error">{html.escape(error)}</p>\n' if error else ""
    rendered = (
        template.replace("{{NAME}}", html.escape(PROFILE["name"]))
        .replace("{{THEME_INIT}}", THEME_INIT_JS)
        .replace("{{STYLE}}", css)
        .replace("{{ERROR_HTML}}", error_html)
    )
    return rendered.encode("utf-8")


def render_admin_dashboard(edit_slug: str = "", notice: str = "", is_error: bool = False) -> bytes:
    template = (TEMPLATES_DIR / "admin.html").read_text(encoding="utf-8")
    css = _read_css()
    posts = list_posts(POSTS_DIR)
    editing = get_post(POSTS_DIR, edit_slug) if edit_slug else None

    if notice:
        cls = "notice error" if is_error else "notice"
        notice_html = f'    <p class="{cls}">{html.escape(notice)}</p>'
    else:
        notice_html = ""

    if posts:
        rows = []
        for p in posts:
            rows.append(
                f'        <div class="admin-post-row">\n'
                f'          <div class="admin-post-info">\n'
                f'            <a class="post-title" href="/posts/{html.escape(p.slug)}/">{html.escape(p.title)}</a>\n'
                f'            <span class="post-date">{html.escape(p.date)} · /posts/{html.escape(p.slug)}</span>\n'
                f'          </div>\n'
                f'          <div class="admin-post-actions">\n'
                f'            <a class="mini-btn" href="/admin?edit={html.escape(p.slug)}">Edit</a>\n'
                f'            <form method="post" action="/admin/posts/{html.escape(p.slug)}/delete">\n'
                f'              <button class="mini-btn danger" type="submit">Delete</button>\n'
                f'            </form>\n'
                f'          </div>\n'
                f'        </div>'
            )
        admin_posts_html = "\n".join(rows)
    else:
        admin_posts_html = '        <p class="empty">Belum ada post.</p>'

    cancel_html = '        <a class="btn-ghost" href="/admin">Cancel Edit</a>' if editing else ""

    rendered = (
        template.replace("{{NAME}}", html.escape(PROFILE["name"]))
        .replace("{{THEME_INIT}}", THEME_INIT_JS)
        .replace("{{STYLE}}", css)
        .replace("{{FORM_HEADING}}", f"Edit Post" if editing else "New Post")
        .replace("{{NOTICE_HTML}}", notice_html)
        .replace("{{EDIT_TITLE}}", html.escape(editing.title if editing else ""))
        .replace("{{EDIT_SLUG}}", html.escape(editing.slug if editing else ""))
        .replace("{{EDIT_DATE}}", html.escape(editing.date if editing else date.today().isoformat()))
        .replace("{{EDIT_TAGS}}", html.escape(", ".join(editing.tags) if editing else ""))
        .replace("{{EDIT_SUMMARY}}", html.escape(editing.summary if editing else ""))
        .replace("{{EDIT_CONTENT}}", html.escape(editing.content if editing else ""))
        .replace("{{SUBMIT_LABEL}}", "Update Post" if editing else "Publish Post")
        .replace("{{CANCEL_HTML}}", cancel_html)
        .replace("{{POST_COUNT}}", str(len(posts)))
        .replace("{{ADMIN_POSTS_HTML}}", admin_posts_html)
    )
    return rendered.encode("utf-8")


def _respond(
    start_response: Callable,
    status: str,
    body: bytes,
    content_type: str,
    head_only: bool = False,
    extra_headers: list[tuple[str, str]] | None = None,
) -> list[bytes]:
    headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "same-origin"),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    start_response(status, headers)
    return [b"" if head_only else body]


def _respond_json(
    start_response: Callable,
    payload: dict,
    status: str = "200 OK",
    extra_headers: list[tuple[str, str]] | None = None,
) -> list[bytes]:
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    return _respond(start_response, status, body, "application/json; charset=utf-8", extra_headers=extra_headers)


def _redirect(
    start_response: Callable,
    location: str,
    extra_headers: list[tuple[str, str]] | None = None,
) -> list[bytes]:
    headers = [("Location", location)]
    if extra_headers:
        headers.extend(extra_headers)
    return _respond(start_response, "303 See Other", b"", "text/plain; charset=utf-8", extra_headers=headers)


def _session_cookie_header(token: str, clear: bool = False) -> tuple[str, str]:
    if clear:
        return ("Set-Cookie", f"{SESSION_COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
    return (
        "Set-Cookie",
        f"{SESSION_COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL_SECONDS}",
    )


def application(environ: dict, start_response: Callable) -> Iterable[bytes]:
    """PEP 3333 WSGI entry point."""
    method = environ.get("REQUEST_METHOD", "GET").upper()
    head_only = method == "HEAD"

    route = environ.get("PATH_INFO", "/")
    qs = parse_qs(environ.get("QUERY_STRING", ""))
    if route in ("/api/index", "/api/index.py") and qs.get("path"):
        route = qs["path"][0]

    # --- SEO Files ---
    if route == "/robots.txt" and method in ("GET", "HEAD"):
        return _respond(start_response, "200 OK", render_robots(), "text/plain; charset=utf-8", head_only)

    if route == "/sitemap.xml" and method in ("GET", "HEAD"):
        return _respond(start_response, "200 OK", render_sitemap(), "application/xml; charset=utf-8", head_only)

    if route == "/rss.xml" and method in ("GET", "HEAD"):
        return _respond(start_response, "200 OK", render_rss(), "application/rss+xml; charset=utf-8", head_only)

    if route == "/favicon.svg" and method in ("GET", "HEAD"):
        fav = STATIC_DIR / "favicon.svg"
        if fav.is_file():
            return _respond(start_response, "200 OK", fav.read_bytes(), "image/svg+xml; charset=utf-8", head_only)

    if route.startswith("/google") and route.endswith(".html") and "/" not in route.lstrip("/") and method in ("GET", "HEAD"):
        target = (BASE_DIR / route.lstrip("/")).resolve()
        if target.is_relative_to(BASE_DIR.resolve()) and target.is_file():
            return _respond(start_response, "200 OK", target.read_bytes(), "text/html; charset=utf-8", head_only)

    # --- Public Pages ---
    if route in ("/", "/index.html", "/api/index", "/api/index.py") and method in ("GET", "HEAD"):
        return _respond(start_response, "200 OK", render_index(), "text/html; charset=utf-8", head_only)

    if route in ("/posts", "/posts/") and method in ("GET", "HEAD"):
        return _respond(start_response, "200 OK", render_posts_page(), "text/html; charset=utf-8", head_only)

    if route.startswith("/posts/") and method in ("GET", "HEAD"):
        slug = route.removeprefix("/posts/").strip("/")
        if "/" not in slug and slug:
            post = get_post(POSTS_DIR, slug)
            if post is not None:
                return _respond(start_response, "200 OK", render_post_page(post), "text/html; charset=utf-8", head_only)
        return _respond(start_response, "404 Not Found", render_404(), "text/html; charset=utf-8", head_only)

    # --- Static Assets ---
    if route.startswith("/static/") and method in ("GET", "HEAD"):
        rel_path = route.removeprefix("/static/").lstrip("/")
        target = (STATIC_DIR / rel_path).resolve()
        static_root = STATIC_DIR.resolve()
        if not target.is_relative_to(static_root) or not target.is_file():
            return _respond(start_response, "404 Not Found", b"Not Found", "text/plain; charset=utf-8", head_only)
        content_type, _ = mimetypes.guess_type(str(target))
        content_type = content_type or "application/octet-stream"
        if content_type.startswith("text/"):
            content_type += "; charset=utf-8"
        return _respond(start_response, "200 OK", target.read_bytes(), content_type, head_only)

    # --- Admin HTML Auth & Dashboard ---
    if route in ("/admin/login", "/admin/login/"):
        if method in ("GET", "HEAD"):
            if _authenticate_request(environ):
                return _redirect(start_response, "/admin")
            return _respond(start_response, "200 OK", render_admin_login(), "text/html; charset=utf-8", head_only)
        if method == "POST":
            try:
                form = _parse_json_or_form(environ)
            except ValueError as exc:
                return _respond(start_response, "400 Bad Request", render_admin_login(str(exc)), "text/html; charset=utf-8")
            username = form.get("username", "")
            password = form.get("password", "")
            if _check_credentials(username, password):
                token = _sign_session(username.strip())
                return _redirect(start_response, "/admin", extra_headers=[_session_cookie_header(token)])
            return _respond(
                start_response,
                "401 Unauthorized",
                render_admin_login("Username atau password salah."),
                "text/html; charset=utf-8",
            )

    if route in ("/admin/logout", "/admin/logout/") and method == "POST":
        return _redirect(start_response, "/admin/login", extra_headers=[_session_cookie_header("", clear=True)])

    if route in ("/admin", "/admin/") and method in ("GET", "HEAD"):
        if not _authenticate_request(environ):
            return _redirect(start_response, "/admin/login")
        edit_slug = (qs.get("edit") or [""])[0]
        notice = (qs.get("notice") or [""])[0]
        return _respond(
            start_response,
            "200 OK",
            render_admin_dashboard(edit_slug=edit_slug, notice=notice),
            "text/html; charset=utf-8",
            head_only,
        )

    if route in ("/admin/posts", "/admin/posts/") and method == "POST":
        if not _authenticate_request(environ):
            return _redirect(start_response, "/admin/login")
        try:
            form = _parse_json_or_form(environ)
            post = save_post(
                POSTS_DIR,
                title=form.get("title", ""),
                content=form.get("content", ""),
                slug=form.get("slug", ""),
                summary=form.get("summary", ""),
                post_date=form.get("date", "") or None,
                tags=form.get("tags", ""),
            )
        except ValueError as exc:
            return _respond(
                start_response,
                "400 Bad Request",
                render_admin_dashboard(notice=str(exc), is_error=True),
                "text/html; charset=utf-8",
            )
        return _redirect(start_response, f"/admin?notice={quote(f'Tersimpan: /posts/{post.slug}')}")

    if route.startswith("/admin/posts/") and route.endswith("/delete") and method == "POST":
        if not _authenticate_request(environ):
            return _redirect(start_response, "/admin/login")
        slug = route.removeprefix("/admin/posts/").removesuffix("/delete").strip("/")
        deleted = delete_post(POSTS_DIR, slug)
        msg = f"Post '{slug}' dihapus." if deleted else f"Post '{slug}' tidak ditemukan."
        return _redirect(start_response, f"/admin?notice={quote(msg)}")

    # --- JSON API (for AI Agents & Automation) ---
    if route == "/api/login" and method == "POST":
        try:
            data = _parse_json_or_form(environ)
        except (ValueError, json.JSONDecodeError) as exc:
            return _respond_json(start_response, {"ok": False, "error": str(exc)}, "400 Bad Request")

        username = data.get("username", "")
        password = data.get("password", "")
        if not _check_credentials(username, password):
            return _respond_json(start_response, {"ok": False, "error": "Invalid credentials"}, "401 Unauthorized")

        token = _sign_session(username.strip())
        return _respond_json(
            start_response,
            {"ok": True, "username": username.strip(), "token": token, "expires_in": SESSION_TTL_SECONDS},
            "200 OK",
            extra_headers=[_session_cookie_header(token)],
        )

    if route in ("/api/posts", "/api/posts/"):
        if method == "GET":
            posts = [p.to_dict(include_content=False) for p in list_posts(POSTS_DIR)]
            return _respond_json(start_response, {"posts": posts})
        if method == "POST":
            if not _authenticate_request(environ):
                return _respond_json(start_response, {"ok": False, "error": "Unauthorized"}, "401 Unauthorized")
            try:
                data = _parse_json_or_form(environ)
                post = save_post(
                    POSTS_DIR,
                    title=data.get("title", ""),
                    content=data.get("content", ""),
                    slug=data.get("slug", ""),
                    summary=data.get("summary", ""),
                    post_date=data.get("date", "") or None,
                    tags=data.get("tags", ""),
                )
            except (ValueError, json.JSONDecodeError) as exc:
                return _respond_json(start_response, {"ok": False, "error": str(exc)}, "400 Bad Request")
            return _respond_json(
                start_response,
                {"ok": True, "post": post.to_dict(), "url": f"/posts/{post.slug}/"},
                "201 Created",
            )

    if route.startswith("/api/posts/"):
        slug = route.removeprefix("/api/posts/").strip("/")
        if "/" in slug or not slug:
            return _respond_json(start_response, {"ok": False, "error": "Invalid slug"}, "400 Bad Request")

        if method == "GET":
            post = get_post(POSTS_DIR, slug)
            if not post:
                return _respond_json(start_response, {"ok": False, "error": "Not found"}, "404 Not Found")
            return _respond_json(start_response, {"ok": True, "post": post.to_dict()})

        if method in ("PUT", "PATCH"):
            if not _authenticate_request(environ):
                return _respond_json(start_response, {"ok": False, "error": "Unauthorized"}, "401 Unauthorized")
            try:
                data = _parse_json_or_form(environ)
                existing = get_post(POSTS_DIR, slug)
                post = save_post(
                    POSTS_DIR,
                    title=data.get("title") or (existing.title if existing else ""),
                    content=data.get("content") or (existing.content if existing else ""),
                    slug=slug,
                    summary=data.get("summary") if "summary" in data else (existing.summary if existing else ""),
                    post_date=data.get("date") or (existing.date if existing else None),
                    tags=data.get("tags") if "tags" in data else (list(existing.tags) if existing else None),
                )
            except (ValueError, json.JSONDecodeError) as exc:
                return _respond_json(start_response, {"ok": False, "error": str(exc)}, "400 Bad Request")
            return _respond_json(start_response, {"ok": True, "post": post.to_dict(), "url": f"/posts/{post.slug}/"})

        if method == "DELETE":
            if not _authenticate_request(environ):
                return _respond_json(start_response, {"ok": False, "error": "Unauthorized"}, "401 Unauthorized")
            if not delete_post(POSTS_DIR, slug):
                return _respond_json(start_response, {"ok": False, "error": "Not found"}, "404 Not Found")
            return _respond_json(start_response, {"ok": True, "deleted": slug})

    if route.startswith("/api/"):
        return _respond_json(start_response, {"ok": False, "error": "Not found"}, "404 Not Found")
    return _respond(start_response, "404 Not Found", render_404(), "text/html; charset=utf-8", head_only)


app = application


def main() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Running at http://localhost:{port}  (Admin: http://localhost:{port}/admin)")
    with make_server(host, port, application) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
