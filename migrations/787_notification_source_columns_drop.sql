-- 787: an event row no longer names a source (one notification per market event, wave 2 of 2). DESTRUCTIVE.
--
-- WHAT GOES. notification_dispatches.subscription_id, collection_id and source_kind, with the three indexes built
--   on them (653's eight-column notification_dispatches_identity_uq, notification_dispatches_unread_idx,
--   notification_dispatches_collection_idx), and the trigger notification_dispatches_account_id_biu with its function
--   sync_notification_dispatches_account_id(), which derived an event's account from its source.
--
-- WHY NOTHING NEEDS THEM. Since wave 1 (#2760, live 2026-12-22; migrations 785, 786) who caught an event is a row
--   of notification_dispatch_triggers, backfilled from these columns for every source that still exists, and the
--   event's identity is 786's five-column notification_dispatches_event_uq. No producer writes the three columns and
--   no reader reads them (tests/api/test_notifications.py's census of api/, toolkit/ and scripts/; no SQL function,
--   view or cron command names the table: live catalog, 2026-12-22). Every writer gives account_id, which is NOT
--   NULL (364), so the deriving trigger has nothing left to do.
--
-- WHAT IS LOST. For an alert whose watchdog or collection was DELETED before wave 1, these columns held the id of
--   that deleted source: a dead reference that no surface showed. Back them up first:
--     gh workflow run backup_before_drop.yml -f label=notification-source-columns \
--       -f targets="notification_dispatches:id,subscription_id,collection_id,source_kind"
--
-- APPLY after this file's PR is deployed (its producers name 786's index in ON CONFLICT; the code deployed before it
--   conflicts on no named index, so either order is safe) and after the operator's explicit OK.
-- LOCKS, one transaction under lock_timeout 5 s: ACCESS EXCLUSIVE on notification_dispatches, taken first, for
--   catalog-only changes (no table rewrite). Every ALTER stands before any write (785's lesson: a write queues the
--   deferred clock trigger and Postgres then refuses to alter the table). On a timeout the file fails whole.
-- ROLLBACK: forward only (rule 1). The columns come back, empty, by a new migration; their values from the backup.

set lock_timeout = '5s';

do $pre$
begin
  if not exists (select 1 from pg_index i
                  where i.indexrelid = to_regclass('public.notification_dispatches_event_uq')
                    and i.indisvalid and i.indisunique and i.indnkeyatts = 5) then
    raise exception '787: 786''s notification_dispatches_event_uq must be valid first (the identity moves to it)';
  end if;
  if to_regclass('public.notification_dispatch_triggers') is null then
    raise exception '787: notification_dispatch_triggers is missing (785)';
  end if;
end
$pre$;

begin;

lock table public.notification_dispatches in access exclusive mode;

drop trigger if exists notification_dispatches_account_id_biu on public.notification_dispatches;
drop function if exists public.sync_notification_dispatches_account_id();

drop index if exists public.notification_dispatches_identity_uq;
drop index if exists public.notification_dispatches_unread_idx;
drop index if exists public.notification_dispatches_collection_idx;

alter table public.notification_dispatches
  drop column if exists subscription_id,
  drop column if exists collection_id,
  drop column if exists source_kind;

commit;

do $post$
begin
  if exists (select 1 from pg_attribute
              where attrelid = 'public.notification_dispatches'::regclass and not attisdropped
                and attname in ('subscription_id', 'collection_id', 'source_kind')) then
    raise exception '787: a source column is still on notification_dispatches';
  end if;
  if to_regclass('public.notification_dispatches_identity_uq') is not null
     or to_regprocedure('public.sync_notification_dispatches_account_id()') is not null
     or exists (select 1 from pg_trigger where tgrelid = 'public.notification_dispatches'::regclass
                   and tgname = 'notification_dispatches_account_id_biu') then
    raise exception '787: the old identity index or the account trigger is still there';
  end if;
  if not (select attnotnull from pg_attribute
           where attrelid = 'public.notification_dispatches'::regclass and attname = 'account_id') then
    raise exception '787: an event must carry its account';
  end if;
  if not exists (select 1 from pg_index i
                  where i.indexrelid = 'public.notification_dispatches_event_uq'::regclass
                    and i.indisvalid and i.indisunique and i.indnkeyatts = 5) then
    raise exception '787: the event identity index did not survive';
  end if;
end
$post$;
