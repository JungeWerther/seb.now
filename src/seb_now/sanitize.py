"""Guards for database strings rendered into HTML at build time.

`html.escape` covers text and attribute contexts but not URL schemes
(`javascript:` survives escaping), HTML produced by markdown, or JSON
embedded in a <script>. The Content-Security-Policy built here is the
backstop if one of these is ever missed: no inline script runs unless its
hash is listed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import markdown
import nh3

from seb_now.constants import (
    GOOGLE_FONTS_FILE_ORIGIN,
    GOOGLE_FONTS_STYLESHEET_ORIGIN,
    POST_SLUG_PATTERN,
    SAFE_URL_SCHEMES,
    SELF_SOURCE,
    SUPABASE_JS_URL,
)

PAGE_SCRIPT_PATTERN = re.compile(r'<script type="module">(.*?)</script>', re.DOTALL)
_SCRIPT_JSON_ESCAPES = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026", "\u2028": "\\u2028", "\u2029": "\\u2029"}


def safe_http_url(url: str | None) -> str | None:
    if not url:
        return None
    scheme = urlsplit(url.strip()).scheme.lower()
    return url if scheme in SAFE_URL_SCHEMES else None


def render_markdown(text: str, extensions: list[str]) -> str:
    return nh3.clean(markdown.markdown(text, extensions=extensions))


def is_safe_slug(slug: str) -> bool:
    return re.fullmatch(POST_SLUG_PATTERN, slug) is not None


def script_json(value: object) -> str:
    """JSON for a JS literal inside an inline <script>: can't close the tag."""
    return re.sub("[<>&\u2028\u2029]", lambda m: _SCRIPT_JSON_ESCAPES[m.group()], json.dumps(value))


def script_hash(script: str) -> str:
    digest = hashlib.sha256(script.encode()).digest()
    return f"'sha256-{base64.b64encode(digest).decode()}'"


def content_security_policy(
    *,
    script_src: list[str],
    connect_src: list[str],
    worker_src: list[str] | None = None,
    manifest_src: list[str] | None = None,
) -> str:
    """The policy; `worker_src`/`manifest_src` are only stated for a page that
    registers a service worker or links a manifest (else `default-src` refuses both)."""
    optional = {"worker-src": worker_src, "manifest-src": manifest_src}
    directives = {
        "default-src": ["'none'"],
        "script-src": script_src or ["'none'"],
        "connect-src": connect_src or ["'none'"],
        "img-src": [SELF_SOURCE, "https:", "data:"],
        "style-src": ["'unsafe-inline'", GOOGLE_FONTS_STYLESHEET_ORIGIN],
        "font-src": [GOOGLE_FONTS_FILE_ORIGIN],
        "base-uri": ["'none'"],
        "form-action": ["'none'"],
        **{name: sources for name, sources in optional.items() if sources},
    }
    return "; ".join(f"{name} {' '.join(sources)}" for name, sources in directives.items())


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


# Only the page's own inline script (by hash) and the one supabase-js file may
# run script, so markup that slips past escaping still can't execute.
# An installable page (the index) may also load its own service worker and
# manifest, from its own origin only.
def page_csp(html: str, supabase_url: str, *, installable: bool = False) -> str:
    scripts = PAGE_SCRIPT_PATTERN.findall(html)
    own_origin = [SELF_SOURCE] if installable else None
    return content_security_policy(
        script_src=[*(script_hash(script) for script in scripts), SUPABASE_JS_URL],
        connect_src=[_origin(supabase_url)] if supabase_url else [],
        worker_src=own_origin,
        manifest_src=own_origin,
    )


def compiled_script(path: Path) -> str:
    """A compiled frontend script to inline into the page's module script.

    It's our own code, not data, but it must still not be able to close the
    `<script>` it lands in.
    """
    code = path.read_text()
    if "</script" in code.lower():
        raise ValueError(f"{path} contains </script and can't be inlined")
    return code
