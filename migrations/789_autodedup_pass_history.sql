-- 789: one row per pass of the real-time lane (PROGRAM.md E1006).
--
-- WHY. The worker's heartbeat (`worker_heartbeats.details.lanes.autodedup.last`) is latest-wins:
-- each pass overwrites the one before it. On the night of 2026-12-21 the lane ran past its
-- deadline seven times and the only record of which pass owed how many decisions was a sample
-- of that row taken by hand every half hour. What bounds a pass (E1005: about 36,000 pairs to
-- decide inside the deadline) could be read only from that sample.
--
-- WHAT. The heartbeat's `last` of every pass that RAN, appended as it ends: committed, refused
-- by the pair budget, cut by its deadline, stopped by a shutdown or ended by a lost lease (the
-- last three carry no counts: `claimed` and `pairs_to_decide` are NULL). Four values are lifted out of the JSON because they
-- are what a reader filters and sorts on. An idle tick (nothing claimed, nothing merged), a
-- skipped tick (leased, unseeded, a re-cut) and any pass that raised write none.
--
-- EPHEMERAL, as `listing_freshness_checks` is (CLAUDE.md rule 9): observability, not history.
-- No auto-prune; a row older than 30 days is safe to delete. Size: ~4 KB a row, 60 to 300
-- passes a day, so 0.3 to 1.2 MB a day.
--
-- Additive and idempotent; schema `autodedup` only (ruling D8).

set lock_timeout = '5s';

create table if not exists autodedup.rt_pass_history (
  id              bigint generated always as identity primary key,
  ended_at        timestamptz not null default now(),
  seconds         real        not null,
  aborted         text,
  claimed         integer,
  pairs_to_decide integer,
  details         jsonb       not null
);

create index if not exists autodedup_rt_pass_history_ended_idx
  on autodedup.rt_pass_history (ended_at);

comment on table autodedup.rt_pass_history is
  'E1006: one row per pass of the real-time lane that ran, the heartbeat''s `last` as the pass '
  'ended (the heartbeat itself is latest-wins). Ephemeral observability: rows older than 30 '
  'days are safe to delete.';

-- RLS posture: service-role only, zero policies, as migration 539 left every table of the lane.
comment on column autodedup.rt_pass_history.claimed is
  'The adverts the pass claimed. NULL (as pairs_to_decide) when the pass carried no counts: '
  'one its deadline cut, a shutdown stopped or a lost lease ended. 0 is never such a pass.';

alter table autodedup.rt_pass_history enable row level security;

revoke all on autodedup.rt_pass_history from anon, authenticated;
revoke all on sequence autodedup.rt_pass_history_id_seq from anon, authenticated;

reset lock_timeout;
