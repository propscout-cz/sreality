/* Registered sales near this listing — the only realized prices in the app.
 *
 * Every other number on this page is an ASKING price. These are what the
 * cadastre recorded a transfer at, read through migration 545's
 * `sold_comparables` (the ONE SQL definition; the filters below are PostgREST
 * predicates on its returned columns, never a TS re-implementation of
 * "similar"). Nothing here is adjusted, indexed or averaged into the subject:
 * a sale is an external fact and stays one.
 *
 * WHAT THE BLOCK MUST SAY OUT LOUD, because an empty table is otherwise a lie:
 *   - we have never looked in this municipality — fetching is gated on the deal
 *     pipeline, so "empty" usually means "not asked for";
 *   - we tried and the fetch FAILED, which is our outage and not an empty
 *     market;
 *   - we looked on <date> and this municipality held nothing;
 *   - we looked and hold N sales from the source's 24-month window, against the
 *     M it says have ever been registered there — two populations, never
 *     rendered as a shortfall.
 * Plus the two limits of the source itself: a ~30-day publication lag, which
 * caps how fresh the freshest possible row is, and the fact that reas.cz
 * matches only a minority of registered transfers, which makes every cohort
 * here a sample rather than the register.
 *
 * Photos are HOT-LINKED from reas.cz (no R2 copy, no `images` rows), so they
 * are plain URLs through ImageCarousel's `TaggedImageUrl[]` path and carry
 * `referrerPolicy="no-referrer"`.
 */

