"""Which site the pages are built for, and where its name goes on them (brand.py)."""

import base64
import hashlib
import html
import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import OPENFEED, SEB_NOW

from seb_now import brand as brand_module
from seb_now.brand import Brand, Brands, brands_from, site_brands
from seb_now.connect import render_connect
from seb_now.consent import render_consent
from seb_now.constants import (
    BRAND_HEAD_PLACEHOLDER,
    BRAND_NAME_PLACEHOLDER,
    BRAND_ORIGIN_PLACEHOLDER,
    BRAND_TAIL_PLACEHOLDER,
)
from seb_now.db_types import SiteBrandsRow
from seb_now.llms import render_llms_txt
from seb_now.posts import Post, render_post
from seb_now.pwa import write_pwa
from seb_now.site import render

TEMPLATES = Path(brand_module.__file__).parent / "templates"
PAGE_TEMPLATES = ("index.html", "consent.html", "connect.html")
FILLED_BY_WITH_BRAND = (
    BRAND_NAME_PLACEHOLDER,
    BRAND_HEAD_PLACEHOLDER,
    BRAND_TAIL_PLACEHOLDER,
    BRAND_ORIGIN_PLACEHOLDER,
)
SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S)
NOT_SHOWN = re.compile(r"<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->", re.S)
POST = Post(slug="hello", title="Hello", date="2026-12-03", description="", image=None, body_html="<p>hi</p>")


def _row(host: str, site_id: str, name: str, *, primary: bool, owner: str | None = None) -> SiteBrandsRow:
    return {
        "host": host,
        "is_primary": primary,
        "site_id": site_id,
        "name": name,
        "owner_id": owner,
        "icon_path": None,
        "banner_path": None,
    }


SEB = "00000000-0000-4000-8000-0000000000aa"

ROWS = [
    _row("www.openfeed.dev", "b", "openfeed.dev", primary=False),
    _row("seb.now", "a", "seb.now", primary=True, owner=SEB),
    _row("openfeed.dev", "b", "openfeed.dev", primary=True),
    _row("www.seb.now", "a", "seb.now", primary=False, owner=SEB),
]


def test_each_site_comes_once_with_its_primary_host_first() -> None:
    brands = brands_from(ROWS, "openfeed.dev")
    assert brands.sites == (
        Brand(site_id="a", name="seb.now", hosts=("seb.now", "www.seb.now")),
        Brand(site_id="b", name="openfeed.dev", hosts=("openfeed.dev", "www.openfeed.dev"), accounts=True),
    )
    assert brands.default.name == "openfeed.dev"
    assert brands.default.origin == "https://openfeed.dev"


def test_only_a_site_no_one_owns_opens_accounts() -> None:
    by_name = {brand.name: brand for brand in brands_from(ROWS, "openfeed.dev").sites}
    assert by_name["openfeed.dev"].accounts
    assert not by_name["seb.now"].accounts
    assert by_name["openfeed.dev"].script_value()["accounts"] is True
    assert not brands_from([], "example.test").default.accounts


def test_the_default_is_the_site_serving_the_default_host_by_any_of_its_hosts() -> None:
    assert brands_from(ROWS, "www.seb.now").default.name == "seb.now"


def test_a_default_host_no_site_serves_is_named_by_itself_and_has_no_manifest_of_its_own() -> None:
    brands = brands_from([], "example.test")
    assert brands.default == Brand(site_id="", name="example.test", hosts=("example.test",))
    assert brands.sites == ()


def test_incomplete_rows_are_left_out() -> None:
    rows = [*ROWS, {**_row("x.test", "c", "x", primary=True), "name": None}]
    assert [site.name for site in brands_from(rows, "seb.now").sites] == ["seb.now", "openfeed.dev"]


@pytest.mark.parametrize(
    ("name", "head", "tail"),
    [
        ("openfeed.dev", "openfeed", "dev"),
        ("seb.now", "seb", "now"),
        ("a.b.c", "a.b", "c"),
        ("plain", "plain", ""),
        (".dev", ".dev", ""),
    ],
)
def test_the_wordmark_is_the_name_split_at_its_last_dot(name: str, head: str, tail: str) -> None:
    site = Brand(site_id="x", name=name, hosts=("x.test",))
    assert (site.head, site.tail) == (head, tail)


def test_the_build_reads_the_default_host_from_its_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response:
        def __init__(self, data: object) -> None:
            self.data = data

    class Query:
        def select(self, _columns: str) -> "Query":
            return self

        def execute(self) -> Response:
            return Response(ROWS)

    class Rpc:
        def execute(self) -> Response:
            return Response("seb.now")

    class Client:
        def table(self, _name: str) -> Query:
            return Query()

        def rpc(self, _name: str) -> Rpc:
            return Rpc()

    monkeypatch.setattr(brand_module, "get_unauthenticated_client", Client)
    monkeypatch.setenv("SITE_HOST", "openfeed.dev")
    assert brand_module.load_brands().default.name == "openfeed.dev"
    monkeypatch.delenv("SITE_HOST")
    assert brand_module.load_brands().default.name == "seb.now"


