-- Article text for the Bend project (SEB-107 step 2), read through the
-- content-read Edge Function with its own token, never service_role's key.
--
-- link_content.fts: the page text, English and French stemmed lexemes plus
-- unstemmed 'simple' ones, accent-folded like links.fts, so a claim's words
-- find the articles that discuss it, not only the ones whose title says so.
-- Adding a stored generated column rewrites link_content (about 12,000 rows,
-- 60 MB, about 110 s with its index in a dry run); no row or value changes.
-- That is close to the 2 min statement timeout, so this file allows itself more.

set local statement_timeout = '10min';

alter table public.link_content add column if not exists fts tsvector generated always as (
  to_tsvector('english'::regconfig, public.fold_text(coalesce(text, ''))) ||
  to_tsvector('french'::regconfig,  public.fold_text(coalesce(text, ''))) ||
  to_tsvector('simple'::regconfig,  public.fold_text(coalesce(text, '')))
) stored;

create index if not exists link_content_fts_idx on public.link_content using gin (fts);

-- The articles whose text best matches `q` (websearch syntax: "phrases",
-- -exclude, or), best first, then newest.
create or replace function public.content_search(q text, max_results integer default 10)
returns table(link_id uuid, url text, title text, created_at timestamptz, lang text, text text, rank real)
language sql
stable
set search_path to 'public', 'extensions'
as $$
  with query as (
    select websearch_to_tsquery('english'::regconfig, public.fold_text(q))
        || websearch_to_tsquery('french'::regconfig, public.fold_text(q))
        || websearch_to_tsquery('simple'::regconfig, public.fold_text(q)) as tsq
  )
  select l.id, l.url, l.title, l.created_at, c.lang, c.text, ts_rank_cd(c.fts, query.tsq)
  from query
  join public.link_content c on c.fts @@ query.tsq
  join public.links l on l.id = c.link_id
  where c.text is not null
  order by ts_rank_cd(c.fts, query.tsq) desc, l.created_at desc, l.id
  limit least(greatest(coalesce(max_results, 10), 1), 50)
$$;

-- Those articles' text, newest first; ids without text are left out.
create or replace function public.content_by_ids(ids uuid[])
returns table(link_id uuid, url text, title text, created_at timestamptz, lang text, text text)
language sql
stable
set search_path to 'public'
as $$
  select l.id, l.url, l.title, l.created_at, c.lang, c.text
  from public.links l
  join public.link_content c on c.link_id = l.id
  where l.id = any(ids[1:50]) and c.text is not null
  order by l.created_at desc, l.id
$$;

revoke execute on function public.content_search(text, integer) from public, anon, authenticated;
revoke execute on function public.content_by_ids(uuid[]) from public, anon, authenticated;
grant execute on function public.content_search(text, integer) to service_role;
grant execute on function public.content_by_ids(uuid[]) to service_role;