import { useRef, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';

import {
  FilterForm,
  type CustomFilterWidget,
  type FilterState,
} from '@/components/FilterForm';
import { MultiselectChips } from '@/components/filter-controls';
import { Field, Segmented } from '@/components/controls';
import Dialog, { DialogClose } from '@/components/Dialog';
import ImageCarousel from '@/components/ImageCarousel';
import Panel, { PanelEmpty } from '@/components/Panel';
import {
  ROW_PHOTO_WIDTH,
  RowPhotoSizeToggle,
  useRowPhotoSize,
  type RowPhotoSize,
} from '@/components/RowPhoto';
import RowPhotoButton from '@/components/RowPhotoButton';
import { Hairline } from '@/components/section';
import { Th } from '@/components/table';
import { categoryMainLabel, listingKindLabel } from '@/lib/enums';
import type { TaggedImageUrl } from '@/lib/imageTags';
import { FILTER_REGISTRY } from '@/lib/filterRegistry.generated';
import {
  fmtArea,
  fmtCzk,
  fmtDateSlash,
  fmtDistanceM,
  fmtMeasuredPricePerM2,
  fmtPct,
  fmtShortDate,
} from '@/lib/format';
import { areaBasisLabel, ppm2BasisFromToken } from '@/lib/measure';
import { usePipelineMembers } from '@/lib/pipelineReads';
import { advertLink } from '@/lib/portals';
import {
  fetchSoldComparables,
  fetchSoldCoverage,
  SOLD_COMPS_LIMIT,
  type PipelineMembers,
} from '@/lib/queries';
import type { SoldComparable, SoldCoverage } from '@/lib/types';
import {
  COVERED_CATEGORIES,
  RADII_M,
  SMALL_UNIT_M2,
  summarizeSold,
  type RadiusM,
  type SoldSummary,
} from '@/lib/soldComps';

/* The registry's ids prettify to "Category main in" / "Min area m2". */
const FILTER_LABELS: Record<string, string> = {
  category_main_in: 'Type',
  dispositions: 'Disposition',
  min_area_m2: 'Area',
  min_usable_area: 'Usable area',
  max_sold_age_days: 'Sold within',
};

/* Type, narrowed to the two categories that can answer. The registry's
 * five-member option list is shared with Browse and Watchdog, which read
 * `listings` and really do hold land and commercial rows; here the other three
 * are filters that can only ever return nothing. The options are still the
 * REGISTRY's — filtered to the set this block already owns — handed to
 * FilterForm through its existing per-filter widget override, so there is no
 * second spelling of the labels and no per-agenda option machinery to build.
 * `subtype` needed no mechanism at all: it is simply not an Agenda.SOLD filter
 * any more — a flat has no subtype and reas publishes no commercial building. */
const COVERED_TYPE_OPTIONS = (
  FILTER_REGISTRY.filters.find((f) => f.id === 'category_main_in')?.enum_values ?? []
)
  .filter((o) => COVERED_CATEGORIES.has(String(o.value)))
  .map((o) => ({ value: String(o.value), label: o.label_cs }));

/* What the never-checked sentence has to know before it advises anything: not
 * "is there a card" but "is there a card the FETCHER counts". Its work-list
 * joins `pipeline_stages` with `AND NOT ps.is_terminal` (scraper/sold_db.py),
 * and rule #22 closes a deal INTO a terminal stage — so a closed card is a
 * routine state that earns this town no fetch at all, and telling its operator
 * the town is on the list would be the same wrong advice, inverted.
 * null = not answerable yet: the members read is in flight, or this listing
 * carries no property row and so can hold no card. The clause is then left
 * unwritten rather than guessed. */
type CardState = 'none' | 'live' | 'closed';

function cardState(
  members: PipelineMembers | undefined,
  propertyId: number | null,
): CardState | null {
  if (propertyId == null || !members) return null;
  const card = members.get(propertyId);
  if (!card) return 'none';
  return card.is_terminal ? 'closed' : 'live';
}

const FILTER_WIDGETS: Record<string, CustomFilterWidget> = {
  category_main_in: ({ value, onChange }) => (
    <MultiselectChips
      value={(value as string[] | null) ?? []}
      options={COVERED_TYPE_OPTIONS}
      onChange={(next) => onChange(next.length === 0 ? null : next)}
    />
  ),
};

export default function SoldCompsBlock({
  categoryMain,
  lat,
  lng,
  propertyId,
}: {
  categoryMain: string | null;
  /* The listing's resolved point; without one the card stays and says so (C10). */
  lat: number | null;
  lng: number | null;
  /* Only to answer "does this property already hold a pipeline card", which is
   * what the never-checked sentence must know before it tells the operator to
   * add one. Read from the members map this page already has in cache. */
  propertyId: number | null;
}) {
  if (lat == null || lng == null) {
    return (
      <SoldPanel>
        <PanelEmpty>Bez souřadnic nelze hledat prodeje v okolí.</PanelEmpty>
      </SoldPanel>
    );
  }
  if (!COVERED_CATEGORIES.has(categoryMain ?? '')) {
    return (
      <SoldPanel>
        <PanelEmpty>
          reas.cz publishes registered sales of flats and houses only — there is
          nothing to show for a {categoryMainLabel(categoryMain).toLowerCase()}.
        </PanelEmpty>
      </SoldPanel>
    );
  }
  return (
    <SoldComps
      categoryMain={categoryMain as string}
      lat={lat}
      lng={lng}
      propertyId={propertyId}
    />
  );
}

/* The section card (C1–C10): its title, the count once the read answered, and
 * the one caveat that matters most as the title bar's note (C6). */
function SoldPanel({ count, children }: { count?: string | null; children: ReactNode }) {
  return (
    <Panel title="Registered sales" count={count} note="realized prices, not asking prices">
      {children}
    </Panel>
  );
}

function SoldComps({
  categoryMain,
  lat,
  lng,
  propertyId,
}: {
  categoryMain: string;
  lat: number;
  lng: number;
  propertyId: number | null;
}) {
  const [radiusM, setRadiusM] = useState<RadiusM>(RADII_M[0]);
  /* Seeded with the subject's own kind — a flat's comparables are flats — and
   * with nothing else: a default area band would be a number this app invented,
   * and the operator can see and clear the one chip that IS set. */
  const [filters, setFilters] = useState<FilterState>({
    category_main_in: [categoryMain],
  });
  const [active, setActive] = useState<SoldComparable | null>(null);

  const coverageQ = useQuery<SoldCoverage | null, Error>({
    queryKey: ['sold-coverage', lat, lng],
    queryFn: ({ signal }) => fetchSoldCoverage(lat, lng, { signal }),
    staleTime: 5 * 60_000,
  });

  /* The SAME members read every funnel on this page makes (lib/pipelineReads),
   * so this is a cache hit, not a second read. Sold comps never act: mine. */
  const membersQ = usePipelineMembers({ enabled: propertyId != null });
  const card = cardState(membersQ.data, propertyId);

  /* Whether anyone has LOOKED in this municipality — which is what a filter
   * panel and a "no match" line silently assert. A coverage read that hasn't
   * answered, or that failed, claims neither way. */
  const looked = coverageQ.data?.fetched_at != null;

  /* The cohort read is NOT gated on that, and must not be. `sold_coverage`
   * answers about the ONE obec containing the point, while `sold_comparables`
   * is a radius query over every sale we hold — and a fetched cell is that
   * obec's envelope expanded by 5 km (`MAX_READ_RADIUS_M`, migration 545's own
   * header). So the store routinely holds sales around a neighbouring town
   * whose coverage row is still NULL. Gating this read on coverage would hide
   * rows we have, on the one surface that shows realized prices — and would
   * make two independent reads serial for nothing. */
  const rowsQ = useQuery<SoldComparable[], Error>({
    queryKey: ['sold-comps', lat, lng, radiusM, filters],
    queryFn: ({ signal }) => fetchSoldComparables(lat, lng, radiusM, filters, { signal }),
    staleTime: 5 * 60_000,
  });

  /* The fetcher asks for one row past the cap, so a full page PROVES there is
   * more rather than merely suggesting it — and that extra row is not part of
   * the cohort, so it is dropped before anything counts or renders. */
  const page = rowsQ.data ?? [];
  const truncated = page.length > SOLD_COMPS_LIMIT;
  const rows = truncated ? page.slice(0, SOLD_COMPS_LIMIT) : page;
  const summary = rowsQ.isSuccess ? summarizeSold(rows) : null;

  /* The CHROME is what gets gated: a radius control, a filter panel and "no
   * registered sale matches these filters" are three ways of saying we looked.
   * Over a town nobody fetched they contradict the sentence above them —
   * unless the cohort came back holding sales, which is the store answering
   * for itself. LATCHED, because chrome that vanishes is a trap: a filter
   * narrowed to nothing (or the re-read it triggers, which empties `data`
   * while it is in flight) would otherwise pull away the very control that
   * narrowed it. */
  const photoSize = useRowPhotoSize('sreality.soldComps.photoSize');
  const everHeldSales = useRef(false);
  if (rows.length > 0) everHeldSales.current = true;
  const showCohort = looked || everHeldSales.current;

  return (
    <SoldPanel
      /* Only once the read has ANSWERED: a "0" beside the heading while the
         query is in flight — or after it failed — is the loudest number on the
         block asserting the one thing it does not know. */
      count={rowsQ.isSuccess && showCohort ? `${rows.length}${truncated ? '+' : ''}` : null}
    >
      <Coverage
        coverage={coverageQ.data ?? null}
        pending={coverageQ.isLoading}
        error={coverageQ.error}
        card={card}
      />

      {showCohort && (
        <>
          <div className="flex flex-wrap items-start gap-x-6 gap-y-4">
            <Field label="Radius">
              <Segmented
                options={RADII_M.map((m) => ({
                  value: m,
                  label: `${m / 1000} km`,
                }))}
                value={radiusM}
                onChange={setRadiusM}
              />
            </Field>
            <FilterForm
              scope="sold"
              state={filters}
              labels={FILTER_LABELS}
              customWidgets={FILTER_WIDGETS}
              flat
              onChange={(updates) =>
                setFilters((prev) => {
                  const next = { ...prev };
                  for (const u of updates) next[u.id] = u.value;
                  return next;
                })
              }
            />
            <div className="ml-auto">
              <RowPhotoSizeToggle size={photoSize} />
            </div>
          </div>

          {summary && <SummaryLine summary={summary} truncated={truncated} />}

          {rowsQ.isLoading ? (
            <p className="text-sm text-[var(--color-ink-3)]">Loading…</p>
          ) : rowsQ.error ? (
            <p className="text-sm text-[var(--color-brick)]">
              Failed to load: {rowsQ.error.message}
            </p>
          ) : rows.length === 0 ? (
            <p className="text-sm text-[var(--color-ink-3)]">
              No registered sale within {radiusM / 1000} km matches these
              filters.
            </p>
          ) : (
            <>
              {/* A table that scrolls keeps its own box (system.md § Section cards). */}
              <div className="rounded-[var(--radius-md)] border border-[var(--color-rule)] overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-[var(--color-paper-2)] border-b border-[var(--color-rule)]">
                    <tr>
                      <Th size="xs">Photo</Th>
                      <Th size="xs" align="right">Sold for</Th>
                      <Th size="xs" align="right">Area</Th>
                      <Th size="xs">Type</Th>
                      <Th size="xs" align="right">Sold</Th>
                      <Th size="xs" align="right">Distance</Th>
                      <Th size="xs" align="right">Ask → sold</Th>
                      <Th size="xs" align="right">Listed</Th>
                      <Th size="xs">Source</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <SoldRow
                        key={`${row.source}:${row.source_record_id}`}
                        row={row}
                        photoSize={photoSize.value}
                        onOpen={() => setActive(row)}
                      />
                    ))}
                  </tbody>
                </table>
              </div>
              {truncated && (
                <p className="text-[0.7rem] text-[var(--color-ink-4)]">
                  The {SOLD_COMPS_LIMIT} nearest — narrow the radius or the
                  filters to see the rest.
                </p>
              )}
              {/* The distance column is what the operator ranks relevance by,
                  so say what it is measured between. The sale's point is its
                  BUILDING (units in one building share it exactly); this
                  listing's own point can be a street or a town centroid. */}
              <p className="text-[0.7rem] text-[var(--color-ink-4)]">
                Distances run between geocoded points: the sale's is its
                building, this listing's own may be street- or town-grain.
              </p>
            </>
          )}
        </>
      )}

      {active && <SoldDialog row={active} onClose={() => setActive(null)} />}
    </SoldPanel>
  );
}

