/* One draggable card on the deal-pipeline board.
 *
 * Extracted out of Pipeline.tsx when the card grew two data signals (the price
 * delta and the civic index strip): the page was 863 lines with every component
 * private to it, so nothing here could be tested or reused. `CardFace` is
 * deliberately separate from `BoardCard` — the drag overlay renders the face
 * without the drag/remove chrome, and the two must never drift.
 *
 * Reading order on the card:
 *   street (the card's link)  →  town  →  price + how it moved  →
 *   disposition/area + yield (Velké only)  →  tags  →  artifact link  →  broker
 * The street leads and carries the link because it NAMES the property, the way
 * a Browse card's title does; the price describes it. The link is stretched
 * over the whole card, so the card opens (in a new tab) from anywhere but its
 * controls. The town is ALWAYS the
 * second row, on a line of its own: folded into the street's single truncating
 * line it was the first thing clipped, and it is what the operator triages by.
 */

import { useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ROUTES } from '@/lib/routes';
import { CSS } from '@dnd-kit/utilities';
import { useDraggable } from '@dnd-kit/core';
import { fmtArea, fmtCzk, fmtMeasuredPricePerM2 } from '@/lib/format';
import { ppm2BasisFromToken } from '@/lib/measure';
import { MF_YIELD_TITLE, mfYieldLine } from '@/lib/mfReference';
import { listingKindLabel } from '@/lib/enums';
import { propertyPath } from '@/lib/listingUrl';
import { useNewTabProps } from '@/lib/linkGestures';
import { splitCardPlace } from '@/lib/cardPlace';
import { useCardTags } from '@/lib/useCardTags';
import { useActing, useActingReadOnly } from '@/lib/acting';
import { useNewPropertyDialog } from '@/components/NewPropertyProvider';
import { TrashIcon } from '@/components/icons';
import DelegatedStamp from '@/components/DelegatedStamp';
import PriceDelta from '@/components/PriceDelta';
import ReadFailedMark, { readFailed } from '@/components/ReadFailedMark';
import TagChip from '@/components/curation/TagChip';
import ArtifactLinkButton from '@/components/curation/ArtifactLinkButton';
import { TAG_ASSIGN_LABEL, TagAssignMenu } from '@/components/curation/TagAssignList';
import { useCardHydration } from '@/lib/hydration';
import type { ListingBroker } from '@/lib/brokers';
import type { PipelineBoardCard } from '@/lib/types';
import {
  PIPELINE_CARD_GEOMETRY,
  type PipelineCardSize,
} from '@/lib/pipelineCardSize';

export const CARD_PREFIX = 'card:';
export const STAGE_PREFIX = 'stage:';

function CardThumb({
  url,
  inactive,
  size,
}: {
  url: string | null;
  inactive: boolean;
  size: PipelineCardSize;
}) {
  const cls = `${PIPELINE_CARD_GEOMETRY[size].thumb} rounded-[var(--radius-sm)] border border-[var(--color-rule)]`;
  if (!url) return <div className={`${cls} bg-[var(--color-inset)]`} aria-hidden />;
  // Same gentle desaturation Browse's card photo gets when is_active=false —
  // the only signal left in the photo lane once the surface carries status.
  return (
    <img
      src={url}
      alt=""
      loading="lazy"
      className={`${cls} object-cover ${inactive ? 'saturate-[0.4] brightness-[0.97]' : ''}`}
    />
  );
}

/* The card's tags, as chips, and the one way to change them: the row is the
 * trigger of the shared assign list (rule #18 — the same list the property
 * page renders inline and the phone opens in a sheet). The reads are
 * lib/useCardTags, the two keys every tag surface shares; a failed read is a
 * retry, never an untagged card (MS16). */
