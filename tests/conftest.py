"""Every test renders inside a site: seb.now by default, with openfeed.dev beside it."""

from collections.abc import Iterator

import pytest

from seb_now.brand import Brand, Brands, site_brands

SEB_NOW = Brand(site_id="00000000-0000-4000-8000-000000000001", name="seb.now", hosts=("seb.now", "www.seb.now"))
OPENFEED = Brand(
    site_id="00000000-0000-4000-8000-000000000002",
    name="openfeed.dev",
    hosts=("openfeed.dev", "www.openfeed.dev"),
    accounts=True,
)


@pytest.fixture(autouse=True)
def brands() -> Iterator[Brands]:
    sites = Brands(default=SEB_NOW, sites=(SEB_NOW, OPENFEED))
    with site_brands(sites):
        yield sites