/* -------------------------------------------------------------------------- */
/* Coverage — the four answers an empty table can have                        */
/* -------------------------------------------------------------------------- */

function Coverage({
  coverage,
  pending,
  error,
  card,
}: {
  coverage: SoldCoverage | null;
  pending: boolean;
  error: Error | null;
  /* null while the pipeline members read is still in flight — the advice half
   * of the never-checked sentence is then not written at all, rather than
   * guessed at. */
  card: CardState | null;
}) {
  /* Never render "not checked yet" from a read that hasn't answered: that is
   * the one sentence here that would be a claim about the world. */
  if (pending) return null;
  if (error) {
    return (
      <p className="text-sm text-[var(--color-brick)]">
        Coverage unavailable: {error.message}
      </p>
    );
  }
  /* A cell that has only ever FAILED is our outage, not operator inaction —
   * telling them to add a card they may already hold would hide a broken lane
   * on the one surface that reads this ledger. */
  if (coverage && coverage.fetched_at == null && coverage.last_attempt_at) {
    return (
      <p className="text-sm text-[var(--color-brick)]">
        {coverage.obec_name} was last tried on{' '}
        {fmtShortDate(coverage.last_attempt_at)} and
        the fetch failed — nothing has been read here yet, and that is our side,
        not an empty market.
      </p>
    );
  }
  if (!coverage || coverage.fetched_at == null) {
    /* What to DO about it depends on something this page already knows.
     * Telling an operator to add a card that is on screen, already added, is
     * the block giving a wrong instruction about its own mechanism.
     *
     * The clause says what is true of the fetch LIST, never what a pass will
     * do: the lane's cadence is one operator setting (migration 544 seeds it
     * at 0, so it ships dark), and a block whose whole point is not claiming
     * work it has not done cannot promise a read on its behalf.
     *
     * With no coverage row at all the point is in no obec we hold a boundary
     * for, so nothing about the work-list — which resolves a cell through that
     * same boundary table — is knowable here, and the clause is dropped. */
    const advice =
      coverage == null || card == null
        ? null
        : card === 'live'
          ? ' This property holds one, so its town is on the fetch list.'
          : card === 'closed'
            ? " This property's card is at a closed stage, which the fetch" +
              ' list skips — move it to a live stage to put this town on the' +
              ' list.'
            : ' Add this property to the pipeline to put its town on that list.';
    return (
      <p className="text-sm text-[var(--color-ink-3)]">
        {coverage ? `${coverage.obec_name} has` : 'This area has'} not been
        checked yet — registered sales are fetched only for towns where the
        deal pipeline has a live card.
        {advice}
      </p>
    );
  }
  return (
    <p className="text-sm text-[var(--color-ink-3)]">
      {coverage.obec_name} · reas.cz · checked{' '}
      {fmtShortDate(coverage.fetched_at)} ·{' '}
      {coverage.truncated
        ? `we hold ${coverage.record_count} of the sales it publishes here from the last 24 months — our page cap cut that walk short, so this town is incomplete`
        : `we hold all ${coverage.record_count} sales it publishes here from the last 24 months`}
      {coverage.source_total != null && (
        <> — it says {coverage.source_total} have ever been registered here</>
      )}
      . A sale reaches the source about 30 days after the transfer, and reas.cz
      matches only a minority of registered transfers: this is a sample, not the
      register.
    </p>
  );
}