function CardTags({ property_id }: { property_id: number }) {
  const { membersQ, memberIds, mine } = useCardTags(property_id);
  const [open, setOpen] = useState(false);
  const btnRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();

  if (readFailed(membersQ)) {
    return (
      <div className="card-action mt-1">
        <ReadFailedMark what="Štítky" onRetry={() => void membersQ.refetch()} />
      </div>
    );
  }
  return (
    <>
      <button
        ref={btnRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={mine.length ? `${TAG_ASSIGN_LABEL}: ${mine.map((t) => t.name).join(', ')}` : 'Přidat štítek'}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        className="card-action mt-1 flex w-full flex-wrap items-center gap-1 text-left text-[0.68rem] leading-none"
      >
        {mine.length ? (
          mine.map((t) => <TagChip key={t.id} tag={t} />)
        ) : (
          <span className="rounded-[var(--radius-xs)] border border-dashed border-[var(--color-rule)] px-1.5 leading-[1.5] text-[var(--color-ink-4)] hover:border-[var(--color-rule-strong)] hover:text-[var(--color-ink-2)]">
            + štítek
          </span>
        )}
      </button>
      {open && (
        <TagAssignMenu
          id={panelId}
          property_id={property_id}
          memberIds={memberIds}
          anchorRef={btnRef}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

/* Native-title hover box for a card's broker — name, firm, and contact on one
 * line (the codebase's tooltip convention). The name itself links to the broker
 * page for the full record. Exported for its test. */
export function brokerHoverTitle(b: ListingBroker, fromInactive = false): string {
  const parts = [b.broker_display_name, b.broker_firm_label, b.primary_phone, b.primary_email]
    .filter(Boolean);
  if (fromInactive && parts.length > 0) parts.push('z neaktivních inzerátů');
  return parts.join(' · ') || 'Zobrazit makléře';
}

/* The card's visible content — reused by the in-column card and the drag ghost. */
export function CardFace({
  card,
  size = 'sm',
}: {
  card: PipelineBoardCard;
  size?: PipelineCardSize;
}) {
  /* Decorations come from context, not from `card` — see lib/hydration. The
   * board's structural read no longer carries them, and CardFace renders both
   * in-column and inside the drag overlay, so context is what keeps those two
   * mount points from drifting apart. */
  const { coverFor, brokersFor, brokersPending } = useCardHydration();
  /* A read-only shared board shows no tags and no artifact link: the owner's
   * curation is not readable under a read share (ruling 2), so neither read is
   * made — the card is the board's own fields only. */
  const readOnly = useActingReadOnly();
  const newTab = useNewTabProps();
  const cover = coverFor(card.listing_id);
  /* MS7: the property's list, compact — its first broker, "+N" for the rest. */
  const brokerList = brokersFor(card.property_id);
  const broker = brokerList?.brokers[0] ?? null;
  const others = brokerList?.brokers.slice(1) ?? [];

  /* A tip (migration 783): a property with no ad yet. Its card reads "Tip", not
     inactive, and its place is the operator's own words. */
  const tip = card.tip;
  const newProperty = useNewPropertyDialog();
  const acting = useActing();
  const inactive = !card.is_active && !tip;
  const inkColor = inactive ? 'text-[var(--color-ink-2)]' : 'text-[var(--color-ink)]';
  /* ONE label, composed server-side from the property's display listing
     (migration 503) — the same string Browse, the map and the extension print.
     The board used to hand-roll `[street, district]`, then placePrimary(); both
     could disagree with what every other surface showed for the same card. */
  const place = tip ? tip.place_text : card.display_label;
  /* The label split in two rows so the town can never be the part that truncates.
     `place` (whole) stays the link's hover title. */
  const { head, town } = splitCardPlace(place, tip ? null : card.obec);
  /* The per-m² measure with the basis the server published beside it, so a
     rent card and a sale card in the same column are readable against each
     other. fmtMeasuredPricePerM2 renders an em-dash when either half is
     missing; the dims line drops it rather than showing a bare dash. */
  const ppm2 = fmtMeasuredPricePerM2(
    card.price_per_m2,
    ppm2BasisFromToken(card.price_per_m2_basis),
  );
  const dims = [
    listingKindLabel(card),
    card.area_m2 != null ? fmtArea(card.area_m2) : null,
    ppm2 === '—' ? null : ppm2,
  ]
    .filter(Boolean)
    .join(' · ');

  /* The whole lg card design is this one axis flip: the same tree, laid out as
     a column so the photo sits above the text at full card width instead of
     beside it. Keeping one tree means a field added to the card can never
     appear at one size and not another. */
  const { stacked, showsYield } = PIPELINE_CARD_GEOMETRY[size];
  const mfYield = showsYield ? mfYieldLine(card.mf_gross_yield_pct) : null;

  return (
    <div>
      <div className={stacked ? 'flex flex-col gap-2' : 'flex gap-2.5'}>
        <CardThumb url={cover} inactive={inactive} size={size} />
        <div className="min-w-0 flex-1">
          <p className={`truncate text-sm ${head ? inkColor : 'text-[var(--color-ink-4)]'}`}>
            {/* The card is a property, so it links to the property page, and
                the link is the whole card: `.stretched-link` (globals.css)
                spreads its hit area over the card's box (BoardCard's `relative`
                wrapper), as on Browse and the phone board; every control on the
                card sits above it with `card-action`, every tooltip with
                `card-tip`.

                Opens in a NEW TAB: the board is a triage surface the operator
                works a column at a time, so following a card must not unload it.

                The link is the card's ONLY way to its listing, so a property
                with no street (a label that is just the town) or no place at all
                still gets words to click rather than the bare em-dash other
                surfaces print for a missing label. The title carries the full
                place because the line truncates. */}
            <Link
              to={propertyPath(card.property_id)}
              {...newTab}
              title={[place, inactive ? 'neaktivní inzerát' : null]
                .filter(Boolean)
                .join(' · ') || undefined}
              className="stretched-link hover:text-[var(--color-copper)] hover:underline underline-offset-2"
            >
              {head || (town ? 'Ulice neuvedena' : 'Lokalita neurčena')}
            </Link>
          </p>
          {/* Always rendered, so the town sits at the same place on every card in
              a column; a dash rather than a collapsed row when it is unknown.
              No tooltip of its own: the card link's title is the whole place. */}
          <p
            className={`mt-0.5 truncate text-xs ${town || tip ? 'text-[var(--color-ink-2)]' : 'text-[var(--color-ink-4)]'}`}
          >
            {/* A tip's label is its edit button: the dialog opens on the tip. */}
            {tip ? (
              <button
                type="button"
                disabled={readOnly || !newProperty}
                onClick={() => newProperty?.open({ tip: tip.id, stay: true, acting })}
                title="Upravit tip"
                className="card-action hover:text-[var(--color-copper)] disabled:pointer-events-none"
              >
                Tip
              </button>
            ) : (
              town ?? '—'
            )}
          </p>
          {/* Price and its movement are one typographic unit — the delta sits on
              the price's own baseline rather than reading as a separate badge. */}
          <div className="mt-0.5 flex items-baseline gap-1.5">
            <span className={`font-mono tabular-nums text-sm ${inkColor}`}>
              {fmtCzk(card.price_czk)}
            </span>
            {/* The board is deal-agnostic (rule 22), so a monthly rent and a
                capital sum sit in one column. Same marker the Browse cards
                use. */}
            {card.category_type === 'pronajem' && card.price_czk != null && (
              <span className="text-[var(--color-ink-4)] text-[0.7rem]">/měs</span>
            )}
            <PriceDelta
              pct={card.total_price_change_pct}
              changes={card.price_change_count}
              muted={inactive}
              className="card-tip"
            />
          </div>
          <div className="mt-0.5 flex items-center justify-between gap-2">
            <span className="truncate font-mono tabular-nums text-xs text-[var(--color-ink-4)]">
              {dims || '—'}
            </span>
            {mfYield != null && (
              <span
                className="card-tip shrink-0 font-mono tabular-nums text-[0.68rem] text-[var(--color-ink-3)]"
                title={MF_YIELD_TITLE}
              >
                {mfYield}
              </span>
            )}
          </div>
          {!readOnly && (
            <>
              <CardTags property_id={card.property_id} />
              <ArtifactLinkButton
                property_id={card.property_id}
                className="card-action mt-1 px-1.5 py-0.5 text-[0.68rem] leading-[1.2]"
              />
            </>
          )}
          {/* Who last moved it acting as the board's owner (ruling 5). Board
              data, so a read share sees it too. */}
          <DelegatedStamp stamp={card} className="card-tip mt-1 truncate" />
          {/* The broker line streams in behind the card. Its height is
              reserved while the read is in flight so the column does not
              reflow when it lands; once resolved, a card with no attributed
              broker collapses the space rather than holding an empty row. */}
          {broker ? (
            <p className="mt-0.5 truncate text-[0.7rem] text-[var(--color-ink-3)]">
              <Link
                to={ROUTES.brokerDetail.build({ id: broker.broker_id })}
                {...newTab}
                title={brokerHoverTitle(broker, brokerList?.fromInactive)}
                className="card-action hover:text-[var(--color-copper)] hover:underline underline-offset-2"
              >
                {broker.broker_display_name ?? 'Makléř'}
              </Link>
              {broker.broker_firm_label && (
                <span className="text-[var(--color-ink-4)]"> · {broker.broker_firm_label}</span>
              )}
              {others.length > 0 && (
                <span
                  className="card-tip text-[var(--color-ink-4)]"
                  title={others.map((b) => b.broker_display_name ?? 'Makléř').join(', ')}
                >
                  {' '}+{others.length}
                </span>
              )}
            </p>
          ) : tip?.broker_name ? (
            <p className="mt-0.5 truncate text-[0.7rem] text-[var(--color-ink-3)]">{tip.broker_name}</p>
          ) : brokersPending ? (
            <p className="mt-0.5 h-[0.95rem]" aria-hidden />
          ) : null}
        </div>
      </div>
    </div>
  );
}

export default function BoardCard({
  card,
  onRemove,
  size = 'sm',
}: {
  card: PipelineBoardCard;
  size?: PipelineCardSize;
  onRemove: (propertyId: number) => void;
}) {
  /* A read share's board: no drag handle, no trash (ruling 2). */
  const readOnly = useActingReadOnly();
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: `${CARD_PREFIX}${card.property_id}`,
    disabled: readOnly,
  });
  const [confirming, setConfirming] = useState(false);
  const style = {
    transform: CSS.Translate.toString(transform),
    opacity: isDragging ? 0.4 : undefined,
  };
  // Inactive cards recede via surface tint, matching Browse's "filed away"
  // treatment for delisted listings (rule: app-wide unification of the
  // is_active signal, not a bespoke Pipeline-only style).
  const surface = !card.is_active && !card.tip
    ? 'border-[var(--color-rule-soft)] bg-[var(--color-inset)]'
    : 'border-[var(--color-rule)] bg-[var(--color-paper-2)]';

  return (
    <div
      ref={setNodeRef}
      style={style}
      className={`relative rounded-[var(--radius-md)] border p-2.5 ${surface}`}
    >
      <div className="flex items-start gap-1.5">
        {!readOnly && (
          <button
            type="button"
            {...attributes}
            {...listeners}
            aria-label="Přetáhnout kartu do jiné fáze"
            className="card-action shrink-0 cursor-grab touch-none pt-0.5 leading-none text-[var(--color-ink-4)] hover:text-[var(--color-ink-2)] active:cursor-grabbing"
          >
            ⠿
          </button>
        )}
        <div className="min-w-0 flex-1">
          <CardFace card={card} size={size} />
        </div>
        {!readOnly && (
          <button
            type="button"
            onClick={() => setConfirming((v) => !v)}
            aria-label="Odebrat z pipeline"
            aria-expanded={confirming}
            title="Odebrat z pipeline"
            className="card-action shrink-0 rounded-[var(--radius-xs)] pt-0.5 text-[var(--color-ink-4)] hover:text-[var(--color-brick)] focus-visible:outline focus-visible:outline-1 focus-visible:outline-offset-1 focus-visible:outline-[var(--color-rule-strong)]"
          >
            <TrashIcon className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
      {/* Inline two-step confirm (the app's destructive-action pattern) — removing
          a property from the pipeline drops the card entirely. Stage moves are
          drag-only now; the select fallback was removed. */}
      {/* `!readOnly`: the owner can lower the share to read mid-confirm. */}
      {confirming && !readOnly && (
        <div className="card-action mt-2 flex items-center gap-2 border-t border-[var(--color-rule-soft)] pt-2 text-[0.72rem]">
          <span className="mr-auto text-[var(--color-ink-3)]">Odebrat z pipeline?</span>
          <button
            type="button"
            onClick={() => {
              setConfirming(false);
              onRemove(card.property_id);
            }}
            className="rounded-[var(--radius-sm)] border border-[var(--color-brick)] px-2 py-0.5 text-[var(--color-brick)] hover:bg-[var(--color-brick)]/10"
          >
            Odebrat
          </button>
          <button
            type="button"
            onClick={() => setConfirming(false)}
            className="rounded-[var(--radius-sm)] border border-[var(--color-rule)] px-2 py-0.5 text-[var(--color-ink-2)] hover:border-[var(--color-rule-strong)] hover:bg-[var(--color-rule-soft)]"
          >
            Zrušit
          </button>
        </div>
      )}
    </div>
  );
}
