-- 784: the calibration each advert's candidate list was last retrieved under, on the real-time
-- lane's fingerprint row.
--
-- WHY. A pass no longer recomputes a neighbour that every arriving advert under its keys is
-- vetoed against (E1002: 73 % fewer neighbours a pass than before, measured in the live shape).
-- That is exact only inside one calibration: a re-cut moves exploded keys and price deciles
-- under every advert without touching one, and three paths re-cut with no sweep over the store
-- (the worker's own recut, `rt_seed recut=true` without `rescore`, a widening seed). Until now
-- a neighbour of an arrival was recomputed under the new cut by chance; the rule would end
-- that. So the rule holds only for a row whose retrieval was computed under the pass's cut.
--
-- WHAT. `cut`: the calibration digest, written by the pass that retrieved the advert's
-- candidates (`RT_FP_CUT_SQL`), for the adverts it claimed and the neighbours it recomputed,
-- and only where the row does not carry it already. NULL on every row at apply time and on a
-- row of an older cut the value is the older digest: such a neighbour is recomputed the first
-- time an arrival reaches it, as before this change, and stamped. No backfill.
--
-- Additive and idempotent; schema `autodedup` only (ruling D8). A nullable column with no
-- default rewrites nothing.
--
-- APPLY BEFORE THE CODE MERGES, between two passes: the ALTER needs ACCESS EXCLUSIVE on `rt_fp`
-- for a catalogue change only, and a running pass holds row locks on it, so the 5 s
-- lock_timeout below fails the statement whole when a pass is in flight; run it again (every
-- statement here is safe to repeat). The brake only if the lock is never free. The code on
-- main names its columns in every read and write of `rt_fp`, so it does not see the column.
-- Until it is applied the code that reads the column skips every pass (`store_absent`).
--
-- ROLLBACK: alter table autodedup.rt_fp drop column cut; (only with the code reverted first).

set lock_timeout = '5s';

alter table autodedup.rt_fp
  add column if not exists cut text;

comment on column autodedup.rt_fp.cut is
  'E1002: the calibration digest the advert''s candidate list was last retrieved under, stamped '
  'by the pass that retrieved it. NULL or another digest: an arrival''s pass recomputes it.';

reset lock_timeout;

do $post$
begin
  if not exists (select 1 from pg_attribute
                  where attrelid = to_regclass('autodedup.rt_fp')
                    and attname = 'cut' and not attisdropped) then
    raise exception '784: autodedup.rt_fp.cut was not created';
  end if;
end
$post$;