/* -------------------------------------------------------------------------- */
/* Rows                                                                        */
/* -------------------------------------------------------------------------- */

function SoldRow({ row, photoSize, onOpen }: { row: SoldComparable; photoSize: RowPhotoSize; onOpen: () => void }) {
  const ppm2 = fmtMeasuredPricePerM2(
    row.price_per_m2,
    ppm2BasisFromToken(row.price_per_m2_basis),
  );
  const gap = askToSoldPct(row);
  return (
    <tr
      onClick={onOpen}
      className="cursor-pointer border-b border-[var(--color-rule-soft)] last:border-b-0 transition-colors hover:bg-[var(--color-copper-soft)]/40"
    >
      <td className="px-3 py-2 align-middle">
        {/* Its button is the row's keyboard affordance — the <tr> click is the mouse's. */}
        <RowPhotoButton
          images={hotlinked(row.photo_urls)}
          className={ROW_PHOTO_WIDTH[photoSize]}
          referrerPolicy="no-referrer"
          label={`Sold ${fmtDateSlash(row.sold_at)} for ${fmtCzk(row.price_czk)}`}
          onOpen={onOpen}
        />
      </td>
      <td className="px-3 py-2 align-middle text-right font-mono tabular-nums text-[var(--color-ink)]">
        {fmtCzk(row.price_czk)}
        {ppm2 !== '—' && (
          <span className="block text-[0.7rem] text-[var(--color-ink-4)] font-normal">
            {ppm2}
          </span>
        )}
      </td>
      <td className="px-3 py-2 align-middle text-right font-mono tabular-nums text-[var(--color-ink-2)]">
        {fmtArea(row.area_m2)}
        {areaBasisLabel(row.area_basis) && (
          <span className="block text-[0.7rem] text-[var(--color-ink-4)] font-normal">
            {areaBasisLabel(row.area_basis)}
          </span>
        )}
      </td>
      <td className="px-3 py-2 align-middle text-[var(--color-ink-2)]">
        {listingKindLabel(row) ?? categoryMainLabel(row.category_main)}
      </td>
      <td className="px-3 py-2 align-middle text-right font-mono tabular-nums text-[var(--color-ink-2)]">
        {fmtDateSlash(row.sold_at)}
      </td>
      <td className="px-3 py-2 align-middle text-right font-mono tabular-nums text-[var(--color-ink-3)]">
        {fmtDistanceM(row.distance_m)}
      </td>
      <td className="px-3 py-2 align-middle text-right font-mono tabular-nums text-[var(--color-ink-3)]">
        {gap == null ? '—' : fmtPct(gap, { signed: true })}
      </td>
      <td className="px-3 py-2 align-middle text-right font-mono tabular-nums text-[var(--color-ink-3)]">
        {daysListed(row) == null ? '—' : `${daysListed(row)} d`}
      </td>
      <td className="px-3 py-2 align-middle">
        <SourceLink row={row} />
      </td>
    </tr>
  );
}

