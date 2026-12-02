"""The sites-and-concept-files migration on Supabase's own Postgres image,
applied after the accounts migration it builds on (`is_permanent`,
`account_columns`), in a fresh database shaped like production's
(accounts_shape.sql plus sites_shape.sql: the entity and kind columns, the
settings helper and a stand-in for Supabase Storage's schema). Runs where
TEST_DATABASE_URL names such a server (CI's `db` job); skipped elsewhere.
"""

import json
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
from psycopg import errors, sql  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = [
    ROOT / "supabase" / "migrations" / name
    for name in ("20261029120000_accounts.sql", "20261202120000_sites_and_concept_files.sql")
]
SHAPES = [Path(__file__).with_name("accounts_shape.sql"), Path(__file__).with_name("sites_shape.sql")]
SERVER_URL = os.environ.get("TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(not SERVER_URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    name = f"sites_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(SERVER_URL, autocommit=True) as server:
        server.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    url = psycopg.conninfo.make_conninfo(SERVER_URL, dbname=name)
    try:
        with psycopg.connect(url, autocommit=True) as conn:
            for shape in SHAPES:
                conn.execute(shape.read_text())
        for migration in MIGRATIONS:
            with psycopg.connect(url) as conn:
                conn.execute(migration.read_text())
        yield url
    finally:
        with psycopg.connect(SERVER_URL, autocommit=True) as server:
            server.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name)))


@pytest.fixture
def db(url: str) -> Iterator["psycopg.Connection"]:
    with psycopg.connect(url) as conn:
        yield conn
        conn.rollback()


def user(conn: "psycopg.Connection", anonymous: bool = True) -> uuid.UUID:
    uid = uuid.uuid4()
    conn.execute("insert into auth.users (id, is_anonymous) values (%s, %s)", (uid, anonymous))
    conn.execute("insert into profiles (id) values (%s)", (uid,))
    return uid


def entity(conn: "psycopg.Connection", name: str, kind_path: str, owner: uuid.UUID | None) -> uuid.UUID:
    row = conn.execute(
        "insert into entities (name, kind_path, owner_id) values (%s, %s, %s) returning id",
        (name, kind_path, owner),
    ).fetchone()
    assert row
    return row[0]


@contextmanager
def acting_as(conn: "psycopg.Connection", who: uuid.UUID | None, role: str = "authenticated") -> Iterator[None]:
    conn.execute(sql.SQL("set local role {}").format(sql.Identifier(role)))
    claims = json.dumps({"sub": str(who), "role": role} if who else {"role": role})
    conn.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
    try:
        yield
    finally:
        if conn.info.transaction_status != psycopg.pq.TransactionStatus.INERROR:
            conn.execute("reset role")


def test_a_host_serves_a_site_and_the_brand_reads_its_files(db: "psycopg.Connection") -> None:
    seb = user(db, anonymous=False)
    site = entity(db, "seb.now", "entity.site", seb)
    db.execute("insert into site_hosts (host, site_id, is_primary) values ('seb.now', %s, true)", (site,))
    icon = f"{seb}/icon-abc123.png"
    db.execute(
        "insert into concept_files (entity_id, owner_id, role, path) values (%s, %s, 'icon', %s)", (site, seb, icon)
    )
    with acting_as(db, None, "anon"):
        rows = db.execute("select host, name, is_primary, icon_path, banner_path from site_brands").fetchall()
    assert rows == [("seb.now", "seb.now", True, icon, None)]


def test_a_host_only_serves_a_site(db: "psycopg.Connection") -> None:
    style = entity(db, "a style", "entity.style.layout", None)
    with pytest.raises(errors.RaiseException):
        db.execute("insert into site_hosts (host, site_id) values ('example.org', %s)", (style,))


def test_hosts_are_lowercase_domain_names(db: "psycopg.Connection") -> None:
    site = entity(db, "openfeed.dev", "entity.site", None)
    with pytest.raises(errors.CheckViolation):
        db.execute("insert into site_hosts (host, site_id) values ('https://OpenFeed.dev', %s)", (site,))


def test_one_primary_host_per_site(db: "psycopg.Connection") -> None:
    site = entity(db, "openfeed.dev", "entity.site", None)
    db.execute("insert into site_hosts (host, site_id, is_primary) values ('openfeed.dev', %s, true)", (site,))
    with pytest.raises(errors.UniqueViolation):
        db.execute("insert into site_hosts (host, site_id, is_primary) values ('www.openfeed.dev', %s, true)", (site,))


def test_readers_cannot_write_hosts(db: "psycopg.Connection") -> None:
    reader = user(db, anonymous=False)
    site = entity(db, "mine", "entity.site", reader)
    with acting_as(db, reader), pytest.raises(errors.InsufficientPrivilege):
        db.execute("insert into site_hosts (host, site_id) values ('mine.example', %s)", (site,))


