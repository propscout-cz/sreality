-- 783: a tip, a private pipeline card on a property that has no ad yet (#2722, spec #2491 W5).
--
-- THE RULING (operator, 2026-12-02, design "A" on #2491). A broker says a property is coming to market before any ad
--   exists; the operator puts it on the board at once. A tip is a PRIVATE, per-account record, never market data: not in
--   Browse, the map, statistics, a watchdog or another account. It shows on the owner's board as a card, and to the
--   accounts the board is shared with, under the pipeline-share rules (rules 18, 22).
--
-- RULE 15: A PROPERTY BORN BEFORE ITS FIRST AD. birth_tip_property() is the second and last birth path beside the
--   straggler-attach (scraper.db.NEW_SINGLETONS_SQL); only the tip route (api/tips.py) calls it, pinned by
--   tests/test_recompute_property_stats.py::test_a_property_is_born_two_ways. It inserts a bare row in the shape the
--   daily sweep's no-ads reset leaves a property with no ads (not on the market, no sources, no pointers), so the sweep
--   writes nothing to it and no Health cell counts it as a live property missing from Browse. Nothing serves it: every
--   surface places a property by its location ad, and it has none.
-- THE GATE: the API's tenant transaction runs as `authenticated`, which may not insert into `properties`, and PostgREST
--   reaches any function `authenticated` may execute. So the function is SECURITY DEFINER and refuses every login but
--   `tenant_pool` (session_user survives SET ROLE and SECURITY DEFINER; migration 712's gate): a browser cannot call it.
--
-- RULE 25: THE PLACE IS THE OPERATOR'S TEXT. place_text is what the operator typed or picked; place_level + place_code
--   name the picked suggestion's register unit, both or neither. Stored on the tip, never in listing_location.
--
-- THE TABLE is the twelfth curation table and a BOARD table: its policy reads acting_account_ids(true), like the three
--   pipeline tables, so a read share reads it (on GET) and an edit share writes it; every delegated write is stamped
--   (stamp_delegated_edit), and a change moves the account's `board` curation clock (migration 696). It follows a merge
--   through PROPERTY_CARRIERS (toolkit/property_carriers.py, rule 18): every row moves to the survivor, with no carry
--   row, so a split leaves it where it is (the artifact link's shape). No unique key: two tips merged onto one property
--   both stay; the board shows the newest.
--
-- THE BOARD reads it: pipeline_board_public is restated from its latest body (641) with one column APPENDED, `tip`,
--   the newest tip on the card's property as a JSON object (NULL for a card with no tip). A scalar subquery, as 641's
--   stamps: a reader that never selects it never evaluates it. RLS on property_tips scopes it to the reader's board.
--
-- Additive: a new table, its index, policy, triggers and function, and one appended view column. Apply before the API
--   code (the route calls the function; the board selects the column). Idempotent where Postgres allows it.
-- ROLLBACK: forward only (rule 1): restate 641's pipeline_board_public body, drop the function and the table.

set lock_timeout = '5s';

begin;

create table if not exists property_tips (
  id            bigint      generated always as identity primary key,
  account_id    uuid        not null references accounts(id) on delete cascade,
  property_id   bigint      not null references properties(id),
  category_main text        not null check (category_main in ('byt', 'dum', 'pozemek', 'komercni', 'ostatni')),
  category_type text        check (category_type in ('prodej', 'pronajem')),
  price_czk     bigint      check (price_czk > 0),
  broker_id     bigint      references brokers(id),
  broker_name   text        check (broker_name is null or btrim(broker_name) <> ''),
  place_text    text        check (place_text is null or btrim(place_text) <> ''),
  place_level   text        check (place_level in ('kraj', 'okres', 'obec', 'cast_obce', 'ulice', 'momc',
                                                   'adresni_misto')),
  place_code    bigint,
  note          text        check (note is null or btrim(note) <> ''),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  constraint property_tips_place_whole check ((place_level is null) = (place_code is null)),
  constraint property_tips_place_named check (place_code is null or place_text is not null)
);
create index if not exists property_tips_property_idx on property_tips (property_id);
create index if not exists property_tips_account_idx on property_tips (account_id);

alter table property_tips enable row level security;
revoke all on property_tips from anon, authenticated;
grant select, insert, update, delete on property_tips to authenticated;
drop policy if exists property_tips_tenant_rw on property_tips;
create policy property_tips_tenant_rw on property_tips
  for all to authenticated
  using (account_id in (select acting_account_ids(true)))
  with check (account_id in (select acting_account_ids(true)));

comment on table property_tips is
  'A tip (migration 783, #2722): an account''s private record of a property coming to market before any ad '
  'exists, a card on its board. Never market data. Its property is born by birth_tip_property(); its place is '
  'the operator''s text (+ the picked register unit), never listing_location. A board table: a read share reads '
  'it, an edit share writes it. Follows a merge (PROPERTY_CARRIERS).';

drop trigger if exists property_tips_delegated_edit on property_tips;
create trigger property_tips_delegated_edit
  after insert or update or delete on property_tips
  for each row when (acting()) execute function stamp_delegated_edit('id');

drop trigger if exists property_tips_curation_clock on public.property_tips;
create constraint trigger property_tips_curation_clock
  after insert or update or delete on public.property_tips
  deferrable initially deferred for each row execute function public.bump_curation_clock('board');

-- THE BIRTH LEDGER: one row per account, the number of tip properties it has ever born. A deleted tip leaves its
--   property (rule 3), so the bound is on births for life, not on tips held. Account only: it names no property.
--   No policy and no grant: only the definer function below reads or writes it.
create table if not exists tip_births (
  account_id uuid    primary key references accounts(id) on delete cascade,
  born       integer not null check (born >= 1)
);
alter table tip_births enable row level security;
revoke all on tip_births from public, anon, authenticated;
comment on table tip_births is
  'How many tip properties an account has ever born (migration 783, #2722). Written only by '
  'birth_tip_property(account, limit), which refuses a birth past the limit. An abuse rail, not history.';

create or replace function public.birth_tip_property(p_account uuid, p_limit integer) returns bigint
language plpgsql security definer set search_path = '' as $$
declare
  v_id bigint;
  v_born integer;
begin
  if session_user <> 'tenant_pool' then
    raise exception 'a tip''s property is born through the API (migration 783)' using errcode = 'insufficient_privilege';
  end if;
  -- One atomic statement: the conflict path locks the account's row, so two requests at the edge cannot both pass.
  insert into public.tip_births as b (account_id, born)
  select p_account, 1 where p_limit >= 1
  on conflict (account_id) do update set born = b.born + 1 where b.born < p_limit
  returning b.born into v_born;
  if v_born is null then
    raise exception 'this account has born its % tip properties (migration 783)', p_limit
      using errcode = 'program_limit_exceeded';
  end if;
  insert into public.properties (is_active, source_count, all_sources, active_sources)
  values (false, 0, array[]::text[], array[]::text[])
  returning id into v_id;
  return v_id;
end $$;
revoke all on function public.birth_tip_property(uuid, integer) from public, anon, authenticated;
grant execute on function public.birth_tip_property(uuid, integer) to authenticated;
comment on function public.birth_tip_property(uuid, integer) is
  'Rule 15''s second birth path (migration 783, #2722): a bare property with no ad, for a tip. Called only by '
  'the tip route (api/tips.py) in the transaction that writes the tip and its card; refuses any login but tenant_pool, '
  'and any birth past the account''s lifetime limit (tip_births).';

-- 641's body, unchanged, with `tip` appended.
create or replace view pipeline_board_public
with (security_invoker = true) as
  select
    pp.property_id,
    pp.stage_id,
    pp.board_position,
    pp.entered_stage_at,
    pp.added_at,
    p.sreality_id,
    p.source,
    p.source_id_native,
    p.listing_id,
    p.category_main,
    p.disposition,
    p.subtype,
    p.area_m2,
    p.price_czk,
    p.mf_gross_yield_pct,
    p.total_price_change_pct,
    p.price_change_count,
    p.obec_id,
    p.okres_id,
    p.region_id,
    p.obec,
    p.is_active,
    p.category_type,
    p.price_per_m2,
    p.price_per_m2_basis,
    p.display_label,
    p.cast_obce_id,
    p.ulice_id,
    pp.edited_by_account_id,
    pp.edited_at,
    (select jsonb_build_object('id', t.id, 'category_main', t.category_main, 'category_type', t.category_type,
                               'price_czk', t.price_czk, 'broker_id', t.broker_id, 'broker_name', t.broker_name,
                               'place_text', t.place_text)
       from property_tips t
      where t.property_id = pp.property_id
      order by t.created_at desc, t.id desc
      limit 1) as tip
  from property_pipeline_public pp
  left join properties_public p on p.property_id = pp.property_id;

revoke all on public.pipeline_board_public from public, anon, authenticated;
grant select on public.pipeline_board_public to authenticated;

do $post$
begin
  if not (select relrowsecurity from pg_class where oid = 'public.property_tips'::regclass) then
    raise exception '783: RLS is off on property_tips';
  end if;
  if (select count(*) from pg_policies where schemaname = 'public' and tablename = 'property_tips') <> 1
     or not exists (select 1 from pg_policies
                     where schemaname = 'public' and tablename = 'property_tips'
                       and policyname = 'property_tips_tenant_rw' and cmd = 'ALL'
                       and roles = array['authenticated']::name[]
                       and position('acting_account_ids(true)' in qual) > 0
                       and position('acting_account_ids(true)' in with_check) > 0) then
    raise exception '783: property_tips must carry exactly its board-grade tenant policy';
  end if;
  if has_table_privilege('anon', 'public.property_tips', 'SELECT')
     or has_function_privilege('anon', 'public.birth_tip_property(uuid, integer)', 'EXECUTE')
     or not has_function_privilege('authenticated', 'public.birth_tip_property(uuid, integer)', 'EXECUTE') then
    raise exception '783: grants drifted';
  end if;
  if not (select relrowsecurity from pg_class where oid = 'public.tip_births'::regclass)
     or exists (select 1 from pg_policies where schemaname = 'public' and tablename = 'tip_births')
     or has_table_privilege('authenticated', 'public.tip_births', 'SELECT')
     or has_table_privilege('anon', 'public.tip_births', 'SELECT') then
    raise exception '783: tip_births must be closed to every browser role';
  end if;
  if (select count(*) from pg_trigger t
       where t.tgfoid = 'public.bump_curation_clock()'::regprocedure and not t.tgisinternal
         and t.tgconstraint <> 0 and t.tgdeferrable and t.tginitdeferred and t.tgenabled = 'O') <> 15 then
    raise exception '783: expected 15 deferred, enabled curation-clock triggers';
  end if;
  if (select count(*) from pg_trigger
       where tgrelid = 'public.property_tips'::regclass and not tgisinternal
         and tgname in ('property_tips_delegated_edit', 'property_tips_curation_clock')) <> 2 then
    raise exception '783: property_tips lacks its ledger or clock trigger';
  end if;
  if not exists (select 1 from pg_class
                  where oid = 'public.pipeline_board_public'::regclass
                    and reloptions @> array['security_invoker=true'])
     or not exists (select 1 from information_schema.columns
                     where table_schema = 'public' and table_name = 'pipeline_board_public'
                       and column_name = 'tip') then
    raise exception '783: pipeline_board_public lost security_invoker or lacks tip';
  end if;
end
$post$;

commit;

reset lock_timeout;
