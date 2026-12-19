"""Which site a page is for, and its name on the page.

One build serves every host in `site_hosts` (20261202120000_sites_and_concept_files.sql),
and a static site can't answer per host, so a page is built for one site, the
default, and its script switches to the site of the host it was opened on
(`frontend/src/brand.ts`) before the page shows. What can't run script (a link
preview, a search result) reads the default.

The default is the site serving `SITE_HOST` (the build's environment, since a
host is an address and addresses aren't code), else the one serving the host
federated handles live on (`fediverse_host()`).

Pages mark where the name goes twice: a placeholder the build fills with the
default (`with_brand`), and a `data-brand*` attribute the page script fills
with the host's site. The placeholders are outside every script, so filling
them after the CSP hash has been taken changes nothing it covers.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import reduce, wraps
from html import escape
from itertools import groupby
from operator import itemgetter
from pathlib import Path

from seb_now.auth import get_unauthenticated_client
from seb_now.constants import (
    BRAND_DOT_DISPLAY_PLACEHOLDER,
    BRAND_DOT_HIDDEN,
    BRAND_DOT_SHOWN,
    BRAND_HEAD_PLACEHOLDER,
    BRAND_JS_PLACEHOLDER,
    BRAND_NAME_PLACEHOLDER,
    BRAND_ORIGIN_PLACEHOLDER,
    BRAND_TAIL_PLACEHOLDER,
    BRAND_WORDMARK_SEPARATOR,
    FEDIVERSE_HOST_FUNCTION,
    MANIFESTS_DIR,
    SCRIPT_ELEMENT_PATTERN,
    SITE_BRANDS_PLACEHOLDER,
    SITE_HOST_ENV,
    SITE_ORIGIN_SCHEME,
)
from seb_now.db_types import SiteBrandsRow, Table
from seb_now.rows import select, validated
from seb_now.sanitize import compiled_script, script_json

BRAND_JS_PATH = Path(__file__).parent / "templates" / "brand.js"


@dataclass(frozen=True)
class Brand:
    """A site: its id, its name and the hosts serving it, primary first."""

    site_id: str
    name: str
    hosts: tuple[str, ...]
    # Whether the site opens real accounts (sign-in): a site no one owns
    # does (openfeed.dev); an owned one (seb.now) is its owner's and doesn't.
    accounts: bool = False

    @property
    def head(self) -> str:
        """The wordmark's bold part: the name up to its last dot ("openfeed")."""
        return self.name.rpartition(BRAND_WORDMARK_SEPARATOR)[0] or self.name

    @property
    def tail(self) -> str:
        """The wordmark's light part after the accent dot ("dev"), empty without one."""
        head, separator, tail = self.name.rpartition(BRAND_WORDMARK_SEPARATOR)
        return tail if separator and head else ""

    @property
    def origin(self) -> str:
        return f"{SITE_ORIGIN_SCHEME}{self.hosts[0]}"

    @property
    def manifest_path(self) -> str:
        return f"{MANIFESTS_DIR}/{self.site_id}.json"

    def script_value(self) -> dict[str, object]:
        """What the page script reads (brand.ts's `Brand`)."""
        return {"site_id": self.site_id, "name": self.name, "hosts": list(self.hosts), "accounts": self.accounts}

    @classmethod
    def unnamed(cls, host: str) -> Brand:
        """A host no site row names: called by the host itself, with no manifest of its own."""
        return cls(site_id="", name=host, hosts=(host,))


@dataclass(frozen=True)
class Brands:
    default: Brand
    sites: tuple[Brand, ...]

    def script_value(self) -> dict[str, object]:
        return {"fallback": self.default.script_value(), "sites": [brand.script_value() for brand in self.sites]}


def brands_from(rows: Iterable[SiteBrandsRow], default_host: str) -> Brands:
    """Each site once, its primary host first; the default is the site serving `default_host`."""
    complete = sorted(
        (row for row in rows if row["site_id"] and row["name"] and row["host"]),
        key=lambda row: (row["site_id"], not row["is_primary"], row["host"]),
    )
    sites = tuple(
        Brand(
            site_id=site_id,
            name=group[0]["name"] or "",
            hosts=tuple(row["host"] or "" for row in group),
            accounts=group[0]["owner_id"] is None,
        )
        for site_id, group in ((key, list(group)) for key, group in groupby(complete, key=itemgetter("site_id")))
    )
    default = next((brand for brand in sites if default_host in brand.hosts), Brand.unnamed(default_host))
    return Brands(default=default, sites=sites)


def load_brands() -> Brands:
    client = get_unauthenticated_client()
    rows = validated(SiteBrandsRow, client.table(Table.SITE_BRANDS).select(select(SiteBrandsRow)).execute().data)
    default_host = os.environ.get(SITE_HOST_ENV) or str(client.rpc(FEDIVERSE_HOST_FUNCTION).execute().data)
    return brands_from(rows, default_host)


_brands: ContextVar[Brands | None] = ContextVar("brands", default=None)


@contextmanager
def site_brands(brands: Brands) -> Iterator[None]:
    """Pages rendered inside this are built for `brands.default`."""
    token = _brands.set(brands)
    try:
        yield
    finally:
        _brands.reset(token)


def current_brands() -> Brands:
    """The sites pages rendered now know about; outside `site_brands`, none but an unnamed default."""
    return _brands.get() or Brands(default=Brand.unnamed(""), sites=())


def current_brand() -> Brand:
    return current_brands().default


def brand_fills(brand: Brand) -> Mapping[str, str]:
    """Each placeholder and what fills it for `brand`, escaped for HTML (a name is data)."""
    return {
        BRAND_NAME_PLACEHOLDER: escape(brand.name),
        BRAND_HEAD_PLACEHOLDER: escape(brand.head),
        BRAND_TAIL_PLACEHOLDER: escape(brand.tail),
        BRAND_ORIGIN_PLACEHOLDER: escape(brand.origin),
        BRAND_DOT_DISPLAY_PLACEHOLDER: BRAND_DOT_SHOWN if brand.tail else BRAND_DOT_HIDDEN,
    }


SCRIPT_ELEMENT = re.compile(SCRIPT_ELEMENT_PATTERN, re.DOTALL | re.IGNORECASE)


def fill_markup(page: str, fills: Mapping[str, str]) -> str:
    """`page` with every placeholder filled outside its scripts.

    The scripts are already hashed into the CSP, and a script's data (a site's
    name in `__SITE_BRANDS__`, say) may itself spell a placeholder, so they're
    left exactly as they are.
    """

    def filled(part: str) -> str:
        return reduce(lambda text, fill: text.replace(*fill), fills.items(), part)

    return "".join(part if index % 2 else filled(part) for index, part in enumerate(SCRIPT_ELEMENT.split(page)))


def brand_script_fills() -> Mapping[str, str]:
    """A page script's brand placeholders: brand.ts compiled, and every site."""
    return {
        BRAND_JS_PLACEHOLDER: compiled_script(BRAND_JS_PATH),
        SITE_BRANDS_PLACEHOLDER: script_json(current_brands().script_value()),
    }


def with_brand[**P](render: Callable[P, str]) -> Callable[P, str]:
    """Fill the page's brand placeholders with the default site's."""

    @wraps(render)
    def rendered(*args: P.args, **kwargs: P.kwargs) -> str:
        return fill_markup(render(*args, **kwargs), brand_fills(current_brand()))

    return rendered
