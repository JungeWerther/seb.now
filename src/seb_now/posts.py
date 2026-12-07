"""Blog posts: rows in `public.links` (origin='local') that carry a slug
and a full markdown body, rendered to a static page per post at build
time. Content lives in the database, not in this repo - publishing a post
means inserting a links row directly, not committing a file.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from html import escape
from pathlib import Path
from typing import TypedDict

from seb_now.auth import get_unauthenticated_client
from seb_now.brand import current_brand, with_brand
from seb_now.constants import BRAND_NAME_PLACEHOLDER
from seb_now.db_types import Table
from seb_now.pwa import with_icon_links
from seb_now.rows import select, validated
from seb_now.sanitize import content_security_policy, is_safe_slug, render_markdown, safe_http_url
from seb_now.theme import with_theme_css

MARKDOWN_EXTENSIONS = ["extra", "sane_lists"]
# Post pages run no script at all.
POST_CSP = content_security_policy(script_src=[], connect_src=[])


class PostRow(TypedDict):
    slug: str | None
    title: str
    description: str | None
    image_url: str | None
    body_markdown: str | None
    created_at: str


@dataclass(frozen=True)
class Post:
    slug: str
    title: str
    date: str
    description: str
    body_html: str
    image: str | None = None

    @property
    def url(self) -> str:
        return f"{current_brand().origin}/posts/{self.slug}/"


def post_from_link(link: PostRow) -> Post | None:
    """The link's post, or None unless it has a body and a slug that's a plain path segment."""
    slug, body = link["slug"], link["body_markdown"]
    if slug is None or body is None or not is_safe_slug(slug):
        return None
    return Post(
        slug=slug,
        title=link["title"],
        date=datetime.fromisoformat(link["created_at"]).date().isoformat(),
        description=link["description"] or "",
        image=safe_http_url(link["image_url"]),
        body_html=render_markdown(body, MARKDOWN_EXTENSIONS),
    )


def load_posts() -> list[Post]:
    response = (
        get_unauthenticated_client()
        .table(Table.LINKS)
        .select(select(PostRow))
        .eq("origin", "local")
        .not_.is_("slug", "null")
        .not_.is_("body_markdown", "null")
        .order("created_at", desc=True)
        .execute()
    )
    return [post for link in validated(PostRow, response.data) if (post := post_from_link(link))]


@with_brand
@with_icon_links
@with_theme_css
def render_post(post: Post) -> str:
    og_image_tag = f'<meta property="og:image" content="{escape(post.image)}">' if post.image else ""
    cover_tag = f'<img class="cover" src="{escape(post.image)}" alt="" loading="lazy">' if post.image else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <meta http-equiv="Content-Security-Policy" content="{escape(POST_CSP)}">
  <title>{escape(post.title)} — {BRAND_NAME_PLACEHOLDER}</title>
  <!--__ICON_LINKS__-->
  <meta name="description" content="{escape(post.description)}">
  <meta property="og:type" content="article">
  <meta property="og:title" content="{escape(post.title)}">
  <meta property="og:description" content="{escape(post.description)}">
  <meta property="og:url" content="{escape(post.url)}">
  {og_image_tag}
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,400..800&display=swap" rel="stylesheet">
  <style>
    /*__THEME_CSS__*/
    :root {{ color-scheme: light dark; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      max-width: 680px;
      margin: 2rem auto;
      padding: 0 1rem;
      line-height: 1.6;
      background: var(--bg);
      color: var(--fg);
    }}
    a.back {{ color: var(--positive); text-decoration: none; font-size: 0.9rem; }}
    a.back:hover {{ text-decoration: underline; }}
    .cover {{
      width: 100%;
      max-height: 220px;
      object-fit: cover;
      border-radius: var(--block-radius);
      display: block;
      margin: 1rem 0;
    }}
    .byline {{ color: var(--muted); font-size: 0.85rem; margin: 0.3rem 0 2rem; }}
    h1 {{ margin-bottom: 0.3rem; font-family: 'Bricolage Grotesque', sans-serif; }}
    article img {{ max-width: 100%; border-radius: var(--block-radius); }}
    article pre {{ overflow-x: auto; padding: 0.8rem; background: rgba(128, 128, 128, 0.12); border-radius: var(--block-radius); }}
    article code {{ font-size: 0.9em; }}
    /* Blocks (theme.css): square, outlined, extruded. */
    :where(.cover, article pre) {{ border: var(--block-edge); box-shadow: var(--extrusion); }}
    :where(article pre) {{ --depth: calc(var(--block-depth) / 2); }}
  </style>
</head>
<body>
  <a class="back" href="/">&larr; {BRAND_NAME_PLACEHOLDER}</a>
  {cover_tag}
  <h1>{escape(post.title)}</h1>
  <p class="byline">{escape(post.date)}</p>
  <article>
{post.body_html}
  </article>
</body>
</html>
"""


def write_posts(posts: Sequence[Post], output_dir: Path) -> None:
    for post in posts:
        post_dir = output_dir / "posts" / post.slug
        post_dir.mkdir(parents=True, exist_ok=True)
        (post_dir / "index.html").write_text(render_post(post))
