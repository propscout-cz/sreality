-- 787: an event row no longer names a source (one notification per market event, wave 2 of 3).
--
-- WHY. Since 785/786 who caught an event is its notification_dispatch_triggers rows and the identity is the event's
--   own five columns. Wave 2's producers write the account themselves and stop writing subscription_id /
--   collection_id / source_kind, which this file must allow BEFORE that code deploys; the code deployed until then
--   keeps writing all three and is served unchanged.
--
-- WHAT CHANGES. Nothing is dropped from a row.
--   1. notification_dispatches_source_ck goes (it demanded a source on every row).
--   2. source_kind loses NOT NULL.
--   3. sync_notification_dispatches_account_id() derives the account only when the writer gave none (the code
--      deployed until wave 2), and raises when it can derive none: no row is ever filed under the system account.
--
-- NOT HERE. The three columns, their foreign keys and indexes, 653's notification_dispatches_identity_uq, the
--   trigger and its function: 788 (destructive, the operator's OK and a backup), once nothing writes them.
--
-- APPLY after 786, before wave 2 merges. LOCKS: ACCESS EXCLUSIVE on notification_dispatches for two catalog-only
--   ALTERs (~1,100 rows, no scan, no rewrite), under lock_timeout 5 s.
-- ROLLBACK: forward only (rule 1). Every statement is idempotent.

set lock_timeout = '5s';
set statement_timeout = '120s';

begin;

alter table public.notification_dispatches drop constraint if exists notification_dispatches_source_ck;
alter table public.notification_dispatches alter column source_kind drop not null;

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

commit;

do $post$
begin
  if exists (select 1 from pg_constraint where conrelid = 'public.notification_dispatches'::regclass
                and conname = 'notification_dispatches_source_ck') then
    raise exception '787: notification_dispatches_source_ck is still there';
  end if;
  if (select attnotnull from pg_attribute where attrelid = 'public.notification_dispatches'::regclass
         and attname = 'source_kind') then
    raise exception '787: source_kind is still NOT NULL';
  end if;
  if to_regclass('public.notification_dispatches_event_uq') is null then
    raise exception '787: apply 786 first (notification_dispatches_event_uq is missing)';
  end if;
end $post$;

reset statement_timeout;
reset lock_timeout;