def test_an_account_links_its_own_file_to_its_own_concept(db: "psycopg.Connection") -> None:
    owner = user(db, anonymous=False)
    site = entity(db, "mine", "entity.site", owner)
    with acting_as(db, owner):
        db.execute(
            "insert into concept_files (entity_id, role, path) values (%s, 'banner', %s)",
            (site, f"{owner}/banner-1.webp"),
        )
        assert db.execute("select owner_id from concept_files where entity_id = %s", (site,)).fetchone() == (owner,)


@pytest.mark.parametrize(
    "case",
    ["anonymous", "someone_elses_concept", "someone_elses_folder", "built_in_concept"],
)
def test_linking_is_refused(db: "psycopg.Connection", case: str) -> None:
    reader = user(db, anonymous=case == "anonymous")
    other = user(db, anonymous=False)
    owner_by_case = {"someone_elses_concept": other, "built_in_concept": None}
    site = entity(db, "a site", "entity.site", owner_by_case.get(case, reader))
    folder = other if case == "someone_elses_folder" else reader
    with acting_as(db, reader), pytest.raises(errors.InsufficientPrivilege):
        db.execute(
            "insert into concept_files (entity_id, role, path) values (%s, 'icon', %s)",
            (site, f"{folder}/icon.png"),
        )


def test_one_file_per_role(db: "psycopg.Connection") -> None:
    owner = user(db, anonymous=False)
    site = entity(db, "mine", "entity.site", owner)
    db.execute(
        "insert into concept_files (entity_id, owner_id, role, path) values (%s, %s, 'icon', %s)",
        (site, owner, f"{owner}/a.png"),
    )
    with pytest.raises(errors.UniqueViolation):
        db.execute(
            "insert into concept_files (entity_id, owner_id, role, path) values (%s, %s, 'icon', %s)",
            (site, owner, f"{owner}/b.png"),
        )


@pytest.mark.parametrize("path", ["not-a-folder.png", "{owner}/../x.png", "{owner}/a b.png"])
def test_paths_are_plain_names_under_a_folder(db: "psycopg.Connection", path: str) -> None:
    owner = user(db, anonymous=False)
    site = entity(db, "mine", "entity.site", owner)
    with pytest.raises(errors.CheckViolation):
        db.execute(
            "insert into concept_files (entity_id, owner_id, role, path) values (%s, %s, 'icon', %s)",
            (site, owner, path.format(owner=owner)),
        )


def test_uploads_go_only_into_an_accounts_own_folder(db: "psycopg.Connection") -> None:
    owner = user(db, anonymous=False)
    anonymous = user(db)
    with acting_as(db, owner):
        db.execute("insert into storage.objects (bucket_id, name) values ('concept-files', %s)", (f"{owner}/icon.png",))
    for who, folder in ((owner, uuid.uuid4()), (anonymous, anonymous)):
        db.execute("savepoint upload")
        with acting_as(db, who), pytest.raises(errors.InsufficientPrivilege):
            db.execute(
                "insert into storage.objects (bucket_id, name) values ('concept-files', %s)", (f"{folder}/icon.png",)
            )
        db.execute("rollback to savepoint upload")


def test_the_bucket_takes_small_raster_images_only(db: "psycopg.Connection") -> None:
    row = db.execute(
        "select public, file_size_limit, allowed_mime_types from storage.buckets where id = 'concept-files'"
    ).fetchone()
    assert row == (True, 2097152, ["image/png", "image/webp", "image/jpeg"])


def test_merging_an_anonymous_session_carries_its_files(db: "psycopg.Connection") -> None:
    assert db.execute("select count(*) from account_columns_missing").fetchone() == (0,)
    assert db.execute(
        "select strategy, conflict_keys from account_columns where tbl = 'public.concept_files'::regclass and col = 'owner_id'"
    ).fetchone() == ("move", ["entity_id,role"])


def test_merging_keeps_same_role_files_on_different_concepts(db: "psycopg.Connection") -> None:
    anonymous, account = user(db), user(db, anonymous=False)
    theirs, mine = entity(db, "theirs", "entity.site", anonymous), entity(db, "mine", "entity.site", account)
    db.execute(
        "insert into concept_files (entity_id, owner_id, role, path) values (%s, %s, 'icon', %s), (%s, %s, 'icon', %s)",
        (theirs, anonymous, f"{anonymous}/icon-a.png", mine, account, f"{account}/icon-b.png"),
    )
    db.execute("select merge_account(%s, %s)", (anonymous, account))
    rows = db.execute("select entity_id, owner_id from concept_files").fetchall()
    assert set(rows) == {(theirs, account), (mine, account)}


@pytest.mark.parametrize("table", ["site_hosts", "concept_files"])
@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_clients_cannot_truncate(db: "psycopg.Connection", table: str, role: str) -> None:
    assert db.execute("select has_table_privilege(%s, %s, 'truncate')", (role, f"public.{table}")).fetchone() == (
        False,
    )


def test_the_fediverse_host_is_the_site_origins(db: "psycopg.Connection") -> None:
    db.execute("insert into app_settings (key, value) values ('site_origin', 'https://openfeed.dev')")
    with acting_as(db, None, "anon"):
        assert db.execute("select fediverse_host()").fetchone() == ("openfeed.dev",)
