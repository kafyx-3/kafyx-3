"""Minimal file-based Markdown blog storage and safe renderer (zero dependencies)."""

from __future__ import annotations

import html
import re
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


@dataclass
class Post:
    slug: str
    title: str
    date: str
    summary: str
    content: str
    created_at: str = ""
    tags: tuple[str, ...] = ()

    def to_dict(self, include_content: bool = True) -> dict:
        data = {
            "slug": self.slug,
            "title": self.title,
            "date": self.date,
            "summary": self.summary,
            "created_at": self.created_at,
            "tags": list(self.tags),
            "read_time": estimate_read_time(self.content),
        }
        if include_content:
            data["content"] = self.content
        return data


def parse_tags(raw: str | list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    if not raw:
        return ()
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    seen: list[str] = []
    for item in items:
        clean = re.sub(r"\s+", " ", str(item).strip().lower())
        if clean and len(clean) <= 28 and clean not in seen:
            seen.append(clean)
    return tuple(seen[:6])


def estimate_read_time(markdown_text: str) -> str:
    words = len(re.findall(r"\S+", markdown_text))
    minutes = max(1, round(words / 200))
    return f"{minutes} min read"


def slugify(text: str) -> str:
    s = text.strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-")
    return s or "untitled"


def validate_slug(slug: str) -> str:
    cleaned = slug.strip().lower()
    if not SLUG_RE.match(cleaned) or len(cleaned) > 100:
        raise ValueError("Invalid slug: use lowercase letters, numbers, and hyphens only.")
    return cleaned


def _parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    text = raw.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text.strip()

    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text.strip()

    meta: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            meta[key.strip().lower()] = val.strip().strip('"').strip("'")
    body = text[end + 5 :].strip()
    return meta, body


def _format_frontmatter(post: Post) -> str:
    safe_title = post.title.replace("\n", " ").strip()
    safe_summary = post.summary.replace("\n", " ").strip()
    safe_date = post.date.replace("\n", " ").strip()
    created_line = f"created_at: {post.created_at.strip()}\n" if post.created_at else ""
    tags_line = f"tags: {', '.join(post.tags)}\n" if post.tags else ""
    return (
        f"---\n"
        f"title: {safe_title}\n"
        f"date: {safe_date}\n"
        f"{created_line}"
        f"{tags_line}"
        f"summary: {safe_summary}\n"
        f"---\n\n"
        f"{post.content.strip()}\n"
    )


def _file_timestamp(path: Path, created_at: str) -> float:
    if created_at:
        try:
            iso = created_at.strip().replace("Z", "+00:00")
            return datetime.fromisoformat(iso).timestamp()
        except ValueError:
            pass
    try:
        res = subprocess.run(
            ["git", "log", "--diff-filter=A", "-1", "--format=%ct", "--", str(path)],
            cwd=str(path.parent.parent),
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        out = res.stdout.strip()
        if out.isdigit():
            return float(out)
    except Exception:
        pass
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def list_posts(posts_dir: Path) -> list[Post]:
    if not posts_dir.is_dir():
        return []
    entries: list[tuple[tuple[str, float, str], Post]] = []
    for path in posts_dir.glob("*.md"):
        slug = path.stem.lower()
        if not SLUG_RE.match(slug):
            continue
        post = get_post(posts_dir, slug)
        if post is not None:
            ts = _file_timestamp(path, post.created_at)
            entries.append(((post.date[:10], ts, post.slug), post))
    entries.sort(key=lambda item: item[0], reverse=True)
    return [post for _, post in entries]


def get_post(posts_dir: Path, slug: str) -> Post | None:
    try:
        safe_slug = validate_slug(slug)
    except ValueError:
        return None
    target = (posts_dir / f"{safe_slug}.md").resolve()
    root = posts_dir.resolve()
    if not target.is_relative_to(root) or not target.is_file():
        return None

    meta, body = _parse_frontmatter(target.read_text(encoding="utf-8"))
    return Post(
        slug=safe_slug,
        title=meta.get("title") or safe_slug.replace("-", " ").title(),
        date=meta.get("date") or date.today().isoformat(),
        summary=meta.get("summary") or _extract_summary(body),
        content=body,
        created_at=meta.get("created_at", ""),
        tags=parse_tags(meta.get("tags", "")),
    )


def save_post(
    posts_dir: Path,
    title: str,
    content: str,
    slug: str | None = None,
    summary: str | None = None,
    post_date: str | None = None,
    tags: str | list[str] | None = None,
) -> Post:
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Title is required.")
    clean_content = content.strip()
    if not clean_content:
        raise ValueError("Content is required.")

    final_slug = validate_slug(slug if slug and slug.strip() else slugify(clean_title))
    final_date = (post_date or date.today().isoformat()).strip()
    final_summary = (summary.strip() if summary and summary.strip() else _extract_summary(clean_content))

    existing = get_post(posts_dir, final_slug)
    created_at = (
        existing.created_at
        if existing and existing.created_at
        else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    post = Post(
        slug=final_slug,
        title=clean_title,
        date=final_date,
        summary=final_summary,
        content=clean_content,
        created_at=created_at,
        tags=parse_tags(tags),
    )

    posts_dir.mkdir(parents=True, exist_ok=True)
    target = (posts_dir / f"{final_slug}.md").resolve()
    root = posts_dir.resolve()
    if not target.is_relative_to(root):
        raise ValueError("Invalid target path.")

    target.write_text(_format_frontmatter(post), encoding="utf-8")
    return post


def delete_post(posts_dir: Path, slug: str) -> bool:
    try:
        safe_slug = validate_slug(slug)
    except ValueError:
        return False
    target = (posts_dir / f"{safe_slug}.md").resolve()
    root = posts_dir.resolve()
    if not target.is_relative_to(root) or not target.is_file():
        return False
    target.unlink()
    return True


def _extract_summary(markdown_text: str) -> str:
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(("#", "```", ">", "-", "*")):
            plain = re.sub(r"`([^`]+)`", r"\1", stripped)
            plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", plain)
            plain = re.sub(r"[*_~]+", "", plain)
            return plain[:150] + ("..." if len(plain) > 150 else "")
    return ""


def _render_inline(text: str) -> str:
    escaped = html.escape(text)
    tokens: list[str] = []

    def stash(html_snippet: str) -> str:
        tokens.append(html_snippet)
        return f"\x00TOK{len(tokens) - 1}\x00"

    escaped = re.sub(r"`([^`]+)`", lambda m: stash(f"<code>{m.group(1)}</code>"), escaped)

    def render_image(match: re.Match[str]) -> str:
        alt, url = match.group(1), match.group(2).strip()
        if not re.match(r"^(https?://|/)", url, re.IGNORECASE):
            return alt
        return stash(f'<img src="{url}" alt="{alt}" loading="lazy" />')

    escaped = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", render_image, escaped)

    def render_md_link(match: re.Match[str]) -> str:
        label, url = match.group(1), match.group(2).strip()
        if not re.match(r"^(https?://|/|mailto:)", url, re.IGNORECASE):
            return label
        return stash(f'<a href="{url}" target="_blank" rel="noopener noreferrer">{label}</a>')

    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", render_md_link, escaped)

    def render_bare_url(match: re.Match[str]) -> str:
        url = match.group(0)
        trailing = ""
        while url and url[-1] in ".,;:!?)":
            trailing = url[-1] + trailing
            url = url[:-1]
        return stash(f'<a href="{url}" target="_blank" rel="noopener noreferrer">{url}</a>') + trailing

    escaped = re.sub(r"https?://[^\s<]+", render_bare_url, escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)

    for idx, token in enumerate(tokens):
        escaped = escaped.replace(f"\x00TOK{idx}\x00", token)
    return escaped


def render_markdown(markdown_text: str) -> str:
    """Render safe Markdown subset (headings, code fences, ol/ul lists, quotes, paragraphs)."""
    lines = markdown_text.replace("\r\n", "\n").splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = re.sub(r"[^a-zA-Z0-9_-]", "", stripped[3:].strip())
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            cls = f' class="lang-{lang}"' if lang else ""
            out.append(f"<pre><code{cls}>{html.escape(chr(10).join(code_lines))}</code></pre>")
            continue

        # Horizontal rule
        if re.match(r"^([-*_])\1{2,}$", stripped):
            out.append("<hr />")
            i += 1
            continue

        # Markdown table
        if (
            "|" in stripped
            and i + 1 < n
            and re.match(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$", lines[i + 1].strip())
        ):
            def split_row(row_str: str) -> list[str]:
                inner = row_str.strip().strip("|")
                return [_render_inline(cell.strip()) for cell in inner.split("|")]

            headers = split_row(lines[i])
            i += 2
            body_rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                body_rows.append(split_row(lines[i]))
                i += 1
            thead = "".join(f"<th>{h}</th>" for h in headers)
            tbody = "".join(
                "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>"
                for row in body_rows
            )
            out.append(f'<div class="table-wrap"><table><thead><tr>{thead}</tr></thead><tbody>{tbody}</tbody></table></div>')
            continue

        # Headings
        heading_match = re.match(r"^(#{1,3})\s+(.+)$", stripped)
        if heading_match:
            level = len(heading_match.group(1))
            tag = f"h{min(level + 1, 4)}"
            out.append(f"<{tag}>{_render_inline(heading_match.group(2))}</{tag}>")
            i += 1
            continue

        # Blockquote
        if stripped.startswith("> "):
            quote_lines: list[str] = []
            while i < n and lines[i].strip().startswith("> "):
                quote_lines.append(_render_inline(lines[i].strip()[2:]))
                i += 1
            out.append(f"<blockquote>{'<br />'.join(quote_lines)}</blockquote>")
            continue

        # Unordered list
        if re.match(r"^[-*]\s+", stripped):
            items: list[str] = []
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                item_text = re.sub(r"^[-*]\s+", "", lines[i].strip())
                items.append(f"<li>{_render_inline(item_text)}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                item_text = re.sub(r"^\d+\.\s+", "", lines[i].strip())
                items.append(f"<li>{_render_inline(item_text)}</li>")
                i += 1
            out.append(f"<ol>{''.join(items)}</ol>")
            continue

        # Paragraph
        para_lines: list[str] = []
        while i < n:
            cur = lines[i].strip()
            if (
                not cur
                or cur.startswith("```")
                or cur.startswith("> ")
                or re.match(r"^([-*_])\1{2,}$", cur)
                or re.match(r"^#{1,3}\s+", cur)
                or re.match(r"^[-*]\s+", cur)
                or re.match(r"^\d+\.\s+", cur)
            ):
                break
            para_lines.append(_render_inline(cur))
            i += 1
        out.append(f"<p>{'<br />'.join(para_lines)}</p>")

    return "\n".join(out)
