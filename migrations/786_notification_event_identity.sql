-- 786: the event's identity is the event (one notification per market event, wave 1 of 2; 785 is its table).
--
-- WHY. 653's identity index keys a notification on the event AND the watchdog or collection that caught it, so two
--   sources catching one market event are two rows. From this file one tuple decides "same event?":
--   api.notifications.EVENT_IDENTITY = (account_id, change_kind, property_id, event_ref, actor_account_id), the five
--   columns of notification_dispatches_event_uq below, NULLS NOT DISTINCT over the rows not marked a repeat. Who
--   caught it is a row of notification_dispatch_triggers (785).
--
-- WHAT CHANGES. Marks and fills, then the index; nothing is deleted from notification_dispatches.
--   0. 785's backfill again, verbatim: the alerts the pre-wave producers wrote after 785 get their trigger rows.
--   1. A collection share's event_ref is its collection id (as a dashboard share's is its dashboard id), so two
--      collections one account shares with another stay two notifications without collection_id in the identity.
--      A share told twice (a re-share between wave 1's deploy and this file) is marked first, so the fill never
--      makes two unmarked rows equal under 653's index.
--   2. The past doubles are marked (operator ruling 2026-12-21, "fold them"): a row sharing the identity with an
--      earlier unmarked row gets duplicate_of = the earliest. A New match's event_ref was each watchdog's own clock
--      second until this wave, so its doubles are found by time: New matches about one property told to one
--      account within 10 minutes of the one before (one matcher pass) repeat the first of that run. A repeat that
--      was seen marks the row it repeats seen (the earliest sighting): the user did see that event.
--   3. A marked repeat's trigger rows join the row it repeats (each source once), so triggers sit on the row a tap
--      opens (copied, then removed from the repeat; the merge carrier moves them instead, to take no source lock).
--   4. duplicate_of turns from ON DELETE SET NULL to CASCADE: un-marking the repeats of a deleted row put two of them into the unique index at once. Only an
--      account's deletion deletes an event from here on (properties are never deleted), and it takes every row of
--      that account, so a repeat dies only with its whole account.
--   5. LAST, outside any transaction: notification_dispatches_event_uq, CREATE UNIQUE INDEX CONCURRENTLY, then $post$.
--
-- NOT HERE. 653's notification_dispatches_identity_uq, the columns subscription_id / collection_id / source_kind,
--   their indexes and the account trigger stay until 787 (destructive, the operator's OK).
--
-- APPLY through apply_migration.yml AFTER wave 1's code is deployed and never before: the producers deployed before
--   it name 653's index in ON CONFLICT, so a second source's row would fail this index instead of being absorbed.
--   Wave 1's producers end in a target-less ON CONFLICT DO NOTHING, which either index absorbs. Never through the
--   MCP: CREATE INDEX CONCURRENTLY cannot run in a transaction block.
--   No pre-wave MERGE runner may be in flight either (an old worker replica, an autodedup.yml apply run started
--   before the deploy): its REPOINT matches the old seven-column identity and would raise on this index. The merge
--   coordinator confirms that before the apply.
-- LOCKS: the notification-events advisory lock, EXCLUSIVE, for the marking transaction (the producers take it
--   SHARED per statement and wait; a merge takes it EXCLUSIVE and waits), ~1,100 rows, well under a second. The
--   duplicate_of swap takes ACCESS EXCLUSIVE on notification_dispatches once, catalog-only, under lock_timeout 5 s
--   (a merge or a producer writing the table waits that long at most; the file fails and is re-run if it cannot
--   get the lock); the new key is added NOT VALID and validated in a statement of its own (SHARE UPDATE EXCLUSIVE,
--   ~1,100 rows). The index build takes no write lock but waits for every older transaction (an engine pass: up
--   to ~18 minutes).
-- RECOVERY. Wave 1's producers write no event that an unmarked row already tells, so only two workers telling one
--   new event in the same instant (a deploy overlap) can put a double between the marking and the build. That
--   fails the build and leaves an INVALID index, which constrains nothing and which no statement names. Re-run the
--   file: it renames the INVALID leftover aside, marks again (the double included), drops it and builds again.
--   Every step before the build is safe to repeat after any later step failed.
-- ROLLBACK: forward only (rule 1). Every statement is idempotent.

set lock_timeout = '5s';
set statement_timeout = '120s';

do $pre$
begin
  -- Positive evidence that wave 1 is live: only its producers write a property's alert that names no source.
  -- An empty table (a fresh schema) has nothing to protect. The real gate is scripts/rollout_wait.sh, green on
  -- the merge commit, and the merge coordinator's word that no pre-wave merge runner is in flight.
  if exists (select 1 from public.notification_dispatches)
     and not exists (select 1 from public.notification_dispatches d
                      where d.source_kind is null and d.property_id is not null) then
    raise exception '786 refused: no alert written by wave 1''s producers yet (source_kind NULL on a property''s '
      'alert). Confirm the rollout (scripts/rollout_wait.sh <merge-sha>), then re-run after the first such alert';
  end if;
  if exists (select 1 from public.notification_dispatches o
              where o.source_kind is not null
                and o.dispatched_at > (select max(n.dispatched_at) from public.notification_dispatches n
                                        where n.source_kind is null and n.property_id is not null)) then
    raise exception '786 refused: an alert that names its source is newer than wave 1''s newest: an old '
      'producer or API replica is still writing. Wait for the rollout to finish, then re-run';
  end if;
  if to_regclass('public.notification_dispatch_triggers') is null then
    raise exception '786 refused: migration 785 is not applied';
  end if;
  if exists (select 1 from pg_index i where i.indexrelid = to_regclass('public.notification_dispatches_event_uq')
                and not i.indisvalid) then
    alter index public.notification_dispatches_event_uq rename to notification_dispatches_event_uq_invalid;
  end if;
end $pre$;

begin;

select pg_advisory_xact_lock(hashtext('notification_events'));

-- 0. 785's backfill, verbatim: a source that no longer exists has no trigger to write.
insert into public.notification_dispatch_triggers (dispatch_id, account_id, subscription_id, collection_id, created_at)
select coalesce(d.duplicate_of, d.id), d.account_id, d.subscription_id,
       case when d.source_kind = 'collection_monitor' then d.collection_id end, d.dispatched_at
  from public.notification_dispatches d
 where (d.source_kind = 'watchdog'
        and exists (select 1 from public.notification_subscriptions s where s.id = d.subscription_id))
    or (d.source_kind = 'collection_monitor'
        and exists (select 1 from public.collections c where c.id = d.collection_id))
on conflict (dispatch_id, subscription_id, collection_id) do nothing;

-- 1. A collection share names its collection in event_ref; one told twice is marked before the fill.
update public.notification_dispatches d
   set duplicate_of = x.lead
  from (select s.id,
               first_value(s.id) over (partition by s.account_id, s.actor_account_id,
                                                    coalesce(s.event_ref, s.collection_id::text)
                                       order by s.dispatched_at, s.id) as lead
          from public.notification_dispatches s
         where s.change_kind = 'shared_collection' and s.duplicate_of is null) x
 where d.id = x.id and x.lead <> x.id;

update public.notification_dispatches d
   set event_ref = d.collection_id::text
 where d.change_kind = 'shared_collection' and d.event_ref is null and d.collection_id is not null;

-- 2. The past doubles, in one statement. `lead` is the earliest unmarked row of each identity; a New match's lead
--    that starts no run of its own repeats the first lead of its run, so every repeat points at an unmarked row.
with unmarked as (
  select d.id, d.account_id, d.change_kind, d.property_id, d.dispatched_at, d.seen_at,
         first_value(d.id) over (partition by d.account_id, d.change_kind, d.property_id, d.event_ref,
                                              d.actor_account_id
                                 order by d.dispatched_at, d.id) as lead
    from public.notification_dispatches d
   where d.duplicate_of is null
), new_gaps as (
  select u.id, u.account_id, u.property_id, u.dispatched_at,
         case when u.dispatched_at - lag(u.dispatched_at) over w <= interval '10 minutes' then 0 else 1 end
           as starts
    from unmarked u
   where u.change_kind = 'new' and u.lead = u.id
  window w as (partition by u.account_id, u.property_id order by u.dispatched_at, u.id)
), new_runs as (
  select g.id, g.account_id, g.property_id, g.dispatched_at,
         sum(g.starts) over (partition by g.account_id, g.property_id order by g.dispatched_at, g.id) as run
    from new_gaps g
), by_run as (
  select n.id,
         first_value(n.id) over (partition by n.account_id, n.property_id, n.run
                                 order by n.dispatched_at, n.id) as lead
    from new_runs n
), repeats as (
  select u.id, coalesce(r.lead, u.lead) as lead, u.seen_at
    from unmarked u
    left join by_run r on r.id = u.lead
   where coalesce(r.lead, u.lead) <> u.id
), seen as (
  update public.notification_dispatches d
     set seen_at = s.seen_at
    from (select r.lead, min(r.seen_at) as seen_at from repeats r where r.seen_at is not null group by r.lead) s
   where d.id = s.lead and d.seen_at is null
  returning 1
)
update public.notification_dispatches d
   set duplicate_of = r.lead
  from repeats r
 where d.id = r.id;

-- A repeat marked earlier (by a merge) that points at a row marked just now points at that row's lead: one hop.
update public.notification_dispatches d
   set duplicate_of = q.duplicate_of
  from public.notification_dispatches q
 where d.duplicate_of = q.id and q.duplicate_of is not null;

-- 3. A repeat's triggers join the row it repeats.
insert into public.notification_dispatch_triggers (dispatch_id, account_id, subscription_id, collection_id, created_at)
select r.duplicate_of, t.account_id, t.subscription_id, t.collection_id, t.created_at
  from public.notification_dispatch_triggers t
  join public.notification_dispatches r on r.id = t.dispatch_id
 where r.duplicate_of is not null
on conflict (dispatch_id, subscription_id, collection_id) do nothing;

delete from public.notification_dispatch_triggers t
 using public.notification_dispatches r
 where r.id = t.dispatch_id and r.duplicate_of is not null;

commit;

-- 4. duplicate_of cascades.
begin;
alter table public.notification_dispatches drop constraint if exists notification_dispatches_duplicate_of_fkey;
alter table public.notification_dispatches add constraint notification_dispatches_duplicate_of_fkey
  foreign key (duplicate_of) references public.notification_dispatches(id) on delete cascade not valid;
commit;
alter table public.notification_dispatches validate constraint notification_dispatches_duplicate_of_fkey;

-- 5. The identity. A concurrent build waits for every older transaction in the database (an engine pass, a list
--    rebuild), so no lock limit and a 1900 s budget (605, 635, 653); it scans ~1,100 rows.
set lock_timeout = 0;
set statement_timeout = '1900s';

drop index concurrently if exists public.notification_dispatches_event_uq_invalid;

create unique index concurrently if not exists notification_dispatches_event_uq
  on public.notification_dispatches (account_id, change_kind, property_id, event_ref, actor_account_id)
  nulls not distinct
  where duplicate_of is null;

set lock_timeout = '5s';
set statement_timeout = '120s';

do $post$
declare
  v_cols text[];
begin
  select array_agg(a.attname::text order by k.ord) into v_cols
    from pg_index i
    cross join lateral unnest(i.indkey) with ordinality as k(attnum, ord)
    join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
   where i.indexrelid = to_regclass('public.notification_dispatches_event_uq')
     and i.indisvalid and i.indisunique and i.indnullsnotdistinct
     and pg_get_expr(i.indpred, i.indrelid) = '(duplicate_of IS NULL)';
  if v_cols is distinct from array['account_id', 'change_kind', 'property_id', 'event_ref', 'actor_account_id'] then
    raise exception '786: notification_dispatches_event_uq is missing, invalid or not the five-column identity: %', v_cols;
  end if;
  if exists (select 1 from public.notification_dispatch_triggers t
              join public.notification_dispatches d on d.id = t.dispatch_id
             where d.duplicate_of is not null) then
    raise exception '786: a trigger row sits on a marked repeat';
  end if;
  if exists (select 1 from public.notification_dispatches d
              join public.notification_dispatches q on q.id = d.duplicate_of
             where q.duplicate_of is not null) then
    raise exception '786: a repeat points at a repeat';
  end if;
  if not exists (select 1 from pg_constraint k
                  where k.conrelid = 'public.notification_dispatches'::regclass
                    and k.conname = 'notification_dispatches_duplicate_of_fkey'
                    and k.confdeltype = 'c' and k.convalidated) then
    raise exception '786: duplicate_of does not cascade';
  end if;
  if exists (select 1 from public.notification_dispatches d
              where d.change_kind = 'shared_collection' and d.event_ref is null and d.collection_id is not null) then
    raise exception '786: a collection share has no event_ref';
  end if;
end $post$;

reset statement_timeout;
reset lock_timeout;
