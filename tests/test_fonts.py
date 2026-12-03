"""The typeface is served from seb.now itself: no page reaches a font CDN."""

import re
from pathlib import Path

import pytest

from seb_now.consent import render_consent
from seb_now.constants import FONT_PRELOAD_FILE, FONTS_PATH
from seb_now.fonts import FONT_FACES_PATH, FONT_FACES_PLACEHOLDER, font_files, font_paths, write_fonts
from seb_now.posts import Post, render_post
from seb_now.pwa import precached_paths
from seb_now.site import render

FONT_URL = re.compile(r'url\("([^"]+)"\)')
THIRD_PARTY_FONT_HOSTS = ("fonts.googleapis.com", "fonts.gstatic.com")
POST = Post(slug="hello", title="Hello", date="2026-12-02", description="", image=None, body_html="<p>hi</p>")
PAGES = {
    "index": lambda: render([], supabase_url="https://example.supabase.co"),
    "consent": lambda: render_consent(supabase_url="https://example.supabase.co", supabase_anon_key="anon"),
    "post": lambda: render_post(POST),
}


def test_every_font_face_names_a_shipped_file_and_every_file_has_a_face() -> None:
    urls = FONT_URL.findall(FONT_FACES_PATH.read_text())
    assert sorted(urls) == sorted(font_paths())
    assert f"/{FONTS_PATH}/{FONT_PRELOAD_FILE}" in urls


@pytest.mark.parametrize("page", PAGES)
def test_pages_load_the_font_from_their_own_origin(page: str) -> None:
    html = PAGES[page]()
    assert FONT_FACES_PLACEHOLDER not in html
    assert not any(host in html for host in THIRD_PARTY_FONT_HOSTS)
    assert "@font-face" in html
    assert f'<link rel="preload" href="/{FONTS_PATH}/{FONT_PRELOAD_FILE}" as="font"' in html
    csp = re.search(r'Content-Security-Policy" content="([^"]*)"', html)
    assert csp is not None
    assert "font-src &#x27;self&#x27;" in csp.group(1)


def test_the_font_files_are_written_next_to_the_pages(tmp_path: Path) -> None:
    written = write_fonts(tmp_path)
    assert [path.name for path in written] == [file.name for file in font_files()]
    assert all(path.read_bytes() == file.read_bytes() for path, file in zip(written, font_files(), strict=True))


def test_the_service_worker_precaches_the_fonts() -> None:
    assert set(font_paths()) <= set(precached_paths())
