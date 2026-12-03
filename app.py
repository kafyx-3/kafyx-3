#!/usr/bin/env python3
"""Simple zero-dependency WSGI Python portfolio for kafyx-3.

Runs locally with `python3 app.py` and deploys directly to PythonAnywhere via WSGI.
"""

from __future__ import annotations

import html
import mimetypes
import os
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

_FILE_DIR = Path(__file__).resolve().parent
BASE_DIR = _FILE_DIR if (_FILE_DIR / "templates").is_dir() else Path.cwd()
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

PROFILE = {
    "name": "kafyx-3",
    "github_label": "github.com/kafyx-3",
    "github_url": "https://github.com/kafyx-3",
    "roles": [
        ("Web Dev", "PHP, Laravel, Vue"),
        ("Backend & Scraping", "Python, PHP, Playwright"),
        ("Cyber Security", "Web Pentester, Reverse Engineer"),
    ],
}


def render_index() -> bytes:
    template = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
    roles_html = "\n".join(
        f'        <li><span class="role">{html.escape(role)}</span>'
        f'<span class="sep">—</span>'
        f'<span class="stack">{html.escape(stack)}</span></li>'
        for role, stack in PROFILE["roles"]
    )
    rendered = (
        template.replace("{{NAME}}", html.escape(PROFILE["name"]))
        .replace("{{STYLE}}", css)
        .replace("{{ROLES}}", roles_html)
        .replace("{{GITHUB_URL}}", html.escape(PROFILE["github_url"]))
        .replace("{{GITHUB_LABEL}}", html.escape(PROFILE["github_label"]))
    )
    return rendered.encode("utf-8")


def _respond(
    start_response: Callable,
    status: str,
    body: bytes,
    content_type: str,
    head_only: bool = False,
) -> list[bytes]:
    headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
    ]
    start_response(status, headers)
    return [b"" if head_only else body]


def application(environ: dict, start_response: Callable) -> Iterable[bytes]:
    """PEP 3333 WSGI entry point (compatible with PythonAnywhere)."""
    method = environ.get("REQUEST_METHOD", "GET").upper()
    if method not in ("GET", "HEAD"):
        return _respond(start_response, "405 Method Not Allowed", b"Method Not Allowed", "text/plain; charset=utf-8")

    head_only = method == "HEAD"
    route = environ.get("PATH_INFO", "/")
    if route in ("/api/index", "/api/index.py"):
        qs_path = parse_qs(environ.get("QUERY_STRING", "")).get("path")
        if qs_path and qs_path[0]:
            route = qs_path[0]

    if route in ("/", "/index.html", "/api/index", "/api/index.py"):
        body = render_index()
        return _respond(start_response, "200 OK", body, "text/html; charset=utf-8", head_only)

    if route.startswith("/static/"):
        rel_path = route.removeprefix("/static/").lstrip("/")
        target = (STATIC_DIR / rel_path).resolve()
        static_root = STATIC_DIR.resolve()
        if not target.is_relative_to(static_root) or not target.is_file():
            return _respond(start_response, "404 Not Found", b"Not Found", "text/plain; charset=utf-8", head_only)

        content_type, _ = mimetypes.guess_type(str(target))
        content_type = content_type or "application/octet-stream"
        if content_type.startswith("text/"):
            content_type += "; charset=utf-8"

        body = target.read_bytes()
        return _respond(start_response, "200 OK", body, content_type, head_only)

    return _respond(start_response, "404 Not Found", b"Not Found", "text/plain; charset=utf-8", head_only)


# Alias supaya kompatibel juga dengan template WSGI default Flask di PythonAnywhere
app = application


def main() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Running at http://localhost:{port}")
    with make_server(host, port, application) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
