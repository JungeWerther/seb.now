# seb.now — project instructions

## What this is

`seb.now` — a news website. Currently scaffolded as a bare `uv`-managed
Python package (`src/seb_now`); no web framework has been chosen yet.

## Infrastructure: Supabase + DigitalOcean

**Storage — Supabase.** Project `seb-now`, ref `yoxrhqlzsqwfjmsjpari`, URL
`https://yoxrhqlzsqwfjmsjpari.supabase.co`. This is a dedicated project, so a
public-facing site's anon key never shares a database with private data.
Access it with the `mcp__Supabase__*` tools using that project ref; there is
no CLI/local Supabase link in this repo.

Schema: `profiles` / `links` / `votes` / `follows`, RLS enabled on all four
(policies scoped to `auth.uid()`), migrations versioned under
`supabase/migrations/`. **Migrations deploy from the `migrations` branch**: on every
push to it, after the test jobs pass, CI's `migrate` job runs
`scripts/migrate.py`, which applies each file whose version (its 14-digit
prefix) isn't in `supabase_migrations.schema_migrations`, oldest first, one
transaction per file together with its history row. The frontend deploys from
`main` (DigitalOcean deploy-on-push), so a schema change goes to `migrations`
first and is merged into `main` once it has applied; a PR without migrations
goes straight to `main`. Don't apply a repo migration by hand; if you ever must,
insert its history row with the file's own version. Two files may not share a
version (`tests/test_migrate.py`). Needs the `SUPABASE_CONNECTION_STRING` secret (the Session pooler connection string). `profiles` rows are auto-created by an
`auth.users` insert trigger. **Anonymous Sign-ins must be enabled in the
Supabase dashboard** (Authentication → Sign In / Providers) — no MCP tool
exposes that toggle, and votes/follows depend on it (RLS write access
without requiring a real signup).

