-- What the sites-and-concept-files migration reads beyond accounts_shape.sql:
-- the entity and kind columns it writes, the settings helper, and a stand-in
-- for the part of Supabase Storage's schema it touches (the buckets and
-- objects tables and `storage.foldername`, as Storage defines them).
set search_path = public, extensions;

alter table public.kinds add column label text, add column description text;
alter table public.entities
  add column name text,
  add column kind_path ltree references public.kinds (path);
insert into public.kinds (path, label) values ('entity', 'entity'), ('entity.style', 'style'),
  ('entity.style.layout', 'layout');
alter table public.entities enable row level security;
create policy "entities are publicly readable" on public.entities for select to anon, authenticated using (true);

create table public.app_settings (key text primary key, value text not null);
alter table public.app_settings enable row level security;
revoke all on public.app_settings from anon, authenticated;
create function public.app_setting(setting text) returns text language sql stable security definer
set search_path = public as $$
  select value from public.app_settings where key = setting
$$;

create schema storage;
grant usage on schema storage to anon, authenticated, service_role;
create table storage.buckets (
  id text primary key, name text not null, public boolean default false,
  file_size_limit bigint, allowed_mime_types text[]
);
create table storage.objects (
  id uuid primary key default gen_random_uuid(),
  bucket_id text references storage.buckets (id), name text, owner uuid
);
alter table storage.objects enable row level security;
grant all on storage.objects to anon, authenticated, service_role;
create function storage.foldername(name text) returns text[] language plpgsql immutable as $$
declare
  _parts text[];
begin
  select string_to_array(name, '/') into _parts;
  return _parts[1:array_length(_parts, 1) - 1];
end
$$;