/* A sale's photos as the carousels take them: the source's own URLs, untagged. */
const hotlinked = (urls: readonly string[] | null | undefined): TaggedImageUrl[] =>
  (urls ?? []).map((url) => ({ url, tag: null, confidence: null }));

function SourceLink({ row }: { row: SoldComparable }) {
  const link = advertLink(row);
  if (!link) {
    return <span className="text-[var(--color-ink-4)]">—</span>;
  }
  return (
    <a
      href={link}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(e) => e.stopPropagation()}
      className="text-[0.78rem] text-[var(--color-ink-3)] hover:text-[var(--color-copper)] transition-colors"
    >
      {row.source}
    </a>
  );
}

/* -------------------------------------------------------------------------- */
/* The one sale, opened from a row                                            */
/* -------------------------------------------------------------------------- */

function SoldDialog({ row, onClose }: { row: SoldComparable; onClose: () => void }) {
  const photos = hotlinked(row.photo_urls);
  const gap = askToSoldPct(row);
  const days = daysListed(row);
  const link = advertLink(row);
  return (
    <Dialog
      open
      onClose={onClose}
      label={`Registered sale ${row.source_record_id}`}
      className="relative w-full max-w-2xl"
    >
      <DialogClose onClick={onClose} className="absolute top-3 right-3 z-10" />
      <div className="p-6">
        <p className="font-mono tabular-nums text-lg text-[var(--color-ink)]">
          {fmtCzk(row.price_czk)}
        </p>
        <p className="mt-1 text-sm text-[var(--color-ink-2)]">
          {row.address_text ?? '—'}
        </p>
        <p className="mt-1 text-[0.78rem] text-[var(--color-ink-4)]">
          Sold {fmtDateSlash(row.sold_at)} · {fmtDistanceM(row.distance_m)} from
          this listing
        </p>

        <Hairline tight />
        {photos.length > 0 ? (
          <ImageCarousel
            images={photos}
            aspect="aspect-[3/2]"
            className="rounded-[var(--radius-sm)]"
            referrerPolicy="no-referrer"
          />
        ) : (
          <p className="text-sm text-[var(--color-ink-3)]">
            The source published no photos for this sale.
          </p>
        )}

        <Hairline tight />
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
          <Fact label="Kč/m²">
            {fmtMeasuredPricePerM2(
              row.price_per_m2,
              ppm2BasisFromToken(row.price_per_m2_basis),
            )}
          </Fact>
          <Fact
            label={`Area${areaBasisLabel(row.area_basis) ? ` (${areaBasisLabel(row.area_basis)})` : ''}`}
          >
            {fmtArea(row.area_m2)}
          </Fact>
          <Fact label="Type">
            {listingKindLabel(row) ?? categoryMainLabel(row.category_main)}
          </Fact>
          <Fact label="Last asking price">{fmtCzk(row.asking_last_czk)}</Fact>
          <Fact label="Ask → sold">
            {gap == null ? '—' : fmtPct(gap, { signed: true })}
          </Fact>
          <Fact label="Listed before sale">{days == null ? '—' : `${days} d`}</Fact>
        </dl>

        <Hairline tight />
        <p className="text-[0.78rem] text-[var(--color-ink-4)]">
          {row.source} · record {row.source_record_id} · fetched{' '}
          {fmtShortDate(row.fetched_at)}
          {link && (
            <>
              {' · '}
              <a
                href={link}
                target="_blank"
                rel="noopener noreferrer"
                className="text-[var(--color-ink-3)] hover:text-[var(--color-copper)] transition-colors"
              >
                open the source record
              </a>
            </>
          )}
        </p>
      </div>
    </Dialog>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-[0.62rem] tracking-[0.18em] uppercase text-[var(--color-ink-3)]">
        {label}
      </dt>
      <dd className="mt-0.5 font-mono tabular-nums text-[var(--color-ink-2)]">
        {children}
      </dd>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Derivations — all from the row's own published facts                       */
/* -------------------------------------------------------------------------- */

/* Negative when the sale closed BELOW the last asking price, which is the usual
 * direction. Null when the source never carried an asking price, and when that
 * price is zero — a percentage of nothing is not a discount. */
function askToSoldPct(row: SoldComparable): number | null {
  const ask = row.asking_last_czk;
  if (ask == null || ask <= 0) return null;
  return ((row.price_czk - ask) / ask) * 100;
}

/* Null — not 0 — when the interval runs backwards. A re-listed advertisement or
 * a source backfill can date the sale before the listing, and clamping that to
 * zero would manufacture "sold the day it hit the market", the single most
 * attention-grabbing velocity claim this table can make, out of bad data. */
function daysListed(row: SoldComparable): number | null {
  if (!row.listed_at) return null;
  const ms = new Date(row.sold_at).getTime() - new Date(row.listed_at).getTime();
  if (!Number.isFinite(ms) || ms < 0) return null;
  return Math.round(ms / 86_400_000);
}

function SummaryLine({
  summary,
  truncated,
}: {
  summary: SoldSummary;
  truncated: boolean;
}) {
  if (summary.mixedKinds) {
    return (
      <p className="text-sm text-[var(--color-ink-2)]">
        No median: these sales are flats and houses together, and the two trade
        at different Kč/m². Filter to one kind.
      </p>
    );
  }
  return (
    <p className="text-sm text-[var(--color-ink-2)]">
      median{' '}
      <span className="font-mono tabular-nums text-[var(--color-ink)]">
        {fmtMeasuredPricePerM2(summary.medianPpm2, summary.basis)}
      </span>{' '}
      over {summary.n} sales
      {truncated && ` — the ${SOLD_COMPS_LIMIT} nearest, not the whole cohort`}
      {summary.heldOut > 0 && (
        <span className="text-[var(--color-ink-3)]">
          {' '}
          · {summary.heldOut} under {SMALL_UNIT_M2} m² held out: a small unit's
          stated area is often not the area transferred
        </span>
      )}
    </p>
  );
}