The anon/publishable key is safe to expose (RLS is what protects the
data, not secrecy of that key) but is deliberately **not committed** to
this repo — `.env` is git-ignored here. It's kept in two places instead:
a local, untracked `.env` (`SUPABASE_URL` + `SUPABASE_ANON_KEY`) for local
dev/test, and GitHub Actions repository **variables** (not secrets, since
it isn't one) of the same names, which `.github/workflows/ci.yml` reads
for the integration test (falling back to a secret of the same name when
no variable is set). The static site itself (browser client, and
`site.py`'s build-time read) never uses `service_role` — every user
write goes through RLS as an authenticated (including anonymous) user.
The one exception is `service_role` inside the three ingestion Edge
Functions (see below) — server-side only, never shipped to a client.

**Ingestion — four Edge Functions, each on its own `pg_cron` schedule,
all inside the `seb-now` project itself**:

**Followed sources live in `public.sources`, not in code** — one row per
followed account/channel/feed (`kind`: `youtube_channel`, `mastodon_account`,
`web_feed` or `ical_feed`,
`identifier`, `label`, `enabled`), public-read, service_role-write. Following
or dropping a source is a row insert/update (`enabled = false` to pause), with
no redeploy. A check constraint validates `identifier` per kind (a
`UC…` channel id; `handle@instance` for Mastodon; an `https://` URL for
`web_feed`/`ical_feed`), because the ingest
functions build fetch URLs from it and a Mastodon instance becomes the request
host. Hacker News isn't a row: it is a single fixed API, and the function *is*
the source. TechCrunch is an ordinary `web_feed` row
(`20261018000100_techcrunch_web_feed.sql`), which retired its own
`techcrunch-ingest` function.

- `fediverse-ingest` (`0 */6 * * *`) — pulls recent public posts from the
  enabled `mastodon_account` rows in `sources` (currently
  `@DAIR@dair-community.social` for AI ethics/policy and
  `@colossal@mastodon.art` for contemporary art/visual culture — swapped
  in for `@blendernation@mastodon.online`, which turned out to read as
  3D-software tutorial news rather than art) via each instance's public
  REST API (no auth needed for public statuses — simpler and more
  stable than parsing raw ActivityPub outboxes, and every account on
  the list happens to be Mastodon). Upserts into `links` as
  `origin: 'fediverse'`, `onConflict: 'fediverse_post_uri'`,
  `POSTS_PER_ACCOUNT = 10`.
- `hn-ingest` (`15 */6 * * *`) — Hacker News's public Firebase API
  (`topstories.json` + `item/{id}.json`, no auth), top 25 stories.
- `web-feed-ingest` (`0 3-23/6 * * *`) — any site's own RSS 2.0 or Atom feed
  for the enabled `web_feed` rows in `sources` (TechCrunch's among them),
  latest `ITEMS_PER_FEED` items each, extracted with a small regex (not a
  full XML parser — the flat `<item>`/`<entry>` shape is stable and simple
  enough that a parser dependency isn't worth it), with each item's summary
  as `links.description`.
- `youtube-ingest` (`45 */6 * * *`) — each channel's public Atom feed
  (`youtube.com/feeds/videos.xml?channel_id=…`, no auth, latest 15 uploads)
  for the enabled `youtube_channel` rows in `sources` (currently Channel 5
  with Andrew Callaghan and no cap on god).
  Shorts (`/shorts/` links) are skipped. Videos upsert as `origin: 'feed'`
  with a canonical `watch?v=` url, `image_url` set to the video's
  `hqdefault.jpg` (letterboxed 4:3, which the 16:9 cover crop trims exactly),
  and `created_at` set to the upload date rather than ingest time, so a
  channel's backlog doesn't all rank as fresh. Each run then fills
  `links.author` with the uploading channel's `@handle` (from YouTube's oEmbed,
  which answers data-centre requests) for up to `AUTHOR_SWEEP_LIMIT` YouTube
  links still without one, whichever ingest added them. Deployed with
  `verify_jwt` on; its cron sends the same anon-key bearer as the others.

- `ical-ingest` (`20 1-23/6 * * *`) — public event calendars (iCalendar
  `.ics`) for the enabled `ical_feed` rows in `sources`, whose identifier is
  the calendar URL (Luma: `api.lu.ma/ics/get?entity=discover&id=discplace-…`
  for a city page, `entity=calendar&id=cal-…` for a community). Parsed by
  `_shared/ical.ts` (unfolding, TEXT escapes, UTC/TZID/floating/all-day times
  shown as Europe/Paris wall-clock dates; no RRULE expansion). Events not over
  and starting within `HORIZON_DAYS` become `origin: 'feed'` links to the
  event's own page (`URL`, else Luma's "Get up-to-date information at" line),
  with Luma's address and host lines stripped from the description and the
  page's `og:image` as cover; an event on several calendars is taken once. Its
  dates go straight to `link_events` (`labeled_by = 'ical'`, `p` 1, venue from
  `LOCATION`, replacing any non-manual rows), and `link_enrichment.events_at`
  is set so `event-extract` doesn't ask Jev about it.

**Blog posts** are how "your own submission" (the `origin: 'local'`
value that's existed in the schema since the start) actually gets
authored — as rows in `links` itself, not as files in this repo. Two
extra nullable columns exist for exactly this: `slug` (unique when set;
builds the post's static page path) and `body_markdown` (the full post
body). Publishing means inserting a `links` row directly (via the
Supabase MCP tools, bypassing RLS — there's no public write endpoint or
user-facing form, matching every other write path here) with `origin:
'local'`, a `slug`, `title`, `description`, optional `image_url`, and
`body_markdown` set, then triggering a DO redeploy so the static build
picks it up (neither a DB-only change nor a push to `main` triggers a
rebuild — every DO deployment is started manually).

`site.py` (`src/seb_now/posts.py`) queries `links` at build time for
every `origin: 'local'` row with a non-null `slug`/`body_markdown` and
renders each to a standalone static page — `dist/posts/<slug>/index.html`
— with its own `og:title`/`og:description`/`og:image` tags (so if a post
is ever itself shared into the fediverse, `fediverse-ingest`'s own
preview-image scraping picks it up the same way it would any other
site). The same row is also just a normal feed entry via `load_feed()`,
so a post is voteable, greyable-on-visit, and thumbnail-eligible with no
separate sync step. Markdown-to-HTML uses the `markdown` package
(`extra` + `sane_lists` extensions) rather than a hand-rolled parser,
unlike the ingest functions' regex extractors — correctly handling
nested lists, code fences, etc. isn't "simple regex-shaped" the way
RSS's flat `<item>`/`<title>`/`<link>` tags are.

An earlier version of this synced `posts/*.md` files from this repo via
a fourth edge function, `local-post-ingest`, on a `*/15 * * * *`
schedule — reverted because the content itself doesn't belong in the
repo. That function is still deployed (no MCP tool exposes deleting an
Edge Function) but its cron job has been unscheduled, so it's inert;
safe to ignore, or delete by hand from the Supabase dashboard.

`fediverse-ingest` also populates `links.image_url`: Mastodon's own
`status.card.image` when a card exists, else `fediverse-ingest` peeks at
the target page itself (5s timeout) for `og:image`, falling back to the
page's first `<img>`. `web-feed-ingest` and `hn-ingest` fetch each item's
linked page (5s timeout; not Ask HN threads) for its cover, since feeds
carry no images; a failed fetch leaves `image_url` out of the upsert so an
earlier cover is kept. Since those are arbitrary sites they only take a declared preview —
`og:image`, else `twitter:image` — never a first-`<img>` guess, so pages
without one stay imageless. YouTube doesn't serve `og:image` to those
data-centre fetches, so a `links` trigger (`links_fill_youtube_thumbnail`,
via `public.youtube_video_id(url)`) fills any YouTube video link saved
without an image with its `hqdefault.jpg` thumbnail, whichever ingest wrote
it. Because covers are hotlinked from third-party
sites, the page script removes any `.cover-link` whose image fails to load. Each article row has a
left favicon column (`FAVICON_URL_TEMPLATE`, DuckDuckGo's icon service,
falling back to the host's first letter); the domain, title row and — when
`image_url` is set — a clickable 16:9 cover image share the indented
column to its right, cover below the title. The domain line also carries
`links.author` when set (`domain_with_author` in `site.py`, `domainWithAuthor`
in the page script): a handle stands in for the domain (`@Channel5YouTube`;
the favicon still shows the platform), a display name follows it
(`youtube · Name`).
After it comes the post's date, `links.created_at` (`posted_label` in
`site.py`, `postedLabel` in the page script: "Sep 27", plus the year when it
isn't this year's, in UTC), in a `<time class="posted">` that stays in the
flex row even when empty, since it's what pushes the topic chips right.
`created_at` is the original publication date for YouTube and `web_feed`
links (the feed's `pubDate`/`published`); for the other ingests it's when the link
was first ingested.

Both upsert into `links` as `origin: 'feed'`, `onConflict: 'url'` (falling
back to the HN item's own discussion-page URL when a story has no
external `url`, e.g. Ask HN). `links.url` and `links.fediverse_post_uri`
both have plain (non-partial) unique indexes for this — note PostgREST's
`upsert(onConflict:)` can't resolve against a *partial* unique index
(Postgres won't infer the conflict target through an unstated `WHERE`),
which is why these are full indexes rather than e.g.
`... where fediverse_post_uri is not null` — harmless here since `NULL`
never collides with `NULL` under uniqueness anyway.

The four schedules are staggered 15 minutes apart (`:00`/`:15`/`:30`/`:45`)
so they don't all hit the DB/edge runtime at once.

`origin` has three values: `local` (a user's own submission — none yet;
no UI for it exists), `fediverse`, and `feed` (every other ingest). The
original TechCrunch/HN seed rows were hand-picked once via web search
before `hn-ingest`/`techcrunch-ingest` existed and were tagged `local`
for lack of a better bucket at the time; they've since been reclassified
to `feed` (same category, just picked by hand) rather than deleted,
since three of them already carried real votes and a delete+reingest
would have orphaned that history for no reason (their URLs simply
weren't in HN's/TechCrunch's *current* top lists at seed time, so a
plain re-run wouldn't have touched them).

**Topics — the recommender's label space.** `public.topics` is a
human-named taxonomy keyed by an `ltree` path (`ai.agents`,
`sports.football`), so `'ai' @> topic_id` selects a parent and all its
children without a recursive query. `description` is the definition a
classifier reads for each label. Links are tagged with leaf topics only,
in `public.link_topics` as fuzzy `p ∈ (0, 1]`, typically 1–3 per link;
`labeled_by` is `manual` (hand labels) or `jev` (the TypeSafe Jev
decision model, see below). Both tables are public-read, service_role-write.

**Automatic topic labels — `topic-label`.** An Edge Function labels every link
that has no `link_topics` rows yet (so hand labels are never touched), up to 60
per run, on its own `pg_cron` job (`55 */3 * * *`; URL and anon key read from
`app_settings`' `functions_url`/`anon_key` at run time). It walks the topic
tree top-down with Jev (`jev-1.13.0`, pinned; key from Vault as
`typesafe-ai-token` via `get_vault_secret`): each node is one Choice over its
children, with the topics' `name: description` as the options (the root adds
a "none of these"), and the 3 best paths are kept (beam search) by the
geometric mean of their edge probabilities, so a shallow and a deep leaf
compare fairly. The distinct leaves of the final beam scoring ≥ 0.5 become
`labeled_by = 'jev'` rows with `p` = that score. The state is only the
link's title, host and (when set) description. `POST {"link_ids": [...],
"dry_run": true}` returns labels without writing, for evaluation: on 60
hand-labelled links the top Jev label matched a hand label (same topic, or
one an ancestor of the other) for 46, any Jev label for 49, and the top-level
area for 52, at ~1,600 input tokens and 2 requests per link.
`functions/_shared/jev.ts` is a small typed System One client; given a
`JevLog` it records every call, failed ones too, in `public.jev_calls`
(service_role only: function, link, dry-run flag, state, questions, answers with
their full probabilities, model, tokens, attempts, duration, error), so
thresholds can be refitted without paying for the calls again. To undo:
`delete from link_topics where labeled_by = 'jev'`.

The `economy` branch is not hand-made: it is the full JEL classification
(Journal of Economic Literature, AEA — 1,015 codes), with JEL's own hierarchy as
the path (L41 → `economy.L.L4.L41`, three-digit codes are the leaves; a
"General"/"Other" heading is named after its parent so its chip reads alone).
`topics.jel_code` holds each JEL topic's code, and for hand-made topics outside
the branch the nearest JEL code (`business.cooperatives` → J54,
`politics.competition_antitrust` → K21), so economics coverage maps onto one
standard ontology. Tag an economics story with the JEL leaf, not also with a
hand-made topic mapped to the same code (that would count the vote twice).

`culture.styles` is the same idea for art and architecture styles: the Getty
Art & Architecture Thesaurus's Styles and Periods facet (its European styles and
international post-1945 movements, 605 concepts plus 39 `.general` leaves; peoples and regional cultures
left out), with AAT's own hierarchy as the path (Brutalist →
`culture.styles.post_1945_architecture_design.brutalist`) and `topics.aat_id`
holding each concept's AAT id (`20261017200000_aat_style_topics.sql`, QA: `node
tests/qa/styles_db.mjs <migration>`). A style is named in its -ism form when AAT has one
(Brutalism), and its description is AAT's scope note plus its other English
labels, so topic-label reads "New Brutalism" as the same leaf. A style with substyles also has a
`.general` leaf of its own name (`…fine_arts.cubist.general`, Cubism), since
only leaves are labelled.

What an article is *about* is a topic; *who* it is about is an entity.
`public.entities` (organisations: `kind` company/cooperative/nonprofit/public_body,
`country` ISO 3166-1, `wikidata_id`) carries each one's `nace_code` from
`public.nace_activities`, the full NACE Rev. 2.1 tree (EU activity
classification, 1,047 codes, `parent_code` links class → group → division →
section). NACE 2.1 separates platforms from the service they broker: a
ride-hailing app (NLCabs, Uber, a driver co-op) is 52.32 *intermediation for
passenger transportation*, a taxi operator 49.33. `public.link_entities` links
articles to the entities they cover. All three are public-read,
service_role-write; only look up a `wikidata_id` (never recall one), and leave
`nace_code` null rather than guess.

Entities aren't only organisations: `kind` also allows person, product, place,
event, work and other (`nace_code` stays for organisations). The
**`entity-extract`** Edge Function fills them from titles, on its own `pg_cron`
job (`*/5 * * * *`, up to 30 links a run, which takes a minute or two, so runs
don't overlap and links stay one at a time): `candidates.ts` proposes phrases (compromise's noun chunks,
whole and split at connecting words and possessives, plus capitalised runs, their
two-word windows and camel-case words; pronouns, leading number words and
phrases with a possessive inside dropped; known entity names the title contains
first, see below); one Jev request
per link asks of each whether it's a name, a concept or neither, and its kind;
names with p ≥ 0.8 are matched against existing entities by
`public.entity_candidates(phrase)` (trigram similarity on names and past
mention texts) — an exact name is taken, otherwise Jev picks one of the
candidates or "none", and none creates the entity. A name that a longer name
in the same pass contains or respells ("Pusateri" in "Drew Pusateri", "Sean
O'Kane"/"Sean O’Kane") is always asked, never taken on an exact match, with
those longer names as extra options; picking one gives it that name's entity,
so a page's short forms don't become entities of their own (a bare "Sarah"
would otherwise exact-match one global "Sarah" for every Sarah). A name the text
only ever says inside a longer name it also read ("Tokyo" in "Palais de Tokyo",
"Louis Vuitton" in "Fondation Louis Vuitton") is a fragment (`_shared/spans.ts`)
and never a mention of its own: if it meant the longer name's thing that is
already a mention, and if it didn't it isn't one. Before resolving, one more Jev
question asks of each longer name holding a fragment whether it is one name or
runs several things together ("Ledger Flex and Ledger Stax", "After World War
II"); a run-together name (p of "parts" ≥ `SPAN_PARTS_MIN_P`) gives way to its
parts, and every other fragment is dropped. Each result lists its `dropped`
names. The page pass counts the title's names as read whole and offers them as
longer names a page's short form can stand for (taking that entity). `POST
{"respan": true, "link_ids": [...], "batch": "<label>"}` re-reads mentions already
stored with the same rule and stages each drop as a `drop_mention` row in
`entity_edits` (see "Reversible graph edits"), applying nothing; with `"decide":
true` the eval also reports `mention_fragments`, mentions that are only part of a
labelled name, which its overlap-based precision counts as relevant. Links run one at a time so
a new entity is matchable by the next link. After the title, a second pass
reads the page the link points to (one question per phrase asks name-and-kind
at once), marked by `link_enrichment.page_entities_at`. `_shared/names.ts`
proposes the page's phrases, each with its sentence (ICU sentence breaks via
`Intl.Segmenter`), from four sources, most certain first: names the page
declares in its JSON-LD (`page.declared`: a Person, Organization, Place,
Event, Product or work it is about, not its author or publisher); known
entity names the text contains (`public.known_names(first_words)`, entities
whose first folded word is one of the page's capitalised words, matched word
by word, so a known name is found even opening a sentence or with a lowercase
word inside); runs of capitalised words joined across particles and split at
conjunctions; and such a run with a lowercase word in front that often opens
a name ("musée d'Orsay", "galerie Perrotin"). Instead of word lists, whether a
capital means anything is read from the corpus: `public.word_case_stats`
(per language and folded word, how often pages write it capitalised when it
isn't a sentence's first word; only prose lines of 8+ words, not headings) is
kept current by a trigger on `link_content` and read through
`public.word_case_rates(page_lang, words)`. A word lowercase mid-sentence
("Dès", "Pour", "After", "The") is dropped from a run's front, a word
capitalised wherever it stands ("Apple", "Paris") counts even opening a
sentence; month and weekday names come from `Intl.DateTimeFormat` for the page's
language. Numbers carry a name on ("Li 6", offered with and without),
initials join one ("C. Thi Nguyen"), camel-case words count as capitalised
("xAI"), and a known name inside a longer run ("Levin" in "Mylo Levin") isn't
offered alone. `_shared/hints.ts` loads both for a text. At most 80 phrases a
page. `POST {"eval": true}` scores the page pass's candidates (and with
`"decide": true` its mentions) against `public.entity_gold`, a hand-labelled set
of the names each sampled page's article contains (556 names on 41 pages,
service_role only), with timings per step and no writes. Against the regex
reader it replaced: mentions found 68% of labelled names exactly (was 60%), and
79% of mentions are labelled names or part of one (was 57%), from 20% fewer
phrases asked. Its mentions have
`link_entities.found_in = 'page'` (title ones `'title'`), and `related_links`
only counts title mentions. Jev's mentions land in
`link_entities` with `surface` (the text as written, which doubles as an
alias), `p` and `labeled_by = 'jev'`; hand rows default to `manual`, p 1.
`public.link_enrichment (link_id, topics_at, entities_at)` records when each
automatic step last ran on a link (service_role only), so `topic-label` and
`entity-extract` don't retry links that yielded nothing; both pick their next
links with `public.links_to_enrich(step, max_results)` (newest first over the
whole table; execute revoked from clients). Both functions share
`functions/_shared/jev.ts`.

**Events — `event-extract`.** What a link announces and when, from its own
page, with no per-site code; on its own `pg_cron` job (`4-59/10 * * * *`, up
to 10 links a run, only links `entity-extract` has done, since the venue is
picked among their place entities). Same split as the other steps: code
proposes, Jev only chooses. `_shared/page.ts` fetches the page, parses it into
a DOM (linkedom) and takes the article with Mozilla's Readability (Firefox's
reader view; when it finds none, the body without menus, headers, footers and
forms), split into sections at `<h1>`–`<h3>` headings or at paragraphs that
open with a bold title, which is how guides list their events; the cleaned text
lands in `public.link_content` (service_role only), written by
`entity-extract`'s page pass, which event-extract reads back
(`parseSections`) rather than fetching the page again.
schema.org `Event` JSON-LD is taken as is (`labeled_by = 'json_ld'`).
Otherwise `dates.ts` reads every date and range in the title, the feed
description (`web-feed-ingest` stores each item's summary in
`links.description`) and the page with chrono-node (French parser first on
French pages; numeric dates day first unless the page is `en-US`; a year left
out is the one nearest the link's date), each with its sentence. No date later
than the day before the link was published means no Jev call. Otherwise one
Jev request asks whether the page is one event, a listing or neither; each
date's role (the run, start, end, a day it's on, or other); the kind
(per section for a listing, whose heading becomes the event's `name`); and the
venue. For a single event, dates in the title/description win over page dates.
Rows go to `public.link_events` (public-read; `starts_on`/`ends_on` dates, an
open-ended run has no start, a one-day event no end, each dated session its
own row; `venue_entity_id`, `evidence`, `p`), and `link_enrichment.events_at`
marks the link. `POST {"link_ids": [...], "dry_run": true}` reports without
writing. Events aren't entities yet: a listing's headings are headlines, not
clean names, so merging them into `entities` (kind `event`) is a later step.

**Relations and properties — `relation-extract`, `property-extract`.** What a
link's title says entities do to each other, and what it says they are. Both run
on links `entity-extract` has done (title mentions only), on their own `pg_cron`
jobs (`2-59/10 * * * *` and `8-59/10 * * * *`). `relation-extract` asks one Jev
question per pair of a link's top `MAX_ENTITIES_PER_LINK` entities, choosing
among the 13 relations (`acquires` … `located_in`, directed ones offered both
ways round; `partners_with`/`competes_with` symmetric, stored subject < object)
those the pair's kinds allow, or none; a second question gives each claim's
`status` (stated, planned, called_off, disputed, ended). Claims land in
`public.entity_relations` (one row per link, so `entity_relation_summary` folds
them into a noisy-or `p` with first/last seen). `property-extract` finds the
words a title describes an entity with ("British AI neocloud Nscale",
`descriptors.ts`, compromise, no model call), asks Jev each word's facet (domain,
origin, stage, type, evaluation), merges neighbours of one facet and maps a domain
onto a topic; rows go to `public.entity_properties` (`entity_property_summary`).
Both tables are public-read, service_role-write; `link_enrichment.relations_at` /
`properties_at` mark the links done.

**Reversible graph edits and where places are**
(`20261017180000_entity_sense.sql`). Every judged change to the entity graph
goes through `public.entity_edits` (service_role only): `drop_mention` (a
mention that isn't one, "Tokyo" read out of "Palais de Tokyo"), `merge` (two
entities that are one), and `keep` / `part_of` (a record that two alike names
were judged different, or one a part of the other, so they aren't asked
again). Rows are staged (`status = 'staged'`, a `batch` label, `decided_by`
claude/jev/manual, a `reason`), reviewed, and applied one at a time with
`select public.apply_entity_edit(id)`, which stores a `snapshot` of every row it
touched; `public.undo_entity_edit(id)` puts them back exactly. A drop removes the
`link_entities` row and the label witnesses it left in `identity_witnesses`. A
merge repoints mentions, label witnesses, relations (self-loops between the two
go), properties, event venues, sources and child locations to the kept entity,
drops rows that would collide, keeps the old name as a `labeled_by = 'merge'`
label witness so it still resolves, fills the kept entity's empty fields, and
supersedes staged edits that are about the merged-away one (undo restores them).
Undo runs in reverse order of application (`applied_at` is `clock_timestamp()`):
it refuses while a later applied edit touched any entity this one changed (the
snapshot's `touched` list), and merges sharing an entity take advisory locks so
snapshots never go stale. A merge's undo also refuses when a change outside
`entity_edits` rests on it (`20261017220000_entity_undo_guards.sql`): a path it
would restore whose places moved since (`place_path_consistent`: each place a
path names must still have that path's prefix as its own), or a kept entity
enriched since (its metadata and Wikidata lookup state differ from the
snapshot's `into_after`, checked under a row lock). Preconditions are guard
expressions, `public.must(ok, message)` (raises unless `ok` is true) and
`public.refuse(bad, message)` (raises when `bad` is true), not `if … raise … end if`,
and undo dispatches on `op` to `restore_mention` / `unmerge_entity` as apply does
(`20261020130000_entity_edit_guards.sql`). Nothing applies an edit automatically; the
`/entity-sense` and `/entity-resolution` skills stage batches for review. Where a
place is lives in `entities.place_path`, an ltree of entity labels (`e` + `seq`,
since uuids aren't labels) from the outermost place in, so Palais de Tokyo is
`e<France>.e<Paris>.e<16e>.e<Palais>`, never derived from its name; null until
placed, `place_labeled_by` wikidata/jev/manual, GiST-indexed. "Is it in Tokyo?"
is `public.place_within(place, container)`, one `@>`; `public.place_ancestors`
and `public.place_parent` read the path back. Paths are written only through
`public.set_place_parent(entity, parent, labeled_by)` (service_role), which
checks the parent is a place, refuses a cycle (a parent already under the
entity), rewrites everything inside the moved place, and serializes writers
with an advisory lock. A merge moves what was inside the merged-away place into
the kept one, and a kept entity with no place takes the other's parent.
`entities.wikidata_checked_at` / `wikidata_p` record when an entity was last
looked up on Wikidata, and `public.places_to_resolve(max_results)` lists the
places never looked up, most mentioned first. QA: `tests/qa`, `npm run sense`
(drop and merge each undone to an identical database, placed merges, undo
ordering within a transaction, containment, place and cycle checks).

**The entity index — `index-snapshot` + `index_diff`.** So the page can match
entity names and run filter queries itself (no request per keystroke or query),
it keeps a copy of the entity index: every mentioned entity's name and kind, and
which links mention it (`20261016210000_entity_index.sql`). Rows are counted by a
`seq` identity column on `links`, `entities` and `link_entities`. The
**`index-snapshot`** Edge Function (`9-59/10 * * * *`) builds a new snapshot only
when `gen` moved on since the latest one, or when something was added and the
latest is older than `INDEX_SNAPSHOT.MAX_AGE_MS` (an hour) or over
`INDEX_SNAPSHOT.MAX_NEW_PAIRS` (1,000) mentions behind — pages catch up from it
with `index_diff`, which carries nothing past 2,000 mentions asked from
`INDEX_DIFF_OVERLAP` (500) below the watermark, so that cap must stay under
1,500; otherwise it does nothing. It calls `public.index_snapshot()` (service_role
only), delta-encodes it (`_shared/index_snapshot.ts`, which documents the format;
keep the page's decoder in sync), gzips it and uploads it to the public `index`
Storage bucket as `snapshots/<gen>-<l>-<e>-<p>.json.gz`, a new name each time so
the CDN can cache it for a year, then records it in `public.index_state` and
keeps the newest 3. `public.index_diff(link_seq, entity_seq, pair_seq)` (public)
returns what was added past a watermark (mentions, their links' minutes, new or
mentioned entities), plus the current `gen`, watermark, kinds and latest
snapshot. **Removals and changes ride the diff too**
(`20261018000300_index_changes.sql`, QA: `tests/qa`, `npm run index`): deleting a
mention, an entity or a link, moving a mention to another entity (folding
duplicates) or renaming or re-kinding an entity writes the keys it touched to
`public.index_changes` (statement triggers with transition tables; an upsert
that only rewrites a mention's `p` doesn't count), and
`index_diff(link_seq, entity_seq, pair_seq, change_seq)` answers each key past
the page's change watermark (`wm.c`, also in the snapshot) with its present
state: `pairs`/`entities` for what exists, `unpairs`/`gone_entities`/`gone_links`
for what doesn't. Answering with the present, not the history, makes a diff
idempotent, so it is asked from `INDEX_DIFF_OVERLAP` below the watermark like
additions; entities nothing mentions are left out, as in a snapshot. Each
logging trigger bumps gen (taking `index_state`'s row lock) *before* allocating
a change seq, so loggers allocate one transaction at a time and no watermark can
pass a change that commits later; keep that order in any new logging trigger.
Those triggers still bump `index_state.gen`, for pages from before the log (which
reload on it) and for `index-snapshot`'s rebuild rule; a page with `wm.c` goes by
`index_state.reset_gen` instead, the gen of the last bump the log can't carry —
any gen update made outside those triggers (`index_state_reset` tells them apart
by a transaction-local `seb.index_change` setting), such as `undo_entity_edit`
restoring rows under their old seqs. A copy below `reset_gen`, over 2,000 new
mentions or 2,000 changes behind, or with `wm.c` below
`index_state.changes_pruned_seq` reloads the snapshot (one of at least
`reset_gen`), asking the database directly until one exists. The log keeps its
newest 10,000 changes, pruned by `index_snapshot_published`. Without
`change_seq` the diff is the old additions-only one.

A user's preference is derived, not stored: the
`public.user_topic_preferences` view (`security_invoker`, so RLS on
`votes`/`link_topics` applies) gives per `(voter_id, topic_id)` the
`likes`/`dislikes` sums of `p` over their up/downvoted links and
`alpha = 1 + likes`, `beta = 1 + dislikes`. Each vote also counts toward
every ancestor of the labelled topic (`ai.agents` feeds `ai`), so a
never-voted leaf can fall back to its parent. No time decay yet. Not
built yet: the client Thompson-sampling `θ ~ Beta(alpha, beta)` per
topic and ranking links by `Σ θ·p`.
`site.py` embeds each link's `link_topics` in the build-time feed query
and renders the top `ARTICLE_TOPIC_CHIPS` (by `p`) leaf-topic names as
chips side by side, right-aligned on the domain line (vertically centred
with it and the favicon); untagged links show none.
Every row also shows its top `ARTICLE_ENTITY_CHIPS` entities (by `p`) as
filled chips at the bottom left of the post footer, opposite the score and
reply button; the build embeds `link_entities` for this and the page's
`FEED_SELECT` fetches them with their `kind`, which the focused view lists.
While a page of links loads into the list (not one replacing links already
showing), `FEED_SKELETON_ROWS` pulsing placeholder rows (`#feed-skeletons`,
rendered by `site.py` after the list) show below it.

**Contributed topics.** The taxonomy grows from users, through the signed-in
MCP tools (below), but never by writing `topics` directly — a topic's
`description` is classifier input, so it's a prompt-injection surface.
`public.topic_proposals` holds proposals: a full `topic_id` one level under an
existing topic (the generated `parent_id` FKs into `topics`), at most three
levels deep, each segment `[a-z0-9_]{2,32}`, one open proposal per path, ≤5
open per user, name/description/rationale length-checked in the DB.
`topic_proposal_examples` are the links the proposer says belong in it, and
`topic_proposal_endorsements` are other users' endorsements (not your own).
All three are public-read; writes are column-granted and RLS-scoped to the
caller. **Acceptance is by hand**: `select public.accept_topic_proposal('<id>')`
(or `reject_topic_proposal`), `security definer` with `execute` revoked from
clients, run via the Supabase MCP. Accepting inserts the topic with
`topics.proposed_by` crediting the proposer and turns the examples into
`manual` `link_topics` labels; labels already on the parent (which may have
been a leaf until then) are left as they are.

`public.link_topic_suggestions` are a user's own labels for a link (leaf
topics only, enforced by trigger). They count **only for their author**: in
`user_topic_preferences` and `ranked_feed`, a user's suggestion replaces the
shared `link_topics` label for the same link and topic, and adds to it
otherwise; nobody else's ranking reads them. Public-read, so they can later be
promoted once trusted.

**Feed pagination, ranking and search.** The build pre-renders only the newest
`FEED_PAGE_SIZE` links (constants.py, injected into the page script along
with `ARTICLE_TOPIC_CHIPS`/`FAVICON_URL_TEMPLATE`) for a fast first paint; the
page script then replaces them with the **ranked feed** once its first page
arrives, and fetches further pages as you scroll (infinite scroll via an
`IntersectionObserver` on `#feed-sentinel`, no page numbers). Ranking is the
`public.ranked_feed(as_of, page_offset, page_size)` SQL function (security
invoker, so `auth.uid()` is the viewer):
`rank = taste * (1 + ups) / (2 + ups + downs) * 0.5 ^ (age_hours / 24)`
(age capped at 1000 days, since 0.5 raised to a years-old YouTube upload's age
underflows a double and Postgres errors rather than rounding to 0) —
`taste` is the viewer's p-weighted mean topic score over the link's topics (their
`topic_overrides` score if they set one, else the `user_topic_preferences` one) (a never-voted topic falls back to its nearest scored ancestor, then 0.5; labels are `link_topics` plus the viewer's own `link_topic_suggestions`;
untagged links are 0.5), `ups`/`downs` are everyone's votes on the link, and
freshness halves every 24h. It returns `(link_id, rank)` pages; the client
then loads those links by id with `FEED_SELECT` and sorts them into rank order.
Pages are offset-based against an `as_of` fixed when the feed starts, so ages
don't shift between pages; votes can still move a link between pages, so the
client skips ids it has already shown. If `ranked_feed` fails, the pre-rendered
links stay and the feed carries on newest-first. It ranks every link on each
call — fine at hundreds of links, needs a precomputed score or a recency cut-off
before tens of thousands. The My Algorithm overlay spells this formula out in
plain words in a code block; keep the two in sync.

Scrolling back up (`DOCK_ACTIONS_REVEAL_PX` since the last scroll down, and
past `DOCK_ACTIONS_MIN_SCROLL_Y`) reveals a row of round icon buttons
(`#dock-actions`) right-aligned above the search bar, fading in; scrolling down
`DOCK_ACTIONS_HIDE_PX` fades it out, and it stays tappable until fully gone.
`#dock-actions` must set `pointer-events: auto` itself, since `#search-dock`
turns them off. The first, back-to-top (`#back-to-top`, a large accent-tinted
square), takes a tap from `pointerdown`/`pointerup` (moved less than
`SWIPE_CAPTURE_SLOP_PX`) rather than `click` — during a momentum scroll a touch
only stops the scroll and never produces a click — and scrolls to the top and restarts the
feed with a fresh `as_of` (the current search, if any, from its newest result),
keeping the old list until the new first page arrives.

Search is server-side and goes through `feed_query` (below), which matches with
`public.link_search_hits(search)` (security invoker; returns every matching link
with a relevance `score` and the `matched_entities` that pulled it in or boosted
it). A link matches when it matches the full-text query on `links.fts` — a stored
generated `tsvector` with a GIN index over title (weight A), host (B) and
description (C), English and French stemmed lexemes plus unstemmed `simple` ones,
all through `fold_text`, queried with `websearch_to_tsquery` (so "quoted phrases",
`-exclude` and `or` work) — or is tagged with an entity whose folded name is the
whole query (so "tsmc" finds links that never say "TSMC"), or holds every typed
word in `fold_text(search_text)` (the old rule, kept as the partial-word
fallback). An entity named by just one of several words ("openai" in "openai
agents") only boosts links that already match. The score is `ts_rank_cd` +
`0.3 * p` per tagged entity (halved when not in the title) + 0.02 for the
substring fallback, times a mild recency boost (`0.75 + 0.25 * 0.5 ^
(age_days / 60)`). `public.search_links(q, max_results, page_offset)` (the MCP's)
is the same hits, best first.

**The search box is also a query: `query-parse` + `feed_query`.** What's typed
is read for a sort order, a topic and search words, e.g. "latest on ai agents"
→ newest first, `ai.agents`, no words; "top openai news" → most upvoted,
search "openai". On every keystroke the page matches the text against the whole
topic list (loaded once on first focus, `matchTopics`: a finished word matches
a topic-name word exactly or as its singular/plural, the word still being typed
also by prefix, stopwords skipped) and shows the best matches as dashed chips
in `#query-chips` above the search bar. When a word is finished (a space), on
Enter, or after `QUERY_PARSE_PAUSE_MS` mid-word, the page first reads the query
itself (`localRead`): order words (`QUERY_SORT_WORDS`), filler
(`QUERY_FILLER_WORDS`), the most specific topic whose whole name is typed, and
words no topic name contains as search words. That reading is applied at once.
If every finished word is placed that way it's final and Jev isn't asked (most
queries: "latest on ai agents", "top openai news", "football"); a word still
being typed that could become a topic word just waits. Only when a finished
word could be part of some topic ("climate change") does the page also POST
the text and up to 8 matched topic ids to the **`query-parse`** Edge Function (`verify_jwt` on,
anon/session bearer via `functions.invoke`). Code proposes, Jev only chooses:
one Jev request asks for the sort (`for_you`/`latest`/`top`/`discussed`), which
candidate topic is meant (or none), and each word's role (sort, topic, search,
filler); the search words are what's left. Topics are looked up by id, so the
page's input never becomes an option's text; text is capped at 120 chars and
12 words. Answers are stored in `public.query_readings` (key: lowercased text +
candidate ids; service_role only), shared by every reader, so a query anyone
has had read is free for everyone after (plus a per-isolate and per-page copy). ~1,000–1,400
input tokens and ~1.2s per read. Jev's reading replaces the chips (filled: the
sort, `topic …`, `search "…"`), and the feed becomes
`public.feed_query(sort, topic, search, as_of, page_offset, page_size, entities, required)`
(security invoker; `for_you` is `ranked_feed`'s rank, `latest` newest with the
links the caller has seen last (see "Seen links"), `top`
net votes, `discussed` reply count; `topic` filters to it and its children;
with search words only `link_search_hits(search)`'s links match — see above;
`public.fold_text` is `lower(unaccent(…))`, so "cinema" finds "Cinéma" — and
`for_you` then orders them by relevance `score` instead of `ranked_feed`'s
rank), unless the reading is the same as
the feed already showing; a correction swaps the list only once its first page
has arrived. Entities are suggested alongside topics: after
`QUERY_ENTITY_PAUSE_MS` without typing, the page sends its `queryWords` (the
last one as `partial` while still being typed) to
`public.match_entities(words, partial, max_results)` (security invoker; a name
word matches a typed word exactly, as its singular/plural, or by prefix for the
partial one, accents ignored via `unaccent`; at least half the name's words must
match, not counting little words like "of"/"the"/"de", so "juggalos" suggests
"Gathering of the Juggalos"; ranked by that share, then post count), and the
latest matches stay up until the next arrive. `runQuery` waits for them (the
same cached `match_entities` call) and `withEntities` splits them. An entity
whose whole name is typed (tagged in the box by `tagTokens`, longest names
first, whole words only) is **required**: it goes to `feed_query`'s `required`
(jsonb, one `{ids, words}` group per name, every same-named sense in `ids`),
its words leave the title search, and it shows as a filled `about …` chip.
Several required names are an AND: a link must satisfy every group, by
mentioning one of its ids (`link_entities`) or, for links not yet read by
`entity-extract`, by having all the name's words in `search_text`. The other
suggestions go to `entities`, which only reorders: matching links that mention
one of them come first, each group in the sort's own order. All of them have
their chips tinted `.shared`. Suggestion chips are links
(`/t/<path>`, `/e/<id>`, the kind drawn by CSS from `data-kind` so
`textContent` stays the name), so tapping one opens that topic's or entity's
page through the chip-link click handler rather than changing the search. If
`query-parse` fails or there are no credits, the page's own reading stays, with
the words it couldn't place searched for too. The matched words are also tagged in
place in the box (`renderSearchMarks`, run by `showQueryChips`): `#search-marks` is a
copy of the typed text laid out identically behind the transparent input, with the
text invisible and good matches wrapped in `<mark data-kind>` (a small kind label
above the word, drawn by CSS) — the reading's sort words and topic filled, then,
dashed, every name whose whole is typed. **A tag never picks a sense.** Every named
thing the box can read (the `match_entities` suggestions, the topic suggestions, the
kinds by label and path segment, the indexicals: `namedSenses`) goes into one
`lexicon` (`frontend/src/senses.ts`) keyed by its folded words, so a name keeps all its
senses, and `claimNames` places names longest first, whole words first. A name with
one sense is tagged as itself and opens its page; a name with several (Nightcall and
The Nightcall, the kind Event and an entity "Event") is one tag labelled with what
they share (`senseLabel`: "work ×2", "artifact ×3" from `commonKindPath`, "senses ×n"
across a topic and a kind) that opens `/s/<words>`, the term's page. The word still
being typed is a guess, not a reading: it only finishes a name (by prefix) when exactly
one name could take it, so "nightc" is Nightcall but "night", a prefix of Nightcall,
Nightwatch and Night Owl, is tagged as nothing (before this a prefix tagged whichever
suggestion came first, so "night" read as the song). A typed "event" is still the kind,
not the product "Éventail", since whole words go first. **A term's own page**,
`seb.now/s/<words>` (`focusTerm`, `setTermHref`, `TERM_PATH_PATTERN`), shows the words,
how many senses and their shared label in the kind band, each sense as a chip in its
section (kinds, entities and indexicals, topics) opening its own page, and below every
link about any of them: one `filter_links` term `{any: [...]}`, read locally when every
sense is a kind or an indexed entity. Kinds and entities are labelled with the level above them in the kind
tree (`public.kinds`, an `ltree` under `entity`, loaded once with the topics), not
the full ancestry: "company" reads `org`, an entity "Uber" `company` (its
`entities.kind_path`, fetched by id with the `match_entities` results). A label runs
past its word up to the next tag (`--label-room`), clipped with an ellipsis. It's scrolled with the input (`syncSearchMarks`) and never takes
pointer events. A tagged topic or entity is also tappable: `#search-links`, the same
copy again but above the input and see-through, holds just those words as `/t/<path>`
or `/e/<id>` links (with `data-name`, which the chip-link click handler prefers over
the typed text), so tapping one opens its page in place while a tap anywhere else
reaches the input; a kind links to its page (`/k/<path>`), an indexical to its
(`/i/<term>`), a name with several senses to its term's (`/s/<words>`) and a sort word to its order's (`/o/<sort>`). **Every tag opens a
page — CI enforces it** (`tests/test_search_marks_pages.py`): each tag `tagTokens`
builds carries `page: markPage(name, setXHref, id)`, `renderSearchMarks` never
leaves a tagged word as plain text, and every `set*Href` a tag names must build an
address with a `*_PATH_PATTERN` that `setupLinkPage` routes and its chip-link click
handler opens in place. A new kind of highlight therefore comes with a page of its
own, never a dead tag. A query that is nothing but a kind's name ("event", "events",
"public bodies": `typedKind`, a kind's label or path segment, singular or plural)
opens that kind's page on Enter instead of searching for the word, since the page
is that filter; while typing it stays a search, so the view never jumps mid-word. A query
made only of filters ("event paris", "events in paris") is the same idea for two
or more: as soon as the reading runs (`queryFilter` in `runQuery`, a word
still being typed only counting once it is a whole name; Enter reads the text
again with every word finished, replacing a reading still in flight),
`typedFilter` places every word as filler, a newest-first word,
part of a kind's name, or the whole name of a `match_entities` result (longer names first, a kind before an entity at the same
length; same-named entities are one filter, any of them), and if nothing is left
over and there are at least two filters, `applyFilter` swaps the search results
for `public.filter_links(filters jsonb, max_results, page_offset)`
(`20261016180000_filter_links.sql`, security invoker; `filters` is an array of
`{"kind": "<ltree path>"}` / `{"entities": [ids]}`, a link must pass all of them,
newest first, with the entities each filter matched as `entity_ids`). A filter
query with a sort word ("events in paris, new") lists the links the reader has
seen last, as the latest order does (see "Seen links";
`20261020140000_filter_links_seen_last.sql`): `typedFilter` starts its fold from
`Filter.seenLast()`, which has no local form (what a reader saw isn't in the
index), so it asks `filter_links(…, seen_last, as_of, before_seen)`, which pages
by `(seen, created_at, id)`; `filterKey` and `filterPageKey` carry the order and,
for seen-last, the feed's `as_of`. QA: `tests/qa`, `npm run seen-filter`. **Senses.** A typed term
stands for every sense it has at once (a superposition, in the MeTTa sense):
`typedFilter` groups every kind, indexical and entity named by the same words
into one filter, sent as `{"any": [sense, …]}` (a lone sense is sent bare), and
`filter_links` reads a filter as the disjunction of its senses and filters as a
conjunction, so ambiguity costs the sum of the senses, not the product, and
only constraints prune. A sense is `{"kind"}`, `{"entities"}`, `{"topic"}`,
`{"period": [from, to]}` or `{"indexical": term, "at" | "focus"}`;
`filter_sense` checks one and resolves an indexical. Entity names are unique
**per kind** (`entities_name_kind_key` on `lower(name), kind_path`), not
globally: the same words as another kind are another sense, and `entity-extract`
takes an exact match, or resolves a name it creates, only as the same kind.

**Indexicals** (`public.indexicals`: "tonight", "tomorrow", "this") are
expressions, not entities. Each has a character, a fixed rule from a context to
what it picks out: `context` 'time' reads the reader's local wall-clock time
(`at`, the page's `localNow()`), 'focus' reads the entity, kind or topic page the
search box was opened on (`queryContext`, set on the box's focus, since typing
leaves the page); `kind_path` is the kind of what it picks out (a Period for
tonight and tomorrow, any entity for "this"). A time indexical's rule is
offsets from the reader's day, `[d + starts_after, d + ends_after)` with
`d = (at - day_starts_at)::date` (`indexical_interval`): tonight 18:00–04:00, still
the night before until 04:00; tomorrow the next whole day. It keeps the links
with an event overlapping that interval (`link_event_range`: from `start_time`,
else `event_day_starts()` (06:00) on `starts_on` — a date with no time is that day's
waking hours — unbounded with no start, to the end of `ends_on`, else of
`starts_on`; a one-day event with a start time and no end lasts
`event_default_duration()`, 3 hours). An indexical alone ("tonight", "this") is
a filter too, and with a name ("tomorrow in belfast") the two are a conjunction. Each has a page, `/i/<term>` (`focusIndexical`, reusing the
kind head: what it picks out now and its count via `indexical_summary`, the kind
linked, its description; a time indexical's links below), and is listed first
among the members on its kind's page. QA for both (`tests/qa/`, not in CI: `npm i` there, then `npm run db` runs the
migration on an embedded Postgres shaped like ours with seeded events, `npm run
page` runs the page's own query-reading functions on stubbed indexes). Adding one is a row in `indexicals`:
`20261016200000_period_filter.sql`, `20261016235000_senses_and_indexicals.sql`. The page
reads these as a Writer monad (`Filter`): `bind` is conjunction and concatenates
logs, the log being the filled chips (`showFilterChips`) plus, from the server,
the matched entities whose chips light up. The feed holds it as `feed.filter`;
typing again goes back to the ordinary query. Both entity matching and filter queries run
on the page's own copy of the entity index once it has loaded (`entityIndex`,
`refreshEntityIndex`, `INDEX_LOAD_DELAY_MS` after load and every
`INDEX_REFRESH_MS` while visible): the snapshot from the `index` bucket
(decompressed with `DecompressionStream`, decoded by `decodeIndexSnapshot`) is
kept in IndexedDB (`seb-now-index`) and brought up to date with `index_diff`,
asked from `INDEX_DIFF_OVERLAP` below its watermark and applied by
`applyIndexDiff` (removals, then the present state); `indexCopyCurrent` decides
between that and reloading the snapshot (`reset_gen` for a copy with `wm.c`, else
gen equality, after which the copy takes the diff's `wm.c` on). `matchLocalEntities` is `match_entities` ported (same word rules, little
words and ranking, seq instead of id on ties), with ids fetched by seq only for
the matched entities (`withEntityIds`); `filterLocalLinks` is `filter_links`
(`Filter.local` holds the terms with entity seqs, a term with several senses as
`{any: [...]}` too; a filter with an indexical, period or topic sense has no
`local` and asks the database, since events and topics aren't in the index), its answer kept per filter
until the index changes, and link rows are fetched by `seq` once per visit
(`linkRowsBySeq`). Until the index is ready, where IndexedDB or gzip streams are
missing, or while no snapshot of the current gen exists, the page asks
`match_entities` and `filter_links` as before. **`Filter` is TypeScript**
(`frontend/src/filter.ts`, see `frontend/README.md`): a script compiled by `tsc`
into `src/seb_now/templates/filter.js` (committed, since the DO build has no
Node), which `site.py` inlines at `__FILTER_JS__` at the top of the page's module
script (`compiled_script` refuses anything containing `</script`), so the CSP
hash covers it. It holds `Filter` (`unit`/`term`/`concat`), the canonical
`filterKey` (terms and senses deduplicated and sorted, log left out) and
`memoize`. The database path, `fetchServerFiltered`, pages `filter_links` by
keyset (`before_created_at`, `before_id`, the last row's `created_at`/`link_id`;
`20261017130000_filter_links_keyset.sql`) and caches each page by
`filterPageKey` (5 min, 50 pages, a page in flight shared, failures not kept), so
"paris event" reuses "event paris"; the local index keeps its own offset path.
Values that can fail travel as `Result`s (`frontend/src/prelude.ts`, inlined
first at `__PRELUDE_JS__`): `{ data, error }`, the shape supabase-js answers in,
so the feed's page fetchers, `memoize` and the loaders it wraps return one
rather than null or a throw, and `loadMore` reads the error once. Dispatch on a
value's shape is a table (`Mapping`/`Cases` + `match`: `spellingBySenseField`,
the page's `tagBySenseField` and `pageFetcherByFeedField`), named
`<value>By<Key>`; `frontend/test/conventions.test.mjs` enforces that, no
if-chains on fields, and no string literals in function bodies (the page
script's existing ones are a shrink-only baseline, `page-strings.json`).
CI's `frontend` job runs ESLint (strict type-checked), `tsc --noEmit`, the build
(failing if a committed compiled script differs) and `frontend/test/`;
`tests/qa/` has `npm run keyset` (keyset pages equal offset pages on an embedded
Postgres) next to #81's `db` and `page`. Order names live in `SORTS` (the function) and
`SORT_LABELS` (the page) and must match `feed_query`'s check.

**Query credits.** Every account starts with `query_credit_limit(user)`
credits, one per Jev read, in all, no reset: `query_credit_limit_anonymous()`
(1,000) for an anonymous session, `query_credit_limit_account()` (10,000) for a
real account (see "Accounts"). `public.query_credits
(user_id, used)` counts them (readers see only their own row; no client
writes). `query-parse` calls `spend_query_credit()` as the caller (security
definer, takes one only while `used` is under the limit, returns what's left or
null) before each Jev request, and gives the credit back if Jev fails
(`refund_query_credit(user)`, one atomic decrement floored at 0, service_role
only, since a reader who could call it would refund themselves); a stored
answer costs nothing and reports `query_credits_left()`. No session → 401, none left → 429. Every
reply carries `credits_left`, which the page shows as "N credits" in
`#query-balance`, the first (non-tappable) bubble of the header menu, so it
appears when the user icon is tapped (refreshed with `query_credits_left` on
start and each time the menu opens; `setupMenu` only wires `.bubble[data-overlay]`
to overlays); at 0 it greys out and the page stops calling `query-parse`, so
only its own reading is used. A new anonymous session starts at 1,000 again, so this
caps one session's spend, not a determined caller's.

**Accounts** (`20261029120000_accounts.sql`, QA: CI's `db` job,
`tests/db/test_accounts.py`). Every visitor starts as an anonymous session; a
real account is the same auth user with an email attached (`updateUser({email})`
then the emailed code or link), so nothing moves on upgrade.
`public.is_permanent(user default auth.uid())` reads `auth.users.is_anonymous`
(not the JWT, which lags until refreshed). A real account unlocks: posting
replies (the insert policy), setting or changing `profiles.handle` (the
`profiles_handle_needs_account` trigger; handles set before this stay, and
clearing one is always allowed), more query credits, and `public.style_picks`
(Appearance picks per style type, synced across devices). Which privacy-policy
version a user accepted, and when, is `public.account_consents` (own rows,
insert-only). Signing in on a second device that already has an anonymous
session folds that session into the account with `public.merge_account(from,
into)` (service_role only, run by the `account-merge` Edge Function once it has
checked both sessions' tokens: `POST {"anonymous_token"}` with the account's bearer, `verify_jwt` on, the pairing rules in `_shared/account_merge.ts`): one transaction, driven by
`public.account_columns`, one row per column that names a user with its
strategy (`move`: repoint, the account's own row winning on each listed unique
key; `drop`: the anonymous rows go, as federated actor keys and followers are
tied to its id; `custom`: credits add up, the profile keeps its own fields and
fills empty ones from the anonymous one). It refuses while
`public.account_columns_missing` (every foreign key to `auth.users` or
`profiles` not in that table) isn't empty, so **a new table with a user column
needs its `account_columns` row** or merges stop. The anonymous user is deleted
at the end.

**Signing in with GitHub** (SEB-106, `frontend/src/accounts.ts`). Only a site
no one owns opens accounts (`site_brands.owner_id` null: openfeed.dev; seb.now
is owned and offers no sign-in), read at build time into each site's
`accounts` (`seb_now.brand`, brand.ts). There, My Profile offers "Sign in with
GitHub" to an anonymous session: `linkIdentity` links GitHub to the reader's
own anonymous user, so nothing moves. When that GitHub account already has a
user, Supabase sends the reader back with `identity_already_exists`; the page
then signs in to that user (`signInWithOAuth`) and folds the anonymous session
into it with `account-merge`, the anonymous token waiting in sessionStorage
across the redirect. Each step keeps the anonymous session's tokens, since
supabase-js drops its session when Supabase sends the reader back with any
other error: the page restores it rather than starting a new anonymous user. A
failed merge stays stored and is retried on the next load (up to
`SIGN_IN_MERGE_ATTEMPTS`), and `pendingSession` waits for the step to finish,
so the feed never reads votes from before the merge. Back on the page, My
Profile opens with the GitHub login as a suggested handle, and this browser's
Appearance picks become the account's for the types it has none for. Needs, in the dashboards: a GitHub OAuth app (callback
the project's `/auth/v1/callback`), the GitHub provider on, Manual Linking on,
and the openfeed.dev hosts in the auth Redirect URLs. Consent
(`account_consents`) isn't recorded yet: there is no privacy policy page.

Client-fetched articles are built by
cloning `<template id="article-template">`, which `site.py` renders with the
same `_render_article` as the pre-rendered ones, so there's one copy of the
markup (filled via `textContent`/attributes, never `innerHTML`). Per-article
vote, visit and reply queries run per page, so their `.in("link_id", ...)`
lists stay page-sized. Supabase Realtime isn't involved — it pushes row
changes, it doesn't query.

**XSS defences (`src/seb_now/sanitize.py`).** Every string from the DB is
untrusted, even `links` rows (only `service_role` writes them, but ingest
copies URLs and titles from arbitrary sites). Layers, all of which must hold:
text goes through `html.escape` server-side and `textContent` client-side;
`href`/`src` URLs must be `http(s)` (`safe_http_url` at build time, which
drops a link whose url isn't; `isHttpUrl` in the page script); blog-post
markdown is sanitized with `nh3` after rendering; values injected into the
inline script go through `script_json` (escapes `<`/`>`/`&`, so a value can't
close the `<script>`); post slugs must match `POST_SLUG_PATTERN` since they
become file paths. The backstop is a `<meta>` Content-Security-Policy:
`index.html` allows only its own inline module script, by a SHA-256 hash that
`site.py` computes over the final rendered script, plus exactly one file,
`SUPABASE_JS_URL` (supabase-js's self-contained UMD build on jsDelivr, pinned,
loaded with `SUPABASE_JS_INTEGRITY` as its SRI hash); never a whole CDN origin,
since any package on it could then run (`tests/test_sanitize.py` checks every
script-src host names a file). Post pages allow no script at all. So
inline event handlers (`onerror=` etc.) can't be used in markup — image
error handling is one capture-phase listener in the page script — and bumping
supabase-js means changing `SUPABASE_JS_URL` and `SUPABASE_JS_INTEGRITY`
together (`openssl dgst -sha384 -binary dist/umd/supabase.js | base64` on the
npm package's file), not the template. An ESM build doesn't fit: esm.sh and
jsDelivr's `+esm` modules import further modules (each dependency, node
polyfills), so a CSP allowing one URL would block them.

**Framing (clickjacking).** A `<meta>` CSP can't set `frame-ancestors`, and DO
App Platform static sites can't send custom response headers (no
`X-Frame-Options`/CSP header option in the app spec), so the index and consent
pages defend themselves: their CSS hides `body` until `html.unframed` is set,
and the first lines of their module script throw if `window.top !==
window.self` and otherwise add that class. A framed copy (including a
sandboxed frame with scripts off) therefore never shows anything to click.
Post pages have no script and nothing to click, so they're left framable. If
the site ever moves behind something that can set headers, add
`Content-Security-Policy: frame-ancestors 'none'` there.

**Header menu.** The header's left icon (Lucide `circle-user-round`) opens a
dropdown of round "bubbles" (`#menu-bubbles`), one per menu item. Each bubble
names a `<dialog class="overlay">` (`data-overlay`) opened with `showModal()`
— floating over the feed, closed by its ✕, a backdrop click or Escape — with
an optional loader in `OVERLAY_LOADERS`. **My Algorithm** (`#taste-overlay`)
lists the signed-in user's leaf topics from `user_topic_preferences`, ranked
by the Beta mean `alpha / (alpha + beta)`, with the view's `upvotes`/`downvotes`
counts, the score itself (the formula's output, two decimals) and a
accent/muted slider whose split is the score. The slider is hand-rolled on
pointer events (`role="slider"`, arrow/Page/Home/End keys), not `<input
type="range">`, which Firefox for Android kept snapping back mid-drag; it's
`touch-action: pan-y`, and like swiping a card a touch only takes the slider
once it has moved `SWIPE_CAPTURE_SLOP_PX` mostly sideways (a mostly-vertical
one is the list scrolling and never moves the thumb); once taken it follows
the pointer wherever it goes until release (a mouse takes it at once, a tap
sets the value). The user's own score for a topic goes to
`public.topic_overrides` (private to its owner by RLS), which `ranked_feed`
uses in place of the vote-derived score; a custom topic gets an ✕ that drops
just its override, and "Reset all to default" drops them all. The UI updates
at once and writes go behind it: changes queue per topic and are sent in one
batch after `TASTE_SAVE_DELAY_MS` of stillness, or immediately when the
overlay closes (then the feed re-ranks) or the page is hidden; reopening the
overlay flushes the queue before reading back. Above the list a code block shows the feed's ranking formula (see "Feed
pagination, ranking and search"), so keep it in sync with `ranked_feed`.
**My Profile** (`#profile-overlay`) edits `profiles.handle`, the name shown on
replies and the reader's fediverse username (`@handle@seb.now`, previewed live
under the field); the page lowercases it and checks the same pattern as the
DB before saving.

**Inbox — notifications** (`20261017234700_notifications.sql`, QA: `tests/qa`,
`npm run notifications`). `public.notifications` (`recipient_id` → `profiles`,
`kind`, `reply_id` → `replies`, `created_at`, `read_at`) holds one row per
reply someone else posted that concerns a reader, written only by the
`replies_notify` insert trigger (`notify_reply`, security definer, since replies
are inserted through RLS) and cascaded away with its reply. Two kinds:
`reply_to_you` (a reply whose `replies.in_reply_to_id` is yours: today only a
fediverse note whose `inReplyTo` is your comment's note, set by `activitypub`,
since the page has no threaded replies) and `reply_on_thread` (a reply, local or
remote, on a link you replied on); a reply that is both is `reply_to_you` once
(unique index on `(recipient_id, reply_id)` — an index, not a constraint, which
PostgREST would read as a profiles↔replies many-to-many and make
`replies`'s `profiles(handle)` embed ambiguous). RLS: readers select only their
own and may update only `read_at`; no client inserts or deletes.
`mark_notifications_read(ids)` (security invoker) marks the given ones of the
caller's read. The page shows a red dot (`#menu-unread-dot`) on the menu icon
while any are unread (counted on start, on each menu open and when the page
becomes visible again), and an **Inbox** bubble (`#inbox-bubble`, its count and
dot) opening `#inbox-overlay`: up to `NOTIFICATIONS_SHOWN`, unread first (so every unread one is reachable) then read, newest first in each, unread ones
outlined, text only via `textContent`; tapping one opens its link's page. Opening
it marks exactly the ones it showed read. Deploy `activitypub` only after this
migration has applied, since it now writes `in_reply_to_id`.

**Wordmark.** The header's SVG wordmark has its `viewBox` trimmed to the
glyphs (`fitWordmark`, once the typeface is in, whichever site's name it
holds; the text is anchored at its right end); its ink (`--brand-ink-height`,
lifted by `--brand-ink-offset`) is centred in the header with
`--header-brand-gap` above and below it, and the menu icon is centred
vertically. There's no tagline.

**Which site a page is for — `seb_now.brand`, `frontend/src/brand.ts`.** One
build serves every host in `site_hosts` (`site_brands` view, SEB-101), so a
page is built for one site, the default, and its script switches to the site
of the host it was opened on before the page shows (the body is hidden until
the script marks it unframed, so the default never flashes). What runs no
script (link previews, search results, `llms.txt`, post pages) reads the
default: the site serving `SITE_HOST` (the DO build's environment), else the
one serving `fediverse_host()`. A page marks where the name goes twice: a
placeholder the build fills (`__BRAND_NAME__`, `__BRAND_HEAD__`/`__BRAND_TAIL__`
for the wordmark, the name split at its last dot, `__BRAND_ORIGIN__`; filled by
`with_brand`, after the CSP hash, so never inside a script, which
`tests/test_brand.py` checks) and a `data-brand*` attribute the page script
fills (`data-brand="name|head|tail"`, `data-brand-template="… {name}"`,
`data-brand-content`, `data-brand-label`). The index, consent and connect
scripts inline `brand.js` and every site (`__SITE_BRANDS__`); each site also
gets its own manifest, `manifests/<site id>.json`, which the page links on that
site's hosts (`manifest.json` is the default's). No page names a site in its
own text: `tests/test_brand.py` builds every page for openfeed.dev and fails on
a "seb.now" outside scripts, styles and comments.

**Replies.** `public.replies` (`link_id`, `author_id` → `profiles`,
`body`, `created_at`): publicly readable; only a real account
(`is_permanent()`, see "Accounts") can insert, anyone can delete their own
(`auth.uid() = author_id`), and there's no update policy. The DB checks
bound the body to 1–500 non-blank chars (the page's `REPLY_MAX_LENGTH`
mirrors this) and reject control characters except newline/tab. Bodies
are stored exactly as typed — **XSS safety comes from output encoding,
not input stripping**: the client only ever puts reply text (and
handles) into the DOM via `textContent`, and anything server-rendered
must go through `html.escape`. `tests/test_site.py` fails if the page
script assigns `innerHTML`/`outerHTML` from anything but a string
literal, or uses `insertAdjacentHTML`/`document.write`. Each post has a
round reply button (below the post box, right-aligned, outside `.post-swipe` so it stays put while the card is swiped) that swaps the search
bar for a reply composer in the same dock; replies are loaded
client-side and listed under the post. No moderation or rate limiting
yet — anyone with an anonymous session can post.

**Visits and how readers come back.** `public.link_visits` is one row per
click on a row's title or cover (private to the visitor by RLS; the page also
greys visited links from it). The click is sent as a `keepalive` POST with a
client-made id, so it survives a click that unloads the page. Article links open
in a new tab, which keeps the page: when it becomes visible again the row gets
`away_ms` (from when the page was hidden) and `return_kind = 'tab'`. A click that
does leave the page waits in `sessionStorage`, and its return is `pageshow` from
the back/forward cache or the next load in that tab (`back`/`reload`/`other` by
navigation type); a page hidden without unloading is `app`. Over
`VISIT_AWAY_MAX_MS` (one day, matching the `away_ms` check) no return is
recorded, so a visit without `away_ms` never came back. The first thing done
after returning is `next_action` (`visit`, `open`, `upvote`, `downvote`, `reply`,
or `left` when the page is hidden first) with `next_link_id`. These are raw
facts: the thresholds that make a visit a bounce or a read aren't in the page,
they're meant to be fitted against votes.

**Seen links — "new" means new to the reader** (`20261017231500_latest_unseen_first.sql`).
A link is seen once its row has been on screen (`SEEN_VISIBLE_RATIO` of it for
`SEEN_DWELL_MS` while the page is visible, an `IntersectionObserver` set up in
`hydrateArticles`, so neither a fling past it nor a tab left in the background
counts: hiding the page cancels every dwell in progress, and showing it again
re-observes the rows, which start their dwell over) or it was clicked
(`link_visits`). On-screen rows go to
`public.link_impressions (viewer_id, link_id, seen_at)`, one row per reader and
link (private to the viewer by RLS, insert-only, batched every `SEEN_FLUSH_MS`
and when the page is hidden, a repeat ignored), with `seen_at` the moment the
dwell ended, not the flush (a link's first dwell; a later one doesn't move it), so
a feed restarted before the flush already counts it. Writes run in order, and
`resetFeed` starts one right after taking `as_of` (`feed.seenWritten`), which
`loadMore` waits for before the first page, so no impression from before `as_of`
lands between a feed's pages and reorders them. `feed_query`'s `latest` order puts
seen links after unseen ones, each part newest first; they're moved down, not
left out, so `/o/latest` still lists every post. Only what was seen at or before
`as_of` counts, so rows seen while scrolling don't reorder the pages still to
come; back-to-top restarts with a fresh `as_of`. "new" is a sort word
(`QUERY_SORT_WORDS`), but since it also opens names (New York) `querySorts` only
reads it as one at the end or before filler or another sort word (`QUERY_NAME_OPENING_SORT_WORDS`:
"new", "what's new", "new in paris", not "new york"). QA: `tests/qa`, `npm run
latest` (and `npm run page` for the reading; `npm run seen` runs the built page in
headless Chromium with a fake supabase-js, `tests/qa/page_harness.mjs`, and checks
when rows count as seen).

**A link's own page.** Every link has a page at `seb.now/p/<id>` (the same
address a federated post links to, served by the catch-all document). Tapping a
feed row (`li.article`: the card or the area around it) anywhere but its links,
buttons and inputs, and not ending a text selection, opens it in place
(`focusLink`), not in a dialog: the card flies (FLIP, `FOCUS_MOVE_MS`) into
`#focus` at the top of the page, above the feed list, followed by all its
entities (with their kind) and topics as chips; `html.focused` fades in a black
band behind it (`--focus-dark`, a registered `@property`, so the gradient can
transition) that fades back to the page colour over a screen's height below
`--focus-end`, the section's bottom (kept current by a ResizeObserver). The feed
list itself is swapped for the related links (`feed.related`, the same
`loadMore`/infinite scroll/hydration as the ranked feed, so they're voteable and
repliable, and look exactly like feed rows), from
`public.related_links(link, max_results, page_offset)` (security invoker):
shared entities count double, shared leaf topics once, each weighted p × p,
newest first on ties, then id, so pages never skip or repeat. The page calls it
through `public.related_feed` (same arguments), which adds each link's row in
`FEED_SELECT`'s shape as `link_row`, so a page is one round trip rather than an
rpc followed by a fetch by id; keep the two shapes in sync. What each shares
with the focused post is shown by its chips (shared ones sorted first and
tinted `.shared`, in the accent), and tapping one goes a level deeper. Every rendered
row is kept in `linkRows` by id, so focusing a link the page has already shown
needs no fetch: its entities and topics appear at once (only a pre-rendered
or directly visited link is fetched, with a skeleton card meanwhile). Each step is `history.pushState`d with its depth
(`focusDepth`), so Back steps between posts; the ← Feed button goes back all
the way at once, and the feed returns exactly as it was left (its items and
`feed` state saved on the way in, scroll position included, the card flying
back into its slot). A direct visit opens at depth 0 and leaving starts a fresh
feed. A search leaves the focused view; back-to-top there just scrolls up. The
swipe handler swallows the click after any gesture past `SWIPE_CAPTURE_SLOP_PX`,
so a swipe or scroll never opens a card. Rows are transparent while the band
shows (`.swipe-content` normally paints `--bg`). `#focus-main` is a `.link-list`,
not `.articles`: the feed is found with `querySelector("ul.articles")`.

**An entity's own page.** Every entity has a page at `seb.now/e/<id>`, built on
the same focused view (`focusEntity`, sharing `enterFocus` with `focusLink`):
the band shows `#focus-entity` (its name, kind and post count) instead of a
card, and the list below is every link that mentions it, newest first, from
`public.entity_links(entity, max_results, page_offset)` (security invoker,
ordered `created_at desc, id desc`), paged at `FEED_PAGE_SIZE` as you scroll so
the per-page vote/reply lookups stay page-sized; the entity's chip is
highlighted (`.shared`) on each row. Every entity chip is a link there: the
feed rows' footer chips (`<a class="entity" href="/e/<id>">`, pre-rendered by
`site.py` from `Chip`s and filled by `fillChips` from `FEED_SELECT`'s
`entities(id, …)`) and the focused post's entity list. A plain click opens it
in place with `pushState`, so Back and ← Feed work as for posts; a modified
click opens a new tab, which the catch-all document serves. Ids only become
hrefs when they match a UUID (`setEntityHref`).

**A sort order's own page.** `seb.now/o/<sort>` (`focusOrder`, a key of
`SORT_LABELS`: latest, top, discussed) is every post in that order, `feed_query`
with just the sort (`feed.intent`, `feed.order`; `ORDER_DESCRIPTIONS` gives its
line), shown in the kind band (`showKindHead`).

**A topic's own page.** Every topic has a page at `seb.now/t/<path>` (its ltree
id, `ai.agents`), on the same focused view (`focusTopic`): the band shows
`#focus-topic` (name; "a kind of" the topic one level up, a link to that page;
post count and the topic's `description`), then its direct subtopics as chips in the
Kinds section (`public.topic_children`) and the
list is every link labelled with the topic or one of its children, newest
first, from `public.topic_links(topic, max_results, page_offset)` (security
invoker, `topic` passed as text and cast to `ltree`; the count comes from
`public.topic_link_count(topic)`); each row's chips under the topic are
highlighted. Topic chips are links there too (`<a class="topic"
href="/t/<path>">`, `setTopicHref`, which only accepts an ltree-shaped id), on
feed rows and in the focused post's topic list, opened in place like entity
chips. A **Find sources** pill (`#find-sources`, Lucide `zoom-in`), top right of a
topic's or an entity's page, opposite ← Feed in `#focus-head` and styled like
it, opens Claude in a new tab (`FIND_SOURCES_URL_TEMPLATE`, `claude.ai/new?q=`)
with a prompt prefilled (`FIND_SOURCES_PROMPT` for a topic,
`FIND_ENTITY_SOURCES_PROMPT` for an entity, all in constants.py; the page fills
in the topic or entity, `location.host` and `<origin>/mcp`): find YouTube
channels, Mastodon accounts and feeds covering it, in the shapes a
`public.sources` row takes, checking the feed first through this site's MCP
server when the reader has it connected (`get_links_by_topic` for a topic,
`search_links` on the name for an entity).

**Every page's meta line is `showPageMeta`.** The line under a kind's, topic's,
entity's or indexical's title is drawn by one function: its parent first (a
`parentLink` to the kind or topic it sits under, or a plain phrase at a root),
then its facts, joined by " · ", never its raw id or path.
`tests/test_parent_links.py` enforces all three; pages with no parent (a post,
a term, a sort order) are in its `FLAT_PAGES`. A page that is a node of
a tree (a kind, a topic) also lists its children one level below it in its
Kinds section through `showChildKinds(path, nodes, chipKind)`, which itself keeps only the
nodes one level below `path`; the same test enforces both.

**A kind's own page.** Every entity kind has a page at `seb.now/k/<path>` (its
path in `public.kinds`, `entity.agent.org.company`), on the same focused view
(`focusKind`): the band shows `#focus-kind` (its label; "a kind of" the kind one
level up, a link to that page; how many entities and posts; its `description`),
then its direct subkinds as chips (`#focus-kinds`) and its `KIND_PAGE_ENTITIES`
most-covered entities with their post counts (`public.kind_entities`); the list
is every link mentioning an entity of the kind or any subkind, newest first, from
`public.kind_links(kind, max_results, page_offset)` (security invoker, `kind` as
text cast to `ltree`), which also returns the matching `entity_ids` per link so
their chips are highlighted; counts come from `public.kind_counts(kind)`. Kind
links are `/k/<path>` (`setKindHref`, which only accepts a path under `entity`),
opened in place by the chip-link click handler; an entity's page links its kind.
The `kinds` table and `entities.kind_path` themselves are
`20261015172038_entity_kind_hierarchy.sql`.

**Sources are entities too** (`20261017140000_source_entities.sql`). Every
followed source (`public.sources` row) and every handle a link names as its
author is an entity under `entity.source` — one subkind per source kind
(`entity.source.youtube_channel`, `.mastodon_account`, `.web_feed`,
`.ical_feed`), legacy `kind` `'source'` — so the kind and entity pages are the
source pages: `/k/entity.source` lists every source, `/k/entity.source.web_feed`
every feed, `/e/<id>` one source's posts, and "youtube channel" is a kind the
search box tags. A source is named by its label's part before ": " (Luma
calendars, "Luma: Name", by the part after), the rest becoming its
`description`; feeds whose labels share a name ("TaxiPro: …") share an entity.
`sources.entity_id` points at it and `sources.handle` holds a channel's or
account's `@handle` once known. Each link is tagged with its source in
`link_entities` (`found_in` = `labeled_by` = `'source'`, p 1) by the
`links_tag_source` trigger (`tag_link_source`), which picks, most certain
first: `links.source_id` (written by the youtube, web-feed, fediverse and ical
ingests); the Mastodon account in `fediverse_post_uri`; a source whose `handle`
is the link's author, on the link's platform (`link_handle_kind`; handles are
unique per kind only); the web feeds on the link's host (`source_host`, without
`www.`/`feed(s).`/`rss.`) when they all name one outlet. A YouTube or
fediverse `@author` no source claims becomes a source of its own, named by
the handle; when a followed channel's handle is learnt (an ingested video
with `source_id` and an author, YouTube only, or set by hand), that handle entity folds into
the channel's (`fold_handle_entity`). Inserting a source, or setting its
handle, re-tags its links (`sources_sync_entity`). Source tags aren't
mentions: the feed rows keep them off the entity chips and link the domain line
to the source's page instead (`FEED_SELECT` and `related_feed`'s `link_row`
carry `found_in` for this; `SOURCE_FOUND_IN`), `related_links` ignores them
(title mentions only), and `entity_candidates`/`known_names` skip source
entities, so a headline's "Belfast Telegraph" never resolves to the channel.
QA: `tests/qa`, `npm run sources`. The page labels every entity by its
`kind_path` (`entityKindLabel`: the kind's label, "youtube channel"), never the
legacy flat `entities.kind`, which is just "source" for all of them; so
`FEED_SELECT` and `related_feed` carry `kind_path`.

**Style types — design tokens in the entity graph**
(`20261020120000_style_types.sql`). A style type is a kind `entity.style.<name>`
with a `kinds.schema` (JSON Schema) and `owner_id`; a style is an entity of that
kind (legacy `kind` `'style'`) holding one value per token in `entities.style`.
A type's schema may only name primitives from `public.style_primitives` (color,
length, duration, number, font: patterns that admit no `(`, `;`, `{`, `}`, `\` or
`<`, so a value can't be `url()` or break out of CSS) or a short keyword `enum`;
`style_meta_schema()` refuses anything else (a pattern of its own, a `$ref`
outside our `$defs`, nesting), and the type is stored compiled by
`style_type_schema()`: every token required, nothing else allowed, the
primitives inlined. Schemas never change after creation. `pg_jsonschema` checks
every type and every style in the database. Readers add their own types and
styles under RLS (owner writes, everyone reads; at most `style_types_per_user()`
and `styles_per_user()`, counted under a per-owner lock), may change a style's
`style`/`description` only, and styles stay out of `match_entities`,
`entity_candidates`, `known_names`, identity witnesses and the entity index log.
`entity.style.layout` (`column_width`, `dock_width`) is the first type, with the
built-in style "seb.now layout". The **`style-types`** Edge Function (`verify_jwt`
on) is the HTTP API: `GET /primitives`, `GET|POST /types`, `DELETE /types/:name`,
`GET|POST /styles`, `PATCH|DELETE /styles/:id`, a route table whose bodies are
parsed by `_shared/args.ts`, every request run as the caller so RLS decides, and
refusals mapped to statuses (422 a schema or value the type refuses, 403 not
yours, 409 a name taken or a type still in use, 404 no such row).
`seb_now.styles.style_model(name, schema)` reads a stored schema back as a
pydantic model by interpreting that closed vocabulary (never generating code;
`UnsupportedSchema` for anything else), built once per schema. **The page reads its
tokens as CSS custom properties**: a token `column_width` is `--column-width`
(`css_property`), and the template's `:root` declares a default for every
token it uses (`--column-width`, `--dock-width`; no width is written out
anywhere else, `tests/test_site_styles.py`). At build time `site.py` loads the
built-in styles (no owner; the first by name of each type), validates each
with `style_model` and writes their declarations (`css_declarations`) as a
second `:root` rule at `/*__STYLE_TOKENS__*/`, after the defaults; a style that
doesn't validate writes nothing. In the browser, **Appearance**
(`#appearance-overlay`, a header-menu bubble) lists every style by type, and
picking one sets its tokens on `document.documentElement.style`;
`frontend/src/styles.ts` (`styleDeclarations`, inlined at `__STYLES_JS__`)
checks each value against the type's schema again first (patterns, bounds,
enums, and no `(`, `;`, braces, `\` or angle brackets), so a style sets only
the tokens its type names. Each type's list opens with **Default**, which drops
the pick so the page's own values apply (the built-in style is a pick like any
other). Picks live in `styleChoices`, copied per type to localStorage
(`seb-now-styles`) when it can be written, so they apply before supabase-js has
loaded; `refreshStoredStyles` then replaces them with the database's copy, or
drops a style deleted since, unless a pick was made meanwhile
(`styleChoicesRevision`). Picking always clears the type's own properties
first, whatever storage holds. A real account's picks are also rows of
`style_picks`: picking writes the account's (`saveStylePick`: changed, else
added; dropped for Default; refused for an anonymous session, whose picks stay in
the browser), and `refreshStoredStyles` applies them over the browser's own, so
a pick follows the account across devices, and one an agent sets through the
MCP server's `pick_style` takes effect on the next load. Saves run one at a time
in click order (`queueStylePick`), and a cached pick the account held
(`account: true`) is dropped once the account no longer holds it. The signed-in MCP
(`/mcp/user`) also has `list_styles`, `create_style` (best `based_on` an
existing style), `update_style` (a compare-and-set merge) and `delete_style`,
run as the reader, with values first parsed by `_shared/style_args.ts`. QA:
`tests/qa`, `npm run appearance` and `npm run account-styles`. QA: CI's `db` job
runs `tests/db` on the `supabase/postgres` image (each run a fresh database
shaped like production's, `tests/db/production_shape.sql`), including a check
that Python and `pg_jsonschema` accept and refuse the same values.

**The theme — `templates/theme.css`, `seb_now.theme`.** Every colour and the
block look are tokens in one file, inlined into every page the build renders
(index, consent, connect, posts) by the `with_theme_css` decorator and copied
into the follow extension by its build. Colours are roles, each with a light
and a dark value (`--color-<role>` / `--color-<role>-dark`: text, page, card,
accent, accent soft, muted, muted soft, alert), tokens of
`entity.style.palette` ("Colours"); pages read the aliases the theme switches
by `prefers-color-scheme` (`--fg`, `--bg`, `--post-bg`, `--positive`,
`--positive-soft`, `--negative`, `--negative-soft`, `--muted`, `--alert`), never
a colour of their own: `tests/test_site_styles.py` fails on any hex or rgb colour
in page CSS outside the theme except neutral translucent greys/white/black. Blocks
(`entity.style.block`: depth, line, radius, light and dark ink) are square,
outlined and extruded down-right with the corners joined by diagonals
(`--extrusion`, the ink stacked in 16 diagonal steps, resolved per element with
`--block-edge`); a page lists its block elements in a zero-specificity `:where`
rule and a state only swaps `--ink` or `--depth`. The built-in styles (no
owner, the first by name of each type) are written after the theme's defaults
at build time (`site.main` wraps every page in `style_tokens(...)`), and the
page applies the database's current ones at runtime on an adopted stylesheet
under the inline Appearance picks (`refreshBuiltinStyles`, `builtinDeclarations`
in `frontend/src/styles.ts`), cached in localStorage (`seb-now-builtin-styles`)
for the first paint. So changing the site's colours is an `update entities set
style = style || '{...}' where kind_path = 'entity.style.palette' and owner_id
is null`, with no deploy for the feed (consent, connect, posts and the extension
take the built values at the next build).

**Places — `place-resolve`.** Links place entities to Wikidata so where a place
is comes from what it is (`entities.place_path`, see "Reversible graph edits and
where places are"), never from its name: "Palais de Tokyo" is in the 16th
arrondissement, in Paris, in France. On its own `pg_cron` job (`7-59/10 * * * *`,
`20261017190000_place_resolve_schedule.sql`), up to `PLACES_PER_RUN` places a
run from `places_to_resolve`. Code proposes, Jev only chooses: a place that
already has a `wikidata_id` is read as is; any other is searched by name on
Wikidata's API in English and French (`_shared/wikidata.ts`, memoized per item,
every request, retries included, through one gate per isolate,
`limited(WIKIDATA.MAX_CONCURRENT_REQUESTS)` from `_shared/limit.ts`,
keeping only items located somewhere: coordinates P625, an area P131 or a
country P17), and one Jev request asks per place which item the posts
mentioning it mean (each described with its area and country), or none. A pick
with p ≥ `MATCH_MIN_P` sets `wikidata_id` and an empty `country` (the country's
ISO code, P297). If another entity already has the item, the two are one place
and a `merge` is staged in `entity_edits` (batch `wikidata-<date>`), not applied.
The item's area (P131, else its country; current, best-ranked claim) becomes the
place's parent: the entity with that item, else the unlinked place of that name
(which takes the item, only if still unlinked and its `country` is unset or the
item's), else a new place entity named
with its description when the name is taken, which later runs place in turn,
up to a country; parents are set with `set_place_parent`. A place linked
meanwhile as another's parent keeps that item. A cycle in Wikidata's own claims is
refused by `set_place_parent` and leaves the place unplaced; any other write error
fails the save, so the place is retried. Every place looked at gets
`entities.wikidata_checked_at`, picked or not, so it isn't asked again. `POST
{"entity_ids": [...]}` runs on those; `"dry_run": true` reports the picks without
writing. Deploy the function before this schedule's migration lands.

Swipe-to-vote is scoped to the post box only: `.post-swipe` wraps the
vote tints (`.swipe-bg`) and the `.post` that slides over them, so the
favicon, domain/chips line and replies don't react. Swiping right upvotes
(the post stays where it is; only a tap opens its page); swiping left
downvotes and hides it, with an undo toast. An upvoted post gets no
persistent marker beyond the brief `flash-positive` and its score. While dragged, the
post swings like a card hanging from a pivot `SWIPE_PIVOT_DISTANCE_PX`
below it, confined to an arc-shaped band: horizontal finger travel alone
sets the angle around that pivot (clamped to `SWIPE_MAX_ANGLE_DEG`) and
vertical travel alone sets the radius (clamped to the pivot distance ±
`SWIPE_RADIAL_SLACK_PX`); the card tilts by that angle. Don't derive the
angle from the finger's position relative to the pivot (`atan2(dx, R -
dy)`): a steep downward drag then amplifies a small dx into a large tilt,
can cross the vote threshold, and flips past the pivot. A drag must start
sideways (`touch-action: pan-y`, so vertical-first gestures scroll) and
not heading upward. Once the finger has moved `SWIPE_CAPTURE_SLOP_PX`,
a gesture that is vertical-dominant or climbs steeper than
`SWIPE_START_MAX_UP_DEG` is a feed scroll and the card never moves; a
sideways one picks the card up immediately (no delay — a visible lag
between thumb and card reads as unresponsive). If within
`SWIPE_START_DECIDE_MS` of crossing the slop it turns to head upward after
all, the card springs back and the gesture becomes a scroll. A
sideways-leaning scroll gets no native scrolling under `pan-y`, so the page
scrolls itself with the finger and flings on release
(`SCROLL_FLING_DECAY_MS`); vertical-dominant ones are left to the browser. From
the moment a sideways gesture crosses the slop it is *claimed*: `touchmove` is `preventDefault`ed and `html.swiping` sets
`overscroll-behavior: none`, so neither scrolling nor pull-to-refresh can
take it over however far down the finger goes. Pointer events
only update the finger's target position; a single rAF loop eases the
drawn card toward it (exponential follow, `SWIPE_SMOOTHING_MS` time
constant, frame-rate independent) so uneven event delivery can't make it
jitter. Vote decisions use the finger's target, not the eased position.
Below the vote threshold the tint only previews (up to
`SWIPE_TINT_PREVIEW_OPACITY`, icon and label dimmed); the moment the
finger's target crosses it the tint gets `.armed` — full opacity, the icon
pops, one light sheen sweeps diagonally upward across it (from the bottom-right corner for an upvote, the bottom-left for a downvote), and a short
`navigator.vibrate` where supported — and loses it again if dragged back,
so "release now counts" is unambiguous. `--post-bg` must stay
opaque for the same reason (a translucent post would show the tint
through it). The handler only takes pointer capture once the pointer has
moved `SWIPE_CAPTURE_SLOP_PX`, and never starts on a `<button>` —
capturing on `pointerdown` retargets a plain tap's `click` to the swipe
area, so links and buttons inside would never receive it.

supabase-js is loaded by a `<script>` element the page script adds
(`supabaseReady`, resolving to the UMD build's `window.supabase`), not a
static tag or import, so the page script — swipe handlers included — runs before
the library has downloaded; every client call awaits `supabaseReady`.
Swipe handlers are attached before the anonymous session and the
own-vote/score/visited queries resolve; `castVote`/`removeVote` take the
pending session promise and send once it resolves.

**MCP server — agents read the feed.** The `mcp` Edge Function
(`supabase/functions/mcp/index.ts`) is a remote MCP server at
`https://yoxrhqlzsqwfjmsjpari.supabase.co/functions/v1/mcp`, hand-rolled like
`activitypub`: Streamable HTTP, stateless (each POST is one JSON-RPC message
answered with plain JSON; GET/DELETE are 405, no SSE, no sessions). Read-only
tools: `get_feed` (`ranked_feed` as a logged-out visitor, so taste is a neutral
0.5), `search_links` (same `search_text` ilike as the page), `list_topics`
(one level at a time — the top level, or a `parent`'s children, each with a
child count — via the `public.topic_children(parent)` SQL function, since the
taxonomy is over PostgREST's max-rows cap and PostgREST has no ltree operators),
`get_links_by_topic` (a topic id and all its children), `get_link` (with vote
counts and replies), `list_topic_proposals`. It queries with the **anon key**, never `service_role`, so
RLS limits it to exactly what a logged-out visitor sees. It's deployed with
`verify_jwt` **off**, since MCP clients don't send a Supabase JWT — safe
because `/mcp` only reads, and `/mcp/user` checks its own token (below).

**Signed-in MCP (`/mcp/user`) — OAuth via Supabase Auth.** The same function
answers `…/functions/v1/mcp/user` (served at `https://seb.now/mcp/user` by the
DO proxy `mcp/user`, which unlike `mcp/server` forwards `Authorization` and
relays `WWW-Authenticate`). It needs a bearer token from the project's OAuth
2.1 server (enabled in the dashboard under Authentication → OAuth Server, with
dynamic client registration on and Authorization Path `/oauth/consent`),
checks it with `auth.getUser` (so a revoked grant stops working at once), and
queries as that user: `get_feed` is ranked by their taste, and it adds a `vote`
tool (up/down/clear). Without a valid token it answers 401 with
`WWW-Authenticate: Bearer resource_metadata=…` pointing at the RFC 9728
metadata the function serves at `…/functions/v1/mcp/oauth-protected-resource`
(resource `https://seb.now/mcp/user`, authorization server
`…supabase.co/auth/v1`) — that 401 is what makes an MCP client start the OAuth
flow, which is why this is a separate endpoint rather than optional auth on
`/mcp`. Supabase sends the user to `seb.now/oauth/consent`
(`src/seb_now/consent.py` + `templates/consent.html`, built into
`dist/oauth/consent/index.html`), which approves or denies with
`supabase.auth.oauth.*` as the browser's own session — the same, usually
anonymous, account as the feed — and only follows an http(s) return address.
Signed in it also has `propose_topic`, `endorse_topic` and
`suggest_link_topic` (see "Contributed topics"), and its `instructions` ask
agents to propose a topic when links fit no leaf well. Reply and
`topic_overrides` tools aren't built yet. It's also served at
`https://seb.now/mcp` through the DO Functions proxy `mcp/server`
(`functions/packages/mcp/server`), with its own exact-match ingress rule
(`/mcp` → `rewrite: /mcp/server`), the same pattern as `/ap/inbox`. The proxy
sends an empty body (202 notification replies) as `text/plain`, since DO's
gateway rejects a JSON content type on a non-JSON body.
The repo's `.mcp.json` registers it as the `seb-now` server, so Claude Code
sessions in this repo get its tools.

**Open privacy question (deferred until there are real users):**
`votes` is publicly readable (the page shows net scores), so any user's
topic profile is derivable by anyone from `votes` ⋈ `link_topics`.
Either accept that as part of an "open algorithm" stance, or make
per-voter rows private and expose only per-link totals via a view.

**Following from the browser — `follow-intake`, `follow_inbox`, `follow_tokens`**
(`20261029130000_follow_inbox.sql`, `20261029140000_follow_tokens.sql`). The
follow browser extension (`extension/`) reads a page in the reader's own browser,
where Cloudflare and sign-in walls don't stop it, and POSTs what feed discovery
needs to the **`follow-intake`** Edge Function (`verify_jwt` off): the page's URL,
title and site name, its feed links (`<link rel="alternate">`), identity links
(`rel="me"`, JSON-LD `sameAs`, author pages). Never the page's text: a signed-in
page can hold private mail, and free text read back by an agent is an injection
vector. **Tokens are per account and device**: the extension's Connect opens
`seb.now/connect#nonce=…` (`connect.py`, a standalone page like the consent page),
which, as that browser's own session (anonymous or real), calls
`request_follow_token(label)` and hands the token to the extension's content
script with `postMessage` (nonce-checked). Only the token's SHA-256 is stored
(`follow_tokens.token_hash`); `my_follow_tokens()` / `revoke_follow_token(id)`
are the reader's own. A real account, or one in `follow_curators` ("known
users"), gets an active token at once (`may_follow`); any other waits `pending`
with a pairing code, which `select public.approve_follow_token('K7Q-2MX')`
(service_role) approves, adding the account to `follow_curators` and activating
its pending tokens. All three user columns are in `account_columns`, so a merged
anonymous account brings its devices, pages and standing. The intake looks the
bearer up with `follow_token_owner(token)` (shape-checked first; unknown or
revoked 401, pending 403 with the code). The server is the trust boundary:
`_shared/follow_signals.ts` cleans every value declaratively (`record`, `list`,
`url`, `text` cleaners; a URL must be https to a public host: no IP literals,
local or single-label hosts, credentials, ports or hidden characters, http is
upgraded, fragments dropped; text loses tags, angle brackets and control/format
characters and is capped), and unknown fields are dropped. The handler is a stack
of wrappers (`_shared/follow_intake.ts`: CORS, 500 guard, POST only, token
holder, per-account rate limit `MAX_PER_WINDOW` per `RATE_WINDOW`, body cap,
JSON) with its effects injected, so `follow_intake_test.ts` covers the whole
chain without a database, and `follow_signals_test.ts` fuzzes the cleaners. Rows
land in `public.follow_inbox` (service_role only, `owner_id` the sender) through
`follow_inbox_put(owner, page_url, signals)`, which refreshes a page still
pending for that account; `status` goes `pending` → `followed`/`dismissed` with
`processed_at`. Nothing there is fetched or followed by itself: the `/follow`
skill reads the inbox, checks the feeds and identity links (through pg_net), and
adds sources once the reader confirms.

**Hosting — DigitalOcean.** The site is meant to ship as a static
site (no server framework — see the architecture discussion for why:
Supabase's auto-generated REST API + `supabase-js` + RLS covers reads,
votes, and follows straight from the browser). DO's env should hold
*only* `SUPABASE_ANON_KEY`/`SUPABASE_URL` — no `service_role`, matching
the Supabase secrets policy above. **No DigitalOcean MCP/CLI is
connected in this environment** — there is currently no automated way to
inspect or deploy to DO from a Claude Code session here; DO setup is a
manual step until that changes.

**Crawlers and `llms.txt`.** DO's static site can't route by user agent, so
crawlers get the same page as everyone, minus the session: `site.py` reads the
tokens of `public.crawler_agents` (`load_crawler_tokens`, see "Crawlers read,
they don't send signals") into the page as `CRAWLER_AGENT_TOKENS`, and
`ensureSession` returns no session for a matching `navigator.userAgent`, so a
crawler makes no anonymous account and sends no impressions, visits or votes
(every caller already handles a null session). Serve a crawler different
content and it is cloaking; this only drops what a crawler can't use. The
build also writes `dist/llms.txt` (`llms.py`, served at `seb.now/llms.txt`):
`templates/llms.txt` (summary, the MCP endpoints and `curl` examples for
using `/mcp` as a plain HTTP endpoint, the sort and source pages,
site-relative links; it names no infrastructure, `test_it_names_no_infrastructure`) followed by the pre-rendered links, each one line with
its title's brackets escaped and its URL's link-ending characters
percent-encoded. A new page every reader has goes in the template.

**Installable app — `seb_now.pwa`.** The build writes, next to `index.html`:
`manifest.json` (`/` as id, start and scope, standalone, shortcuts to `/o/latest`
and `/o/top`), the icons (`icon-192.png`, `icon-512.png`, `icon-maskable-512.png`,
`apple-touch-icon.png`, `favicon.svg`) and `sw.js`. Their colours are the palette
and block tokens (`current_palette`: theme.css's defaults, then the built-in
styles' values the build is inside), so the icons (the block look with the
wordmark's accent ".") and the `theme-color` metas follow the palette at the next
build; they're drawn with Pillow, no image is committed. The service worker is
`frontend/src/sw/sw.ts`, compiled with its own WebWorker tsconfig to
`templates/sw.js` (committed, like the other scripts) and filled by
`service_worker`: its cache is named by the built page's hash, so a deploy drops
the old one. It answers a navigation to `/` or an app route network-first, the
last page it fetched when offline (one copy, keyed `/`, since every route is the
catch-all document); the app routes are read from the page script's
`*_PATH_PATTERN`s (`app_route_prefixes`), so **a new routed page needs nothing
here**, but its pattern must keep the `^/x/` shape. The icons, the manifest and
the pinned supabase-js file are cache-first, Google Fonts stale-while-revalidate,
and everything else (Supabase, covers, `/posts/`, `/oauth/consent`, `/connect`,
`/mcp`, `/ap`, `/.well-known`, `llms.txt`) passes through untouched. The page
registers it on `load` (`SERVICE_WORKER_URL`) and works the same without it. The
index's CSP adds `worker-src 'self'` and `manifest-src 'self'`
(`page_csp(..., installable=True)`), since `default-src 'none'` refuses both;
every page's `img-src` allows `'self'` for the icons. `with_app_head` fills the
index's `<!--__APP_HEAD__-->`; `with_icon_links` gives the other pages (posts,
consent, connect) just the icons. QA: `tests/test_pwa.py`.

**ActivityPub proxy — real actor, not a stub.** `fediverse-ingest` above
only ever *reads* from the fediverse (Mastodon's public REST API).
Becoming a followable ActivityPub actor at `@seb@seb.now` needs the
opposite direction too — but WebFinger resolution for that handle requires
`GET https://seb.now/.well-known/webfinger` to be answered by something at
that exact host, which a static site can't do on its own. `functions/` is
a DigitalOcean Functions project (a `functions`-type App Platform
component, free under DO's per-team 90,000 GiB-second/month allowance)
added to the app spec to give `seb.now` real endpoints at that host:
`/.well-known/webfinger` and `/ap/inbox` (plus `/mcp` and `/mcp/user`, see above). Each
function is a thin proxy forwarding to the `activitypub` Supabase Edge
Function and relaying the response back unchanged, keeping the actual
protocol logic in one runtime. `/ap/actor` is **not** proxied: its ingress
rule is a `redirect` (308, `authority: yoxrhqlzsqwfjmsjpari.supabase.co`,
`uri: /functions/v1/activitypub/ap/actor`), so the actor document comes
straight from Supabase — see "DO Functions can't serve the actor" below.

That Supabase function implements the real protocol, hand-rolled (not
Fedify): a single site-wide `Person` actor (not per-profile — the local
`profiles`/`follows` tables model something else, a profile following
someone; this models the world following the site), with a real RSA
keypair for HTTP Signatures, a `public.ap_followers` table, and signed
`Accept` replies to `Follow` activities. What's built:

- **WebFinger** (`/.well-known/webfinger?resource=acct:seb@seb.now`) —
  returns a real JRD pointing at the actor.
- **Actor document** (`/ap/actor`) — a `Person` with `publicKey` (fetched
  from Vault at request time, not embedded in source).
- **Inbox** (`POST /ap/inbox`) — verifies the sender's HTTP Signature in
  either scheme: RFC 9421 HTTP Message Signatures (`Signature-Input`,
  `Signature: sig1=:…:`, `Content-Digest` — what mastodon.social sends) or
  draft-cavage (RSA-SHA256 over `(request-target) host date digest`),
  fetching the sender's own actor doc for their public key with a signed
  GET (servers in Mastodon's secure mode 401 an unsigned one), then:
  `Follow` → upserts into `ap_followers` and delivers a signed `Accept`
  back to the follower's inbox; `Undo` of a `Follow` → deletes the
  follower row. A `Like` or `Announce` of one of our posts → an upvote on
  its link from a `public.remote_actors` row (the sender, with its
  `@user@host` handle); `Undo` of either removes that vote (so undoing one
  of a like+boost removes both's upvote). A public `Create(Note)` whose
  `inReplyTo` is one of our posts → a `replies` row (HTML content reduced
  to plain text, `ap_object_id` = the note's id); a `Delete` of it removes
  the reply. Followers-only/direct replies are ignored, since replies are
  public. Anything else is accepted (202) and logged.
- **Keys** — a 2048-bit RSA keypair (PKCS8 private / SPKI public PEM),
  generated once with `openssl` and stored in the `seb-now` project's
  Supabase Vault as `ap-actor-private-key` / `ap-actor-public-key`, read
  via a `public.get_vault_secret(secret_name text)` RPC (`execute` is
  revoked from `anon`/`authenticated`, so it's reachable only via the edge
  function's own `service_role` client). Rotating the key means regenerating both
  secrets and redeploying — nothing else references the key material
  directly.

- **Posts are links.** A post is an ordinary `links` row (`origin:
  'local'`, the text as `title`, `author: '@seb@seb.now'`, `url:
  https://seb.now/p/<id>`), so it's ranked, voted on and replied to like any
  link; `public.ap_posts(link_id, delivered_at)` marks which local links are
  federated. Publish with `select public.publish_post('text')`
  (service_role only), which inserts both rows. No deploy is needed: the feed
  is ranked client-side, and `seb.now/p/<id>` is served by the static site's
  catch-all document, whose page script pins that link to the top of the
  feed. The `ap_posts` insert trigger (`ap_posts_request_delivery`)
  `pg_net`-POSTs the function's `/ap/deliver`, which claims every row with
  `delivered_at is null` in one `UPDATE … RETURNING` and sends each as a
  signed `Create(Note)` (public, content HTML-escaped, `url` = the post page)
  to every follower inbox, shared inbox preferred. `/ap/deliver` is
  unauthenticated since it only sends rows already in the table. Posts aren't
  backfilled to later followers. `votes.voter_id`/`replies.author_id` are
  nullable for this: each row has exactly one of a local profile or a
  `remote_actor_id` (check constraints), and RLS still only lets users write
  their own. The actor
  advertises `outbox: https://seb.now/ap/outbox` and notes are
  `https://seb.now/ap/notes?id=<uuid>`, both 308-redirected to the function
  by DO ingress rules like `/ap/actor`'s. Note ids use a query string
  because a DO redirect keeps the query but drops the path after its
  matched prefix (`/ap/notes/<uuid>` would arrive as `/ap/notes`).

- **Readers are accounts too.** Every profile whose `handle` matches
  `^[a-z0-9_]{1,30}$` (the `profiles_handle_format` check; handles were
  already unique) is `@handle@seb.now`, except `seb`, reserved for the site
  actor. WebFinger answers any such handle; the actor is
  `https://seb.now/ap/actor?id=<profile id>` (a query string, for the same
  DO-redirect reason as note ids), with a keypair generated on first use and
  stored in `public.ap_actor_keys` (service_role only). Every local comment
  (a `replies` row) is sent as that account's `Create(Note)` (`id:
  https://seb.now/ap/notes?reply=<reply id>`). On a federated post it's a
  reply (`inReplyTo` the post, mentioning `@seb`) sent to the site's
  followers, the author's followers and every remote actor already voting or
  replying on that post (`remote_actors.inbox_url` / `shared_inbox_url`). On
  any other link it's the reader's own post sharing the link (their text,
  then the link, which Mastodon turns into a preview card), sent to the
  author's followers, and the site actor then `Announce`s it to the site's
  followers, since Mastodon only shows a post to followers of its author. A
  statement trigger on `replies` calls `/ap/deliver-replies`, which runs
  `claim_federated_replies()` to mark each pending comment `ap_state =
  'sent'` or `'local'` (no usable handle, or over
  `REPLIES_FEDERATED_PER_HOUR` per author) and return its link.
  Deleting a sent reply triggers `/ap/delete-reply`, which sends a `Delete`
  only once the row is really gone. Both reply triggers are `security
  definer`, since site users insert/delete replies through RLS and can't
  call `pg_net`. Remote actors can follow a reader's account too
  (`ap_followers.profile_id`; null = the site actor), and remote replies to a
  sent reply land on the same post.

**No addresses in code.** The site's origin, its actor's username and the
Supabase functions base URL live in `public.app_settings` (`site_origin`,
`site_actor_username`, `functions_url`; service_role only, filled per
environment, never by a migration). SQL reads them through
`public.app_setting(key)` (the `ap_posts`/`replies` delivery triggers and
`publish_post`); the `activitypub` function loads them once per boot, with
the same cold-boot retry as its Vault read, and derives every actor, inbox,
outbox and note URL from them; the page script uses `location.host`. The DO
proxies build the Supabase URL from `SUPABASE_URL`, which `project.yml`
passes through from the functions component's env in the app spec. Earlier
migrations that inlined addresses are superseded by the functions redefined
in `20260928190000_fediverse_user_actors.sql`.

**Not built yet**: any automatic boosting. Per the earlier
design discussion, a boost should follow a deliberate human upvote on a
link, not ingestion volume — that wiring (upvote → signed `Announce` to
followers) doesn't exist yet. Also unbuilt: replay/nonce protection on
inbound signatures (a captured, still-valid signed request could be
replayed within its clock-skew tolerance), and a `followers` collection
endpoint (the actor doc omits the `followers` field rather than publish a
dead link).

Verified end-to-end against a real, independently-signed request (a
temporary mock remote actor + keypair, deleted after testing): a properly
signed `Follow` is verified, stored in `ap_followers`, and answered with a
correctly-signed `Accept` delivered back to the follower's inbox — not
just `curl`ing the stub for a canned response.

**HTTP Signature header forwarding through the DO proxy.** The `/ap/inbox`
DO Function must forward the sender's original `Date`, `Digest`, and
`Signature` headers to the Supabase function unmodified (`web: raw`'s
`args.http.headers`, lowercased) — signature verification checks these
exact bytes. Since the request reaches the Supabase function proxied
through an internal DO→Supabase hop (not `seb.now` directly), the
`(request-target)` and `host` values used to reconstruct the sender's
original signing string are **hardcoded** in the Supabase function
(`post /ap/inbox`, `seb.now`) rather than read from the proxied request —
that's what the sender actually signed against, since our own actor
document is what told them `inbox: https://seb.now/ap/inbox` in the first
place.

**DO Functions can't serve the actor — two gateway limits.** DO's
OpenWhisk-based functions gateway (a) 400s any request whose `Accept` header
doesn't allow plain JSON (`application/activity+json`, `ld+json`, `jrd+json`,
even `text/html` → `Incomplete web function path`; no `Accept`, `*/*` or
`application/json` pass), before the function runs, on every function route;
and (b) 400s a `+json`-suffixed response `Content-Type` under `web: raw`
(`Messages.httpContentTypeError`). Mastodon fetches actors with
`Accept: application/activity+json, application/ld+json` and, since its
CVE-2024-23832 fix, only accepts an actor whose response `Content-Type` is
`application/activity+json` (or `ld+json` with the ActivityStreams profile)
— `valid_activitypub_content_type?` in `json_ld_helper.rb`. So a proxied
actor fails both ways. Hence the `/ap/actor` 308 redirect to Supabase, which
sends `application/activity+json`: Mastodon's HTTP client follows up to 3
redirects and only checks that the JSON `id` equals the URL it asked for
(`https://seb.now/ap/actor`), not the final host. The other routes survive
the gateway: Mastodon's WebFinger lookup sends
`Accept: application/jrd+json, application/json` and checks link `type`s in
the body, not the response header (so WebFinger stays `application/json`),
inbox deliveries send no restrictive `Accept`, and MCP clients send
`application/json, text/event-stream`. A new route whose clients send a
non-JSON `Accept` (or need a `+json` response type) should be a redirect to
Supabase too, not a proxied function.

Two non-obvious things had to be right simultaneously for this to route at
all — get either wrong and it silently 404s or 400s even though the build
succeeds:

- **`web: raw`, not `web: true`, in `project.yml`.** `web: true` actions
  build and deploy fine but 400 through App Platform's custom
  `ingress.rules` with OpenWhisk's `Incomplete web function path. The path
  must contain /$namespace/$package/$function` error — `web: raw` actions
  resolve correctly at the same 2-segment `package/function` address.
  Confirmed by finding a working reference app
  (`rarebit-one/rarebit-static-v3`) using the identical pattern. Handlers
  read `args.http.{method,queryString,body,isBase64Encoded,headers}` under
  raw mode (DO's own envelope, not flattened top-level params, and not
  OpenWhisk's classic `__ow_*` keys, though those are also still present
  alongside `http`).
- **The ingress `match.path.prefix` must equal the full target path with
  an empty remainder** — i.e. `rewrite` must fully supply the
  `package/function` address itself, with nothing left over from the
  original request path to append. A broader prefix (e.g. `/ap` catching
  both `/ap/actor` and `/ap/inbox`, rewritten with the remainder appended)
  reproduces the *same* `Incomplete web function path` 400 as `web: true`
  did, even under `web: raw` — DO's rewrite-then-append doesn't resolve to
  a valid function path for functions components, contrary to what the
  App Spec reference's generic rewrite semantics would suggest. Current
  `ingress.rules`: `/.well-known/webfinger` → `rewrite: /wellknown/webfinger`,
  `/ap/inbox` → `rewrite: /ap/inbox`, `/mcp` → `rewrite: /mcp/server`,
  `/mcp/user` → `rewrite: /mcp/user` —
  one exact-match rule per function, not one broader rule per package
  (plus the `/ap/actor`, `/ap/outbox` and `/ap/notes` redirect rules, and
  `/` → the static site last).

Both of these were confirmed by testing against a real, independently
working app with the same shape (not guessed blindly) — if either changes
again in the future (new function added, path changed), extend the same
one-rule-per-function, `web: raw` pattern rather than reintroducing a
broader prefix.

## Review-comment workflow

When the user leaves review comments on an open PR, address them in a loop:

- Spawn one subagent per unresolved comment/thread. Each subagent resolves
  its comment independently (its own diagnosis + fix + push), rather than
  one agent working through the list serially.
- Before spawning, fetch the full list of comments already posted on the
  PR — both resolved and unresolved — so a new subagent doesn't redo work
  another subagent already finished, and doesn't miss context from a
  comment adjacent to the one it's assigned.

## Multi-PR conflict queue

When a new PR is opened (by you or a subagent), before treating it as
ready to merge:

1. Check it for merge conflicts against every other currently open PR,
   not just against the base branch.
2. **No conflict** — proceed normally.
3. **Conflict** — do not resolve it ad hoc by rewriting one PR's history
   against the other. Put the new PR in a queue instead.
4. While a PR sits in the queue, look for a way to split it — or the PR(s)
   it conflicts with — into two independent parts along a boundary that
   shrinks the overlapping surface area (e.g. separate files/modules each
   PR touches). After a split, re-run the conflict check on the resulting
   PRs before letting either out of the queue.

The goal is to minimize merge-conflict surface area between concurrently
open PRs, not to avoid opening PRs — many small, independent PRs are
preferred over one large one.

## Constants, not hardcoded metaparameters

Metaparameters (hyperparameters, thresholds, tolerances, and identifiers
naming an external resource like a model) live in `src/seb_now/constants.py`
as named values — never as bare literals inline in code. A string that
names one of a fixed set of external things (e.g. a pretrained model id)
is a `StrEnum` member there, not a raw string.

In particular, a call that instantiates a class (`nn.MultiheadAttention(...)`,
`SentenceTransformer(...)`) must not take a literal
`int`/`float`/`str`/`bool` argument — reference a name from `constants.py`
instead. `tests/test_constants_convention.py` asserts this in CI by
AST-scanning `src/seb_now/*.py` and `research/*.py` for class-instantiation
calls with literal arguments (not `tests/`, where literal fixtures are
normal pytest style, and not stdlib idioms like `TypeVar("V")`, where the
literal *is* the name rather than a metaparameter — see the exclusion list
in that test for the exact scope).

This does not extend to every literal anywhere (`range(0, n)`, `.unsqueeze(0)`,
a `torch.manual_seed(0)` reproducibility seed) — only to values instantiating
a class where the choice of value is itself a design decision worth naming.

The Edge Functions have the same rule in `supabase/functions/_shared/constants.ts`:
every metaparameter (model ids, limits, thresholds, timeouts, secret names,
external services' addresses) lives there in a frozen namespace per function
(`TOPIC_LABEL.LINKS_PER_RUN`, `JEV.MODEL`, shared ones like `JEV`/`INGEST` once),
and `ENV` is the only place the environment is read (lazy getters, so importing
it reads nothing). `tests/test_edge_constants.py` fails on a top-level
`UPPER_CASE` const or a `Deno.env.get` anywhere else; a regex literal is exempt,
and protocol tables, Jev prompt schemas, sentinel option keys and values derived
at boot go in its `ALLOWED` with a one-line reason (stale entries fail too).

## Data lives in tables, not module-level collections

A list, tuple, set or dict written out at module scope is usually *data*
(which domains are mainstream media, which channels to follow), and data
belongs in a Supabase table the code reads — e.g. `public.sources` for the
ingest functions, `public.domain_source_types` for `classify_source` (which
takes the mapping as an argument; `site.py` loads it at build time).
`tests/test_no_module_level_collections.py`
(`test_no_list_declaration_in_outer_scope`) AST-scans `src/seb_now/*.py` and
`research/*.py` for module-level collection literals, including
`frozenset({...})`-style wrappers and comprehensions. A collection that is
genuinely code (an escape table, a security allowlist) goes in that test's
`ALLOWED` with a one-line reason; stale `ALLOWED` entries fail the test too.
The rule is Python-only — `ast` can't read the TypeScript Edge Functions, whose
module-level arrays today are protocol/schema (MCP `TOOLS`, header lists), not
data.
