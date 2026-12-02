-- Sites and the files linked to concepts.
--
-- A site is a concept like any other: an entity under the kind `entity.site`,
-- named by its brand ("openfeed.dev", "seb.now"). The built-in site has no
-- owner; a reader's own site is owned like their styles are. Which site a
-- request is for is the host it came in on: `site_hosts` maps each host to its
-- site, one host per site marked primary (its canonical address). Rows are
-- addresses, so they're filled per environment by hand, never by a migration
-- (see "No addresses in code").
--
-- Concepts can carry files: an icon, a banner, later anything else.
-- `concept_files` links a Storage object in the public `concept-files` bucket
-- to an entity under a role ("icon", "banner"), one file per role. Only a real
-- account (`is_permanent()`) uploads, only into its own folder
-- (`<auth.uid()>/…`), and only links files to concepts it owns. The bucket takes
-- PNG, WebP and JPEG only, never SVG (an SVG can carry script), up to 2 MiB.
-- Uploads are named by their content hash, so the CDN can keep each name for a
-- year and replacing a file is linking a new name.
--
-- `site_brands` is what the page build reads: every host with its site's
-- name, owner and files. `fediverse_host()` exposes the host federated handles
-- live on (`app_settings.site_origin`), so the page can preview a reader's
-- handle without reading `app_settings` itself.

insert into public.kinds (path, label, description) values
  ('entity.site', 'site',
   'A site this app serves: its name brands the pages on the hosts that serve it.')
on conflict (path) do nothing;

create table public.site_hosts (
  host text primary key
    check (host ~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$'),
  site_id uuid not null references public.entities (id) on delete cascade,
  is_primary boolean not null default false
);

create unique index site_hosts_one_primary on public.site_hosts (site_id) where is_primary;

-- A host serves a site, never another kind of entity.
create function public.site_hosts_site_is_site()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  perform public.must(
    exists (select from public.entities e where e.id = new.site_id and e.kind_path::text = 'entity.site'),
    'site_hosts.site_id must be an entity of kind entity.site');
  return new;
end;
$$;

create trigger site_hosts_site_is_site
before insert or update of site_id on public.site_hosts
for each row execute function public.site_hosts_site_is_site();

alter table public.site_hosts enable row level security;
create policy "site hosts are publicly readable" on public.site_hosts
  for select to anon, authenticated using (true);
-- Truncate too: it bypasses RLS.
revoke insert, update, delete, truncate, references, trigger on public.site_hosts from anon, authenticated;

create table public.concept_files (
  id uuid primary key default gen_random_uuid(),
  entity_id uuid not null references public.entities (id) on delete cascade,
  owner_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  role text not null check (role ~ '^[a-z][a-z_]{1,31}$'),
  path text not null unique check (path ~ '^[0-9a-f-]{36}/[A-Za-z0-9._/-]{1,200}$' and path !~ '\.\.'),
  created_at timestamptz not null default now(),
  unique (entity_id, role)
);

alter table public.concept_files enable row level security;
create policy "concept files are publicly readable" on public.concept_files
  for select to anon, authenticated using (true);
-- A real account links a file from its own folder to a concept it owns.
create policy "Accounts link their own files to their own concepts" on public.concept_files
  for insert to authenticated
  with check (
    owner_id = (select auth.uid())
    and public.is_permanent()
    and split_part(path, '/', 1) = (select auth.uid())::text
    and exists (select from public.entities e where e.id = entity_id and e.owner_id = (select auth.uid()))
  );
create policy "Accounts relink their own files" on public.concept_files
  for update to authenticated
  using (owner_id = (select auth.uid()))
  with check (
    owner_id = (select auth.uid())
    and public.is_permanent()
    and split_part(path, '/', 1) = (select auth.uid())::text
    and exists (select from public.entities e where e.id = entity_id and e.owner_id = (select auth.uid()))
  );
create policy "Owners unlink their own files" on public.concept_files
  for delete to authenticated
  using (owner_id = (select auth.uid()));
grant select, insert, update, delete on public.concept_files to authenticated;
grant select on public.concept_files to anon;
revoke insert, update, delete on public.concept_files from anon;
-- Truncate bypasses RLS, so no client gets it.
revoke truncate, references, trigger on public.concept_files from anon, authenticated;

-- Merging an anonymous session into an account carries its links along; the
-- account's own file wins a role both have on the same concept. One composite
-- key group (entity and role together), not two: separate groups would drop an
-- anonymous icon on one concept because the account has an icon on another.
insert into public.account_columns (tbl, col, strategy, conflict_keys) values
  ('public.concept_files', 'owner_id', 'move', '{"entity_id,role"}');

-- The bucket. Public reads go through Storage's CDN by URL; writes need the
-- policies below.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('concept-files', 'concept-files', true, 2097152, array['image/png', 'image/webp', 'image/jpeg'])
on conflict (id) do nothing;

create policy "Accounts upload into their own concept-files folder" on storage.objects
  for insert to authenticated
  with check (
    bucket_id = 'concept-files'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and public.is_permanent()
  );
create policy "Accounts read their own concept-files" on storage.objects
  for select to authenticated
  using (bucket_id = 'concept-files' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy "Accounts remove their own concept-files" on storage.objects
  for delete to authenticated
  using (bucket_id = 'concept-files' and (storage.foldername(name))[1] = (select auth.uid())::text);

-- What the build reads: every host, its site and the site's icon and banner.
create view public.site_brands
with (security_invoker = true)
as
select
  h.host,
  h.is_primary,
  e.id as site_id,
  e.name,
  e.owner_id,
  (select f.path from public.concept_files f where f.entity_id = e.id and f.role = 'icon') as icon_path,
  (select f.path from public.concept_files f where f.entity_id = e.id and f.role = 'banner') as banner_path
from public.site_hosts h
join public.entities e on e.id = h.site_id;

grant select on public.site_brands to anon, authenticated;

-- The host federated handles live on, from app_settings.site_origin
-- ("https://openfeed.dev" → "openfeed.dev").
create function public.fediverse_host()
returns text
language sql
stable
security definer
set search_path = ''
as $$
  select split_part(public.app_setting('site_origin'), '/', 3)
$$;

grant execute on function public.fediverse_host() to anon, authenticated;
