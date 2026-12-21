-- 785: who caught an event is a row of its own (one notification per market event, wave 1 of 3).
--
-- THE RULING (operator, 2026-12-21; it replaces 2026-11-25's "two watchdogs on one property = two alerts"). One
--   market event on one property is ONE notification per account. The watchdogs and collections that caught it are
--   its provenance, listed on it, never part of its identity. Until now a notification_dispatches row was keyed on
--   the event AND its source (653's eight-column identity), so a price step caught by a watchdog and a monitored
--   collection was written, counted and pushed twice (30 days to 2026-12-21: 46 such doubles of 730 alerts, and 28
--   properties told as a New match by two watchdogs within one pass).
--
-- WHAT THIS FILE ADDS. notification_dispatch_triggers: one row per (event, watchdog) or (event, collection).
--   `account_id` is the event's, so the table takes the standard tenant read policy and the notifications curation
--   clock (a trigger joining an event already in the feed re-reads the feed). Read-only to `authenticated`: the
--   producers and the merge carrier write it on the service role. Then the backfill: every existing alert's source,
--   on the row a tap opens (coalesce(duplicate_of, id): a merge keeps that one hop).
--
-- NOT HERE. The event's own identity (786: the fold of the past doubles, then the five-column unique index) and the
--   drop of notification_dispatches.subscription_id / collection_id / source_kind (787, destructive, operator's OK).
--
-- Additive and idempotent: re-run it after wave 1's code deploys, so the alerts the old producers wrote in between
--   get their trigger rows too. Safe against the deployed code, which never reads the table.
-- LOCKS: a brief SHARE ROW EXCLUSIVE on notification_dispatches, notification_subscriptions and collections for the
--   three foreign keys (lock_timeout 5 s); the backfill reads ~1,100 rows.
-- ROLLBACK: forward only (rule 1): drop the table.

set lock_timeout = '5s';

begin;

create table if not exists public.notification_dispatch_triggers (
  dispatch_id     uuid        not null references public.notification_dispatches(id) on delete cascade,
  account_id      uuid        not null references public.accounts(id) on delete cascade,
  subscription_id uuid        references public.notification_subscriptions(id) on delete cascade,
  collection_id   bigint      references public.collections(id) on delete cascade,
  created_at      timestamptz not null default now(),
  constraint notification_dispatch_triggers_one_source check (num_nonnulls(subscription_id, collection_id) = 1)
);
create unique index if not exists notification_dispatch_triggers_uq
  on public.notification_dispatch_triggers (dispatch_id, subscription_id, collection_id) nulls not distinct;
create index if not exists notification_dispatch_triggers_subscription_idx
  on public.notification_dispatch_triggers (subscription_id) where subscription_id is not null;
create index if not exists notification_dispatch_triggers_collection_idx
  on public.notification_dispatch_triggers (collection_id) where collection_id is not null;
create index if not exists notification_dispatch_triggers_account_idx
  on public.notification_dispatch_triggers (account_id);

alter table public.notification_dispatch_triggers enable row level security;
revoke all on public.notification_dispatch_triggers from public, anon, authenticated;
grant select on public.notification_dispatch_triggers to authenticated;
drop policy if exists notification_dispatch_triggers_tenant_read on public.notification_dispatch_triggers;
create policy notification_dispatch_triggers_tenant_read on public.notification_dispatch_triggers
  for select to authenticated
  using (account_id in (select public.current_account_ids()));

comment on table public.notification_dispatch_triggers is
  'Who caught an event (migration 785, rule 16): one row per watchdog or collection that told a '
  'notification_dispatches row. Provenance, never identity: two sources catching one market event share one '
  'event row. Written by the producers (api/notifications.py) and moved by the merge carrier '
  '(toolkit/property_carriers.Dispatches); read-only to authenticated.';

drop trigger if exists notification_dispatch_triggers_curation_clock on public.notification_dispatch_triggers;
create constraint trigger notification_dispatch_triggers_curation_clock
  after insert or update or delete on public.notification_dispatch_triggers
  deferrable initially deferred for each row execute function public.bump_curation_clock('notifications');

insert into public.notification_dispatch_triggers (dispatch_id, account_id, subscription_id, collection_id, created_at)
select coalesce(d.duplicate_of, d.id), d.account_id, d.subscription_id,
       case when d.source_kind = 'collection_monitor' then d.collection_id end, d.dispatched_at
  from public.notification_dispatches d
 where d.source_kind in ('watchdog', 'collection_monitor')
on conflict (dispatch_id, subscription_id, collection_id) do nothing;

commit;

do $post$
declare
  v_missing bigint;
begin
  if not (select relrowsecurity from pg_class where oid = 'public.notification_dispatch_triggers'::regclass) then
    raise exception '785: RLS is off on notification_dispatch_triggers';
  end if;
  if (select count(*) from pg_policies
       where schemaname = 'public' and tablename = 'notification_dispatch_triggers') <> 1
     or not exists (select 1 from pg_policies
                     where schemaname = 'public' and tablename = 'notification_dispatch_triggers'
                       and policyname = 'notification_dispatch_triggers_tenant_read' and cmd = 'SELECT'
                       and roles = array['authenticated']::name[]
                       and position('current_account_ids()' in qual) > 0) then
    raise exception '785: notification_dispatch_triggers must carry exactly its tenant read policy';
  end if;
  if has_table_privilege('anon', 'public.notification_dispatch_triggers', 'SELECT')
     or has_table_privilege('authenticated', 'public.notification_dispatch_triggers', 'INSERT')
     or has_table_privilege('authenticated', 'public.notification_dispatch_triggers', 'UPDATE')
     or has_table_privilege('authenticated', 'public.notification_dispatch_triggers', 'DELETE')
     or not has_table_privilege('authenticated', 'public.notification_dispatch_triggers', 'SELECT') then
    raise exception '785: grants drifted';
  end if;
  if (select count(*) from pg_trigger t
       where t.tgfoid = 'public.bump_curation_clock()'::regprocedure and not t.tgisinternal
         and t.tgconstraint <> 0 and t.tgdeferrable and t.tginitdeferred and t.tgenabled = 'O') <> 16 then
    raise exception '785: expected 16 deferred, enabled curation-clock triggers';
  end if;
  select count(*) into v_missing
    from public.notification_dispatches d
   where d.source_kind in ('watchdog', 'collection_monitor')
     -- An alert the deployed producers wrote after the backfill's commit is the re-run's, not a failure.
     and d.dispatched_at < now() - interval '1 minute'
     and not exists (select 1 from public.notification_dispatch_triggers t
                      where t.dispatch_id = coalesce(d.duplicate_of, d.id)
                        and t.subscription_id is not distinct from d.subscription_id
                        and t.collection_id is not distinct from
                            case when d.source_kind = 'collection_monitor' then d.collection_id end);
  if v_missing > 0 then
    raise exception '785: % alerts have no trigger row', v_missing;
  end if;
end $post$;

reset lock_timeout;
