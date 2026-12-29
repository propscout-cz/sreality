-- 785: who caught an event is a row of its own (one notification per market event, wave 1 of 2).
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
--   And an event row may stand without a source: wave 1's producers write the account themselves and no longer
--   write subscription_id / collection_id / source_kind (a shared event must not die with the first collection
--   that caught it, whose foreign key cascades). So notification_dispatches_source_ck goes, source_kind loses NOT
--   NULL and its default ('watchdog', 206), and sync_notification_dispatches_account_id() derives the account only when the writer gave none (the
--   code deployed until wave 1, which is served unchanged) and raises when there is none. The two source foreign
--   keys go too (the old code loses only their cascade, for the minutes until the deploy: an alert of a collection
--   deleted in between stays, nameless, and leaves the feed with the deploy), and a collection share gets its
--   collection id as event_ref.
--
-- NOT HERE. The event's own identity (786: the fold of the past doubles, then the five-column unique index) and the
--   drop of notification_dispatches.subscription_id / collection_id / source_kind (787, destructive, operator's OK).
--
-- APPLY ONCE, immediately before wave 1 merges (Health's curation-clock count reads 16 against the deployed 15
--   until the deploy). Never after the deploy: an alert the old producers wrote in between gets its trigger row from
--   786's step 0, inside the marking transaction, so a double is never shown with a trigger of its own. A retry
--   after a lock timeout, before the deploy, is safe (every statement is idempotent).
-- LOCKS, one transaction under lock_timeout 5 s: ACCESS EXCLUSIVE on notification_subscriptions, collections and
--   notification_dispatches, taken together as its first statement (the catalog-only ALTERs and the two
--   foreign-key drops need it), and SHARE ROW EXCLUSIVE on accounts (the new table's foreign key). Every reader
--   and writer of those three tables waits until the commit (under 2 s; the backfill reads ~1,100 rows); the file
--   fails whole, having changed nothing, and is retried if the locks are not free in 5 s.
-- ROLLBACK: forward only (rule 1): drop the table.

set lock_timeout = '5s';

begin;

-- The three tables whose catalog this file changes, strongest lock first and in one statement, so no later
-- statement upgrades a lock a reader already queued behind.
lock table public.notification_subscriptions, public.collections, public.notification_dispatches
  in access exclusive mode;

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

alter table public.notification_dispatches drop constraint if exists notification_dispatches_source_ck;
alter table public.notification_dispatches alter column source_kind drop not null;
alter table public.notification_dispatches alter column source_kind drop default;

-- The event row's two source foreign keys go: ON DELETE CASCADE, so deleting the first collection that caught an
-- event deleted it for every other source. The trigger rows carry that link, with their own keys.
-- Every ALTER of the event table stands before the first write to it: a write queues its deferred clock trigger,
-- and Postgres refuses to alter a table with trigger events pending.
alter table public.notification_dispatches drop constraint if exists notification_dispatches_subscription_id_fkey;
alter table public.notification_dispatches drop constraint if exists notification_dispatches_collection_id_fkey;

create or replace function public.sync_notification_dispatches_account_id()
returns trigger language plpgsql as $$
begin
  if new.account_id is null then
    if new.source_kind = 'watchdog' then
      select account_id into new.account_id from notification_subscriptions where id = new.subscription_id;
    elsif new.source_kind = 'collection_monitor' then
      select account_id into new.account_id from collections where id = new.collection_id;
    end if;
  end if;
  if new.account_id is null then
    raise exception 'a notification needs its account';
  end if;
  return new;
end;
$$;

insert into public.notification_dispatch_triggers (dispatch_id, account_id, subscription_id, collection_id, created_at)
select coalesce(d.duplicate_of, d.id), d.account_id, d.subscription_id,
       case when d.source_kind = 'collection_monitor' then d.collection_id end, d.dispatched_at
  from public.notification_dispatches d
 where (d.source_kind = 'watchdog'
        and exists (select 1 from public.notification_subscriptions s where s.id = d.subscription_id))
    or (d.source_kind = 'collection_monitor'
        and exists (select 1 from public.collections c where c.id = d.collection_id))
on conflict (dispatch_id, subscription_id, collection_id) do nothing;

-- A collection share names its collection in event_ref (as a dashboard share names its dashboard), so the feed
-- opens it without collection_id from the first minute of wave 1.
update public.notification_dispatches d
   set event_ref = d.collection_id::text
 where d.change_kind = 'shared_collection' and d.event_ref is null and d.collection_id is not null
   and d.duplicate_of is null
   and not exists (select 1 from public.notification_dispatches o
                    where o.id <> d.id and o.duplicate_of is null and o.change_kind = 'shared_collection'
                      and o.account_id = d.account_id and o.collection_id = d.collection_id
                      and o.actor_account_id is not distinct from d.actor_account_id);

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
  if exists (select 1 from pg_constraint where conrelid = 'public.notification_dispatches'::regclass
                and conname = 'notification_dispatches_source_ck')
     or (select attnotnull from pg_attribute where attrelid = 'public.notification_dispatches'::regclass
            and attname = 'source_kind')
     or exists (select 1 from pg_attrdef x join pg_attribute a on a.attrelid = x.adrelid and a.attnum = x.adnum
                 where x.adrelid = 'public.notification_dispatches'::regclass and a.attname = 'source_kind') then
    raise exception '785: an event row must be allowed to stand without a source';
  end if;
  if exists (select 1 from pg_constraint where conrelid = 'public.notification_dispatches'::regclass
                and conname in ('notification_dispatches_subscription_id_fkey',
                                'notification_dispatches_collection_id_fkey')) then
    raise exception '785: a source foreign key still cascades into the event row';
  end if;
  select count(*) into v_missing
    from public.notification_dispatches d
   where ((d.source_kind = 'watchdog'
           and exists (select 1 from public.notification_subscriptions s where s.id = d.subscription_id))
       or (d.source_kind = 'collection_monitor'
           and exists (select 1 from public.collections c where c.id = d.collection_id)))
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
