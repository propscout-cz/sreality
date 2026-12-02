-- 750_file_portal.sql -- A PROPERTY FROM A FILE, W2 (spec #2491, ticket #2542): the eleventh portal, `file` --
-- a document an operator uploads (a PDF exposé), one file at a time. ADDITIVE: one table, one row, two nullable
-- columns and two bodies restated with one line each; nothing is dropped, renamed or rewritten.
--
-- 1. `documents`: the file portal's INDEX (scraper/file_main.py). One row per uploaded file, keyed on its sha256
--    (64 lowercase hex: the ad's source_id_native), with its private R2 key (`documents/<sha256>.pdf`), its name,
--    type and size, the uploader's account and two stamps. `ended_at` is the operator's "Inzerát skončil"
--    (POST /documents/{sha}/end): the walk lists `ended_at IS NULL` as its seen set, so an ended document leaves
--    the index, is nominated at VERIFY, and its detail fetch answers gone (rule 3); a re-upload clears it. Written
--    only by the API on the service role (api/ingest.py). RLS on with one read policy for `authenticated`: a
--    file-born ad is market data and its document opens for any signed-in user (ruling 2), so the browser may read
--    what names it -- six columns, never the bucket key nor the uploader (a column grant; 299's default ACL hands
--    a new table the whole row, so the table grant is revoked first). No write grant to any browser role.
-- 2. The `portals` row (rule 21's config row) in the table's current columns (663 dropped scrape_cadence_minutes):
--    kind 'scraper', enabled, supports_complete_walk (its walk lists its own table and always reaches the end),
--    sorted last, no home URL. `categories` NULL: scraper.portal._DEFAULTS holds its one agenda-wide descriptor; the
--    walk's 6 h cadence is code (FilePortal.walk_every_s, scraper/jobs.py). `operational_limits` pins what the global
--    layer (scraper_limits_global: detail_workers 4, detail_rate 2.0) would otherwise lay over the baked default:
--    two workers at two documents a second and the shared rate limiter, so the drain's deadline binds inside a
--    chunk (a large PDF's parse takes seconds).
-- 3. properties.newest_ad_at_file (MS19, 588's shape, as 649 gave `web`): nullable, no default, catalog-only. The
--    rollup (scripts/recompute_property_stats.py) splices one date per PORTAL_OPTIONS code with no fallback.
-- 4. browse_list gains the column FIRST, then browse_projection is restated with p.newest_ad_at_file appended LAST
--    (584's recipe; 649 and 665 did the same): sync_browse_list's positional insert and browse_list_visible()'s
--    `l.*` must never see the table narrower than the view. The body is 748's (the publication stamp alone, rule 16),
--    the newest file restating it, which IS the live definition (md5(pg_get_viewdef)
--    326b352a06c7cd81bd6210aeeee92552, read 2026-12-02; this file's: 1d3d4414470e5c97c32f5b3bfaec00de, both on PG 17 as
--    production and scripts/local_pg.sh render them). CREATE OR REPLACE keeps the view's ACL, reloptions and comment.
-- 5. rebuild_browse_list(): 658's body, the newest file restating it, which IS the live one (md5(prosrc)
--    5eadd1b0e2e9ff48654ac1d8e892a0cf, read 2026-12-02), with the eleventh partial index of 590's pattern, built on
--    browse_list_next and renamed with its ten siblings. CREATE OR REPLACE keeps its ACL (service_role only) and
--    posture (SECURITY DEFINER, search_path public).
-- No forced rebuild: no file advert exists yet, so the column is NULL on every row the next hourly rebuild (:45,
-- migration 740) copies, and that rebuild builds the index.
--
-- TWO TRANSACTIONS, in this order, because one would hold properties and browse_list together: the rollup holds
-- properties and then patches browse_list (sync_browse_list), so a single transaction taking both is a deadlock with
-- it. TX1 (the table, the row and the properties column) takes one lock on a hot relation under 588's 6 s limit;
-- TX2 takes the list rebuild's advisory key (631/636/649's idiom: queued under the lock limit, held to the commit,
-- so a rebuild that fires meanwhile skips and none can swap in a table built from the narrower view), then
-- browse_list FIRST (sync_browse_list's own order), the view, and the function. A failure between them leaves TX1's
-- additions, which are inert; a re-run completes TX2.
-- GATES. $pre$ (before TX1) and TX2's own gate refuse unless each body this file restates is the one it was written
-- against or this file's own (a re-run). A restatement merged meanwhile changes the md5 and refuses this file rather
-- than reverting it: rebase both bodies onto the newest one.
-- $post$ proves, in TX2: browse_projection's and browse_list's column lists equal and ending in newest_ad_at_file;
-- this file's two bodies by md5; the publication and consumer rules still in the view; both relations' ACLs and the
-- view's reloptions as they were; the rebuild's posture and ACL; the portals row; the documents table's RLS, policy
-- and grants.
--
-- APPLY through apply_migration.yml (--ref the W2 branch) once the PR is green, IMMEDIATELY BEFORE it merges (the
-- rollup writes newest_ad_at_file with no fallback, the walk reads `documents`), never through the MCP (it wraps
-- the file in one transaction). Not in the list rebuild's minutes (:45 to about :00, 740's hourly run: the advisory
-- wait hits the lock limit). Every statement is idempotent; a re-run is a no-op.
-- ROLLBACK: forward only (rule 1); none needed. `update portals set is_enabled = false where source = 'file'`
-- stops the walk; the table, the column and the index are inert without file adverts.
-- Verify:
--   select source, kind, is_enabled, operational_limits from portals where source = 'file';      -- one row
--   select count(*) from pg_attribute where attrelid = 'public.properties'::regclass
--      and attname like 'newest\_ad\_at\_%' and not attisdropped;                   -- 11
--   select relrowsecurity from pg_class where oid = 'public.documents'::regclass;   -- true

set lock_timeout = '6s';
set statement_timeout = '120s';

-- ---------------------------------------------------------------------------
-- 0. Preconditions, before any lock: the bodies this file restates.
-- ---------------------------------------------------------------------------
do $pre$
begin
  if md5(pg_get_viewdef('public.browse_projection'::regclass)) not in ('326b352a06c7cd81bd6210aeeee92552', '1d3d4414470e5c97c32f5b3bfaec00de') then
    raise exception '750 refused: browse_projection is not 748''s body nor this file''s (md5 %)',
      md5(pg_get_viewdef('public.browse_projection'::regclass));
  end if;
  if coalesce((select string_agg(md5(p.prosrc), ',') from pg_proc p
                 where p.pronamespace = 'public'::regnamespace and p.proname = 'rebuild_browse_list'), '')
       not in ('5eadd1b0e2e9ff48654ac1d8e892a0cf', 'af01af041c70c33b8ab3be3a773cd87e') then
    raise exception '750 refused: rebuild_browse_list() is not 658''s body nor this file''s, or has two overloads';
  end if;
end
$pre$;

-- ---------------------------------------------------------------------------
-- 1. TX1 -- the index, the portals row and the property's eleventh date.
-- ---------------------------------------------------------------------------
begin;

create table if not exists public.documents (
  sha256                 text        primary key check (sha256 ~ '^[0-9a-f]{64}$'),
  storage_key            text        not null,
  filename               text        not null,
  mime_type              text        not null,
  byte_size              integer     not null check (byte_size > 0),
  uploaded_by_account_id uuid        references public.accounts(id) on delete set null,
  uploaded_at            timestamptz not null default now(),
  ended_at               timestamptz
);

comment on table public.documents is 'Migration 750: the file portal''s index -- one row per document an operator uploaded (POST /listings/ingest/file), keyed on its sha256 (the file ad''s source_id_native). ended_at set = the operator ended the offer: the walk no longer sees it, the drain''s gone verdict closes the ad (rule 3). Written by the API on the service role only.';
comment on column public.documents.storage_key is 'The private R2 key of the bytes (documents/<sha256>.pdf); served only through GET /documents/{sha}, never presigned.';
comment on column public.documents.ended_at is 'When the operator ended the offer (POST /documents/{sha}/end); NULL = live. A re-upload of the same bytes clears it.';

alter table public.documents enable row level security;

-- 299's default ACL hands a new table SELECT on every column; the browser reads six of them.
revoke all on public.documents from anon, authenticated;
grant select (sha256, filename, mime_type, byte_size, uploaded_at, ended_at) on public.documents to authenticated;

do $policy$
begin
  if not exists (select 1 from pg_policies
                  where schemaname = 'public' and tablename = 'documents' and policyname = 'documents_read') then
    create policy documents_read on public.documents for select to authenticated using (true);
  end if;
end
$policy$;

insert into public.portals
  (source, label, kind, home_url, sort_order, is_enabled, supports_complete_walk, categories,
   split_threshold, operational_limits, operational_limits_updated_by)
values
  ('file', 'Soubor', 'scraper', null, 55, true, true, null,
   null, '{"detail_workers": 2, "detail_rate": 2.0, "shared_rate_limiter": true}'::jsonb, 'migration_750_file_portal')
on conflict (source) do nothing;

alter table public.properties
  add column if not exists newest_ad_at_file timestamptz;

comment on column public.properties.newest_ad_at_file is 'MS19 (migration 750): first sighting of this property''s newest file ad (an uploaded document), active or not; NULL with none. Written by the rollup.';

commit;

-- ---------------------------------------------------------------------------
-- 2. TX2 -- the rebuild key, the table, the projection, the rebuild.
-- ---------------------------------------------------------------------------
set lock_timeout = '5s';

begin;

do $lock$
begin
  perform pg_advisory_xact_lock(hashtext('rebuild_browse_list'));
  if not exists (select 1 from pg_attribute
                  where attrelid = 'public.properties'::regclass
                    and attname = 'newest_ad_at_file' and not attisdropped) then
    raise exception '750 refused: properties.newest_ad_at_file is missing (TX1 did not commit)';
  end if;
  if md5(pg_get_viewdef('public.browse_projection'::regclass)) not in ('326b352a06c7cd81bd6210aeeee92552', '1d3d4414470e5c97c32f5b3bfaec00de') then
    raise exception '750 refused: browse_projection changed since the precondition (md5 %)',
      md5(pg_get_viewdef('public.browse_projection'::regclass));
  end if;
  perform set_config('file_portal.pre', jsonb_build_object(
      'bp_acl', (select coalesce(c.relacl::text, '-') || ' ' || coalesce(c.reloptions::text, '-')
                   from pg_class c where c.oid = 'public.browse_projection'::regclass),
      'bl_acl', (select coalesce(c.relacl::text, '-')
                   from pg_class c where c.oid = 'public.browse_list'::regclass),
      'fn', (select p.prosecdef::text || ' ' || coalesce(p.proconfig::text, '-') || ' '
                    || coalesce(p.proacl::text, '-')
               from pg_proc p where p.oid = to_regprocedure('public.rebuild_browse_list()')))::text,
    true);
end
$lock$;

-- browse_list FIRST: the positional sync_browse_list insert and browse_list_visible()'s `l.*` read
-- the table against the view's shape, so the table is never narrower than the view.
alter table public.browse_list add column if not exists newest_ad_at_file timestamptz;

-- 748's body (the live definition); p.newest_ad_at_file appended LAST.
create or replace view browse_projection as
  select
      p.id as property_id,
      p.repr_listing_id as sreality_id,
      p.first_seen_at,
      p.last_seen_at,
      p.is_active,
      p.category_main,
      p.category_type,
      p.current_price_czk as price_czk,
      p.area_m2,
      p.disposition,
      st_y(ll.geom) as lat,
      st_x(ll.geom) as lng,
      p.has_balcony,
      p.has_parking,
      p.has_lift,
      p.building_type,
      p.condition,
      p.energy_rating,
      p.estate_area,
      p.usable_area,
      p.garden_area,
      p.category_sub_cb,
      p.furnished,
      p.terrace,
      p.cellar,
      p.garage,
      p.parking_lots,
      p.ownership,
      measure_tom_days(p.is_active, p.first_seen_at, p.last_seen_at) as tom_days,
      measure_price_per_m2(p.current_price_czk::numeric, p.area_m2, p.category_main, p.category_type) as price_per_m2,
      p.building_condition_level,
      p.apartment_condition_level,
      p.source,
      mf.mf_reference_rent_czk,
      mf.mf_gross_yield_pct,
      p.home_obec_pop,
      p.near_pop_5km,
      p.near_pop_15km,
      p.near_jobs_5km,
      p.near_jobs_15km,
      p.near_youth_5km,
      p.near_youth_15km,
      p.near_overall_5km,
      p.near_overall_15km,
      p.subtype,
      p.last_change_at,
      ll.obec_kod  as obec_id,
      ll.okres_kod as okres_id,
      ll.kraj_kod  as region_id,
      p.price_change_count,
      p.price_change_count_30d,
      p.price_change_count_90d,
      p.price_change_count_365d,
      p.total_price_change_pct,
      p.repr_listing_ref_id as listing_id,
      (select l.source_id_native from listings l where l.id = p.repr_listing_ref_id) as source_id_native,
      measure_price_per_m2_basis(p.category_main, p.category_type) as price_per_m2_basis,
      location_display_label(ll.street_name, ll.house_number_cp, ll.house_number_co,
                             ll.obec_name, ll.cast_obce_name, ll.country_code,
                             ll.country_status) as display_label,
      ll.cast_obce_kod as cast_obce_id,
      ll.uncertainty_radius_m,
      gr.rank::int as granularity_rank,
      public.plot_area_m2(p.category_main, p.area_m2::numeric,
                          p.estate_area::numeric) as plot_area_m2,
      ll.ulice_kod as ulice_id,
      coalesce(p.all_sources, '{}'::text[]) as all_sources,
      coalesce(p.active_sources, '{}'::text[]) as active_sources,
      p.source_count,
      p.newest_ad_at_sreality,
      p.newest_ad_at_bazos,
      p.newest_ad_at_idnes,
      p.newest_ad_at_maxima,
      p.newest_ad_at_ceskereality,
      p.newest_ad_at_bezrealitky,
      p.newest_ad_at_mmreality,
      p.newest_ad_at_remax,
      p.newest_ad_at_realitymix,
      (select measure_tom_observed(k.source, k.category_main, k.category_type, k.first_seen_at)
         from listings k where k.property_id = p.id
        order by (k.category_main is null or k.category_type is null), k.first_seen_at, k.id
        limit 1) as tom_observed,
      p.newest_ad_at_web,
      ll.street_name collate "cs-CZ-x-icu" as street_name,
      p.newest_ad_at_file
  from properties p
       left join listing_location ll on ll.listing_id = p.location_listing_ref_id
       left join location_granularity_rank gr on gr.granularity = ll.granularity
       left join lateral public.mf_reference(
           p.category_main, p.category_type, p.disposition, p.area_m2, p.current_price_czk,
           p.condition, p.has_balcony, p.terrace, p.furnished, p.garage, p.has_lift,
           p.building_type, ll.obec_kod, ll.katastr_kod, ll.country_status) mf on true
  where p.status = 'active'::text
    -- THE CONSUMER RULE (rule 25), read off the label join (522).
    and (ll.geom IS NOT NULL OR ll.country_status = 'foreign')
    -- THE PUBLICATION RULE (rule 16, operator ruling 2026-10-23): settled by the pipeline, or CAP old.
    and p.settled_at IS NOT NULL
  ;

-- 658's body (the live definition); the eleventh portal's partial index built and renamed with the ten.
create or replace function public.rebuild_browse_list()
returns void
language plpgsql
security definer
set search_path to 'public'
as $function$
declare
  t0 timestamptz := clock_timestamp();
  n  bigint;
  v_since timestamptz;
  v_ids   bigint[];
  v_gone  bigint;
  v_back  bigint;
begin
  -- Transaction-scoped: released by commit, rollback OR cancel (W13).
  if not pg_try_advisory_xact_lock(hashtext('rebuild_browse_list')) then
    raise notice 'rebuild_browse_list: previous run still active, skipping tick';
    return;
  end if;

  -- The re-patch window: the start of the previous run less a margin (a skipped tick only widens it).
  select coalesce(max(complete_through), now()) - interval '15 minutes' into v_since
    from derived_artifacts where name = 'browse_list';

  -- The map index is cheap only on a heap in its own order (2026-10-19); NULL lat/lng sort last.
  execute $q$
    create unlogged table browse_list_next as
    select * from browse_projection
    order by category_main, category_type, lat, lng
  $q$;
  execute 'create unique index browse_list_next_pk on browse_list_next (property_id)';
  execute 'create index browse_list_next_cat_first_seen_idx on browse_list_next (category_main, category_type, first_seen_at desc, property_id desc)';
  execute 'create index browse_list_next_obec_price_idx on browse_list_next (obec_id, category_type, price_czk, property_id, category_main, subtype, disposition, area_m2, is_active) where obec_id is not null';
  execute 'create index browse_list_next_okres_price_idx on browse_list_next (okres_id, category_type, price_czk, property_id, category_main, subtype, disposition, area_m2, is_active) where okres_id is not null';
  execute 'create index browse_list_next_region_price_idx on browse_list_next (region_id, category_type, price_czk, property_id, category_main, subtype, disposition, area_m2, is_active) where region_id is not null';
  execute 'create index browse_list_next_ulice_idx on browse_list_next (ulice_id) where ulice_id is not null';
  execute 'create index browse_list_next_newest_ad_at_sreality_idx on browse_list_next (category_main, category_type, newest_ad_at_sreality desc, property_id desc) where newest_ad_at_sreality is not null';
  execute 'create index browse_list_next_newest_ad_at_bazos_idx on browse_list_next (category_main, category_type, newest_ad_at_bazos desc, property_id desc) where newest_ad_at_bazos is not null';
  execute 'create index browse_list_next_newest_ad_at_idnes_idx on browse_list_next (category_main, category_type, newest_ad_at_idnes desc, property_id desc) where newest_ad_at_idnes is not null';
  execute 'create index browse_list_next_newest_ad_at_maxima_idx on browse_list_next (category_main, category_type, newest_ad_at_maxima desc, property_id desc) where newest_ad_at_maxima is not null';
  execute 'create index browse_list_next_newest_ad_at_ceskereality_idx on browse_list_next (category_main, category_type, newest_ad_at_ceskereality desc, property_id desc) where newest_ad_at_ceskereality is not null';
  execute 'create index browse_list_next_newest_ad_at_bezrealitky_idx on browse_list_next (category_main, category_type, newest_ad_at_bezrealitky desc, property_id desc) where newest_ad_at_bezrealitky is not null';
  execute 'create index browse_list_next_newest_ad_at_mmreality_idx on browse_list_next (category_main, category_type, newest_ad_at_mmreality desc, property_id desc) where newest_ad_at_mmreality is not null';
  execute 'create index browse_list_next_newest_ad_at_remax_idx on browse_list_next (category_main, category_type, newest_ad_at_remax desc, property_id desc) where newest_ad_at_remax is not null';
  execute 'create index browse_list_next_newest_ad_at_realitymix_idx on browse_list_next (category_main, category_type, newest_ad_at_realitymix desc, property_id desc) where newest_ad_at_realitymix is not null';
  execute 'create index browse_list_next_newest_ad_at_web_idx on browse_list_next (category_main, category_type, newest_ad_at_web desc, property_id desc) where newest_ad_at_web is not null';
  execute 'create index browse_list_next_newest_ad_at_file_idx on browse_list_next (category_main, category_type, newest_ad_at_file desc, property_id desc) where newest_ad_at_file is not null';
  execute 'create index browse_list_next_map_idx on browse_list_next (category_main, category_type, lat, lng) include (property_id, is_active, price_czk, disposition, subtype, area_m2, last_seen_at, first_seen_at) where lat is not null and lng is not null';
  execute 'analyze browse_list_next';
  execute 'select count(*) from browse_list_next' into n;

  execute 'drop table if exists browse_list';
  -- The DROP holds the browse_list lock, so every change that patched the old table has committed
  -- and every later one queues for the new one. Re-patch every property an identity change named
  -- since v_since: survivor, retired, previous, and where the moved ad sits now.
  select coalesce(array_agg(distinct x.pid), '{}') into v_ids
    from property_merge_events e
    cross join lateral (values (e.survivor_property_id), (e.retired_property_id), (e.prev_property_id),
                               ((select a.property_id from listings a where a.id = e.listing_ref_id))) as x(pid)
   where greatest(e.created_at, e.undone_at) >= v_since and x.pid is not null;
  if cardinality(v_ids) > 0 then
    execute 'delete from browse_list_next where property_id = any($1)' using v_ids;
    get diagnostics v_gone = row_count;
    execute 'insert into browse_list_next select * from browse_projection where property_id = any($1)' using v_ids;
    get diagnostics v_back = row_count;
    n := n - v_gone + v_back;
  end if;
  execute 'alter table browse_list_next rename to browse_list';
  execute 'alter index browse_list_next_pk rename to browse_list_pk';
  execute 'alter index browse_list_next_cat_first_seen_idx rename to browse_list_cat_first_seen_idx';
  execute 'alter index browse_list_next_obec_price_idx rename to browse_list_obec_price_idx';
  execute 'alter index browse_list_next_okres_price_idx rename to browse_list_okres_price_idx';
  execute 'alter index browse_list_next_region_price_idx rename to browse_list_region_price_idx';
  execute 'alter index browse_list_next_ulice_idx rename to browse_list_ulice_idx';
  execute 'alter index browse_list_next_newest_ad_at_sreality_idx rename to browse_list_newest_ad_at_sreality_idx';
  execute 'alter index browse_list_next_newest_ad_at_bazos_idx rename to browse_list_newest_ad_at_bazos_idx';
  execute 'alter index browse_list_next_newest_ad_at_idnes_idx rename to browse_list_newest_ad_at_idnes_idx';
  execute 'alter index browse_list_next_newest_ad_at_maxima_idx rename to browse_list_newest_ad_at_maxima_idx';
  execute 'alter index browse_list_next_newest_ad_at_ceskereality_idx rename to browse_list_newest_ad_at_ceskereality_idx';
  execute 'alter index browse_list_next_newest_ad_at_bezrealitky_idx rename to browse_list_newest_ad_at_bezrealitky_idx';
  execute 'alter index browse_list_next_newest_ad_at_mmreality_idx rename to browse_list_newest_ad_at_mmreality_idx';
  execute 'alter index browse_list_next_newest_ad_at_remax_idx rename to browse_list_newest_ad_at_remax_idx';
  execute 'alter index browse_list_next_newest_ad_at_realitymix_idx rename to browse_list_newest_ad_at_realitymix_idx';
  execute 'alter index browse_list_next_newest_ad_at_web_idx rename to browse_list_newest_ad_at_web_idx';
  execute 'alter index browse_list_next_newest_ad_at_file_idx rename to browse_list_newest_ad_at_file_idx';
  execute 'alter index browse_list_next_map_idx rename to browse_list_map_idx';
  execute 'grant select on browse_list to authenticated';
  execute 'revoke insert, update, delete, truncate on browse_list from anon, authenticated';

  if has_table_privilege('anon', 'browse_list', 'SELECT') then
    raise exception 'rebuild_browse_list: anon must never hold SELECT on browse_list -- refusing to publish this rebuild (see migration 374)';
  end if;

  update derived_artifacts
     set last_succeeded_at = now(),
         complete_through  = now(),
         last_duration_ms  = (extract(epoch from clock_timestamp() - t0) * 1000)::integer,
         last_rows         = n
   where name = 'browse_list';
  perform pg_notify('pgrst', 'reload schema');
end
$function$;

-- ---------------------------------------------------------------------------
-- Post-conditions (they hold on the empty replay schema too).
-- ---------------------------------------------------------------------------
do $post$
declare
  v_pre jsonb := current_setting('file_portal.pre')::jsonb;
  v_bp text[] := array(select a.attname::text from pg_attribute a
                        where a.attrelid = 'public.browse_projection'::regclass and a.attnum > 0
                          and not a.attisdropped order by a.attnum);
  v_bl text[] := array(select a.attname::text from pg_attribute a
                        where a.attrelid = 'public.browse_list'::regclass and a.attnum > 0
                          and not a.attisdropped order by a.attnum);
  v_src text := (select prosrc from pg_proc where oid = to_regprocedure('public.rebuild_browse_list()'));
begin
  if v_bp <> v_bl then
    raise exception '750: browse_projection and browse_list column lists differ';
  end if;
  if v_bp[array_length(v_bp, 1)] <> 'newest_ad_at_file' then
    raise exception '750: newest_ad_at_file is not browse_projection''s last column';
  end if;
  if md5(pg_get_viewdef('public.browse_projection'::regclass)) <> '1d3d4414470e5c97c32f5b3bfaec00de' then
    raise exception '750 did not land: browse_projection is not this file''s body (md5 %)',
      md5(pg_get_viewdef('public.browse_projection'::regclass));
  end if;
  -- 748's two rules, by their tokens (pg_get_viewdef re-spells the WHERE): the stamp alone, and the consumer rule.
  if pg_get_viewdef('public.browse_projection'::regclass) not like '%settled_at IS NOT NULL%'
     or pg_get_viewdef('public.browse_projection'::regclass) like '%first_seen_at +%'
     or pg_get_viewdef('public.browse_projection'::regclass) not like '%ll.geom IS NOT NULL%' then
    raise exception '750: browse_projection lost the publication rule (rule 16) or the consumer rule (rule 25)';
  end if;
  if md5(v_src) <> 'af01af041c70c33b8ab3be3a773cd87e'
     or v_src not like '%browse_list_next_newest_ad_at_file_idx on browse_list_next%'
     or v_src not like '%rename to browse_list_newest_ad_at_file_idx%' then
    raise exception '750 did not land: rebuild_browse_list() is not this file''s body';
  end if;
  if (select coalesce(c.relacl::text, '-') || ' ' || coalesce(c.reloptions::text, '-')
        from pg_class c where c.oid = 'public.browse_projection'::regclass) <> (v_pre->>'bp_acl') then
    raise exception '750: browse_projection ACL or reloptions changed';
  end if;
  if (select coalesce(c.relacl::text, '-') from pg_class c
       where c.oid = 'public.browse_list'::regclass) <> (v_pre->>'bl_acl') then
    raise exception '750: browse_list ACL changed';
  end if;
  if (select p.prosecdef::text || ' ' || coalesce(p.proconfig::text, '-') || ' ' || coalesce(p.proacl::text, '-')
        from pg_proc p where p.oid = to_regprocedure('public.rebuild_browse_list()')) <> (v_pre->>'fn') then
    raise exception '750: rebuild_browse_list() posture or ACL changed';
  end if;
  if has_function_privilege('anon', 'public.rebuild_browse_list()', 'execute')
     or has_function_privilege('authenticated', 'public.rebuild_browse_list()', 'execute') then
    raise exception '750: rebuild_browse_list() is callable by a browser role';
  end if;
  if not exists (select 1 from public.portals where source = 'file' and kind = 'scraper') then
    raise exception '750: the file portals row is missing';
  end if;
  if not (select relrowsecurity from pg_class where oid = 'public.documents'::regclass) then
    raise exception '750: documents has no row level security';
  end if;
  if not exists (select 1 from pg_policies
                  where schemaname = 'public' and tablename = 'documents' and policyname = 'documents_read'
                    and cmd = 'SELECT' and roles = '{authenticated}') then
    raise exception '750: documents has no authenticated read policy';
  end if;
  if has_table_privilege('anon', 'public.documents', 'select')
     or has_table_privilege('authenticated', 'public.documents', 'insert')
     or has_table_privilege('authenticated', 'public.documents', 'update')
     or has_table_privilege('authenticated', 'public.documents', 'delete')
     or has_column_privilege('authenticated', 'public.documents', 'storage_key', 'select')
     or has_column_privilege('authenticated', 'public.documents', 'uploaded_by_account_id', 'select')
     or not has_column_privilege('authenticated', 'public.documents', 'filename', 'select') then
    raise exception '750: documents grants are not read-six-columns for authenticated only';
  end if;
end
$post$;

commit;