@pytest.mark.parametrize("template", PAGE_TEMPLATES)
def test_the_name_placeholders_are_never_inside_a_script(template: str) -> None:
    """with_brand fills them after the CSP has hashed the scripts."""
    for script in SCRIPT.findall((TEMPLATES / template).read_text()):
        assert not [placeholder for placeholder in FILLED_BY_WITH_BRAND if placeholder in script]


def _pages() -> dict[str, str]:
    return {
        "index": render([]),
        "consent": render_consent(),
        "connect": render_connect(),
        "post": render_post(POST),
        "llms.txt": render_llms_txt([]),
    }


def test_pages_built_for_openfeed_name_it_and_never_seb_now() -> None:
    with site_brands(Brands(default=OPENFEED, sites=(SEB_NOW, OPENFEED))):
        pages = _pages()
    for name, page in pages.items():
        shown = NOT_SHOWN.sub("", page)
        assert "seb.now" not in shown, name
        assert "openfeed.dev" in shown, name
        assert "__BRAND" not in page, name
    index = pages["index"]
    assert '<title data-brand-template="{name}">openfeed.dev</title>' in index
    assert 'aria-label="openfeed.dev" data-brand-label="name"' in index
    assert '<tspan fill="var(--fg)" data-brand="head">openfeed</tspan>' in index
    assert 'data-brand="tail">dev</tspan>' in index
    assert '<meta name="apple-mobile-web-app-title" content="openfeed.dev" data-brand-content="name">' in index
    assert pages["llms.txt"].startswith("# openfeed.dev\n")
    assert "https://openfeed.dev/mcp" in pages["llms.txt"]
    assert 'content="https://openfeed.dev/posts/hello/"' in pages["post"]


def test_a_name_is_escaped_where_the_build_puts_it() -> None:
    odd = Brand(site_id="x", name="<b>&.x", hosts=("x.test",))
    with site_brands(Brands(default=odd, sites=(odd,))):
        page = render_consent()
    assert "<b>&" not in NOT_SHOWN.sub("", page)
    assert "&lt;b&gt;&amp;" in page


SITE_BRANDS_VALUE = re.compile(r"(?:const SITE_BRANDS = |brandOf\()(\{.*?\})(?:;\n|, location\.hostname\))")


@pytest.mark.parametrize("render_page", [lambda: render([]), render_consent, render_connect])
def test_every_page_script_knows_every_site(render_page: Callable[[], str]) -> None:
    page = render_page()
    match = SITE_BRANDS_VALUE.search(page)
    assert match
    sites = json.loads(match.group(1))
    assert sites["fallback"]["name"] == "seb.now"
    assert [site["name"] for site in sites["sites"]] == ["seb.now", "openfeed.dev"]
    assert "function applyBrand" in page


def test_each_site_gets_its_own_manifest_and_the_default_the_plain_one(tmp_path: Path) -> None:
    with site_brands(Brands(default=OPENFEED, sites=(SEB_NOW, OPENFEED))):
        write_pwa(tmp_path, render([]))
    assert json.loads((tmp_path / "manifest.json").read_text())["name"] == "openfeed.dev"
    assert json.loads((tmp_path / SEB_NOW.manifest_path).read_text())["name"] == "seb.now"
    assert json.loads((tmp_path / OPENFEED.manifest_path).read_text())["short_name"] == "openfeed.dev"


MODULE_SCRIPT = re.compile(r'<script type="module">(.*?)</script>', re.DOTALL)
CSP = re.compile(r'http-equiv="Content-Security-Policy" content="([^"]*)"')


@pytest.mark.parametrize("render_page", [lambda: render([]), render_consent, render_connect])
def test_a_name_spelling_a_placeholder_leaves_the_hashed_script_alone(render_page: Callable[[], str]) -> None:
    sly = Brand(site_id="x", name="__BRAND_NAME__.x", hosts=("x.test",))
    with site_brands(Brands(default=SEB_NOW, sites=(SEB_NOW, sly))):
        page = render_page()
    script = MODULE_SCRIPT.search(page)
    csp = CSP.search(page)
    assert script and csp
    digest = base64.b64encode(hashlib.sha256(script.group(1).encode()).digest()).decode()
    assert f"'sha256-{digest}'" in html.unescape(csp.group(1))
    assert '"name": "__BRAND_NAME__.x"' in script.group(1)


@pytest.mark.parametrize(("name", "display"), [("openfeed.dev", "inline"), ("plain", "none"), (".dev", "none")])
def test_the_wordmark_dot_shows_only_when_the_name_splits(name: str, display: str) -> None:
    site = Brand(site_id="x", name=name, hosts=("x.test",))
    with site_brands(Brands(default=site, sites=(site,))):
        page = render([])
    assert f'<tspan fill="var(--positive)" display="{display}" data-brand-shown="tail">' in page
