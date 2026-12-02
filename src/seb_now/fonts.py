"""The site's typeface, served from seb.now itself rather than a font CDN.

A page that loaded Google Fonts sent every reader's address to Google before
they could choose anything, so the files ship with the site instead:
`fonts/*.woff2` (Bricolage Grotesque, SIL OFL 1.1, `fonts/OFL.txt`) are copied
to `dist/fonts/` by `write_fonts`, and `with_font_faces` fills a page's
placeholder with their `@font-face` rules (`fonts/fonts.css`) and a preload of
the Latin file, which nearly every page needs. The service worker precaches
them (`font_paths`), so the installed app has its typeface offline.
"""

from functools import cache
from pathlib import Path
from shutil import copyfile

from seb_now.constants import FONT_FILE_GLOB, FONT_PRELOAD_FILE, FONTS_PATH
from seb_now.head import filling

FONTS_DIR = Path(__file__).parent / "fonts"
FONT_FACES_PATH = FONTS_DIR / "fonts.css"
FONT_FACES_PLACEHOLDER = "<!--__FONT_FACES__-->"


@cache
def font_files() -> tuple[Path, ...]:
    """The font files the site serves, in a stable order."""
    return tuple(sorted(FONTS_DIR.glob(FONT_FILE_GLOB)))


def font_paths() -> tuple[str, ...]:
    """Where each font file is served, site-relative."""
    return tuple(f"/{FONTS_PATH}/{file.name}" for file in font_files())


@cache
def font_faces() -> str:
    """The head tags: a preload of the Latin file and the `@font-face` rules."""
    return (
        f'<link rel="preload" href="/{FONTS_PATH}/{FONT_PRELOAD_FILE}" as="font" type="font/woff2" crossorigin>\n'
        f"  <style>\n{FONT_FACES_PATH.read_text()}  </style>"
    )


with_font_faces = filling(FONT_FACES_PLACEHOLDER, font_faces)


def write_fonts(output_dir: Path) -> list[Path]:
    """Copy the font files to `output_dir/fonts/`."""
    target = output_dir / FONTS_PATH
    target.mkdir(parents=True, exist_ok=True)
    return [copyfile(file, target / file.name) for file in font_files()]
