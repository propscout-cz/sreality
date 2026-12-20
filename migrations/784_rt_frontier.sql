-- 784_rt_frontier.sql -- where each advert's candidate list filled up, so a pass can leave its neighbours alone.
--
-- WHY. A pass recomputes the whole retrieval of every advert that probes a key of an advert it claimed (E71):
-- on 2026-12-20 thirteen claimed adverts cost 2.7M posting rows, 309,389 wanted pairs and 73 s of retrieve.
-- Most of those neighbours cannot move: their fan-out cap is full, and a new advert first met after the
-- place where the cap filled is never retrieved (E1002). That place is this row: the probe, the key and the
-- candidate that took the last base slot (`incremental.Frontier`).
--
-- WHAT. One row for an advert whose cap is full, written by the pass that computed its retrieval, after its
-- budget check; no row for an advert whose cap is not full (it is recomputed, as before). `stamp` is the
-- decision code, the settings and the calibration the row was read under (`incremental.frontier_stamp`):
-- a row under another stamp answers nothing, so a deploy, a settings switch or a re-cut voids every row
-- without a statement. Deleted with its advert; emptied by a fresh reset. Nothing else reads it.
--
-- ADDITIVE and idempotent; schema `autodedup` only (ruling D8). A new empty table: no lock on any table a
-- pass holds. APPLY BEFORE THE CODE MERGES: the code refuses every pass while the table is absent
-- (`RT_STORE_PRESENT_SQL`, `store_absent`).
--
-- ROLLBACK: drop table autodedup.rt_frontier; (only with the code that reads it reverted first).

create table if not exists autodedup.rt_frontier (
  generation text   not null,
  listing_id bigint not null,
  stamp      text   not null,
  probe      text   not null,
  key_token  text   not null,
  other_id   bigint not null,
  primary key (generation, listing_id)
);

alter table autodedup.rt_frontier enable row level security;
revoke all on table autodedup.rt_frontier from public, anon, authenticated;

comment on table autodedup.rt_frontier is
  'E1002: where an advert''s fan-out cap filled (probe, key, the candidate in the last base slot), as '
  'the real-time lane last computed its retrieval. A new advert first met after that place cannot '
  'enter the retrieval, so the pass does not recompute it. Read only under the stamp it was written under.';

do $post$
begin
  if to_regclass('autodedup.rt_frontier') is null then
    raise exception '784: autodedup.rt_frontier was not created';
  end if;
end
$post$;
