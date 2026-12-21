/* The one Notifications feed: watchdog matches, collection-monitor change
 * events and things shared with me, from one endpoint. A read/triage surface —
 * filter by where a row comes from, its event and unread (the URL holds the filter,
 * lib/feedFilter; "Mark read" marks what it shows), mark one read, open what a row is about
 * (lib/dispatchTarget; on the desktop in a new tab, so the feed stays where it
 * was — lib/linkGestures `useNewTabProps`). The deal pipeline, the watchdog list and this feed stay
 * distinct; this is where "what changed about things I care about" lives, and
 * its unseen rows are the count the nav badge, the phone bell and the app icon
 * show (lib/unreadCount). Older rows load as the end of the list comes into
 * view (components/InfiniteSentinel, as on Browse; keyset, newest first).
 *
 * ONE PAGE FOR BOTH FRAMES (W5a): below 768 px the same markup lays out to the
 * phone's 16 px gutters (`max-md:`). The frame's header already names the page
 * and its bell carries the count, so the explanation steps aside (the empty
 * state still explains); the rows' hairlines run to the screen edge as the
 * roll's do, and a row turns into two lines beside its photo — kind and time,
 * then what it is about — whose prices never split.
 *
 * A listing row leads with the photos of the ad it fired on (components/RowPhoto
 * over lib/hydration's photo read, never a gate on the row), paged in place and
 * drawn small or large by the page's own switch. The photo's box is fixed before
 * the photo lands, so a row never reflows; a share has no ad and no box.
 *
 * A coalesced push opens this page as `/notifications?d={delivery}`: the open is
 * reported once and the parameter dropped (lib/push). */

import { Suspense, useId, useMemo, useRef, type MouseEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQueryClient, type InfiniteData } from '@tanstack/react-query';
import {
  listNotifications,
  markAllNotificationsSeen,
  markWatchdogDispatchSeen,
} from '@/lib/api';
import { revalidateTables, tableReads } from '@/lib/curationSync';
import { narrowsFeed, useFeedFilter, type FeedFilter } from '@/lib/feedFilter';
import { notificationKeys } from '@/lib/queries';
import { cachePatch } from '@/lib/revalidate';
import { useListHold } from '@/lib/useListHold';
import { useOptimisticWrite } from '@/lib/useOptimisticWrite';
import { dispatchTarget } from '@/lib/dispatchTarget';
import { useNewTabProps } from '@/lib/linkGestures';
import { ROUTES } from '@/lib/routes';
import { lazyChunk } from '@/lib/lazyChunk';
import { usePageTitle } from '@/lib/pageTitle';
import { usePhoneShell } from '@/lib/phoneShell';
import { usePushOpenedParam } from '@/lib/push';
import { useUnreadCount } from '@/lib/unreadCount';
import { useInfiniteList, type InfiniteListPage } from '@/lib/useInfiniteList';
import { fmtAbsolute, fmtCount, fmtCzk, fmtRelative } from '@/lib/format';
import { listingKindLabel } from '@/lib/enums';
import { CHANGE_META, matchReasonLabel } from '@/lib/changeKinds';
import { CardHydrationProvider } from '@/lib/hydration';
import { PHOTOS_PER_CARD } from '@/lib/hydration/cardPhotos';
import ErrorBanner from '@/components/ErrorBanner';
import FeedFilterBar from '@/components/FeedFilterBar';
import { pagePhotosOnArrows, type ImageCarouselHandle } from '@/components/ImageCarousel';
import InfiniteSentinel from '@/components/InfiniteSentinel';
import {
  ListingRowPhoto,
  ROW_PHOTO_WIDTH,
  RowPhotoSizeToggle,
  useRowPhotoSize,
  type RowPhotoSize,
} from '@/components/RowPhoto';
import type { DispatchTrigger, WatchdogDispatch } from '@/lib/types';

const PAGE_SIZE = 50;
const noop = () => {};
/* The one decoration a row renders; every other is off (lib/hydration). */
const PHOTOS = { photos: PHOTOS_PER_CARD } as const;
/* The phone's strip stays out of the first-visit bundle, as the phone rolls do. */
const RowPhotoStrip = lazyChunk(() => import('@/components/phone/RowPhotoStrip'));
const PHOTO_SIZE_KEY = 'sreality.notifications.photoSize';

/* dispatchTarget's answer for a row with nothing to open: the feed itself. */
const FEED = ROUTES.notifications.build();

export default function Notifications() {
  const qc = useQueryClient();
  const [filter, setFilter] = useFeedFilter();
  usePushOpenedParam();

  const feedKey = notificationKeys.feed(filter);
  const feed = useInfiniteList<WatchdogDispatch>({
    queryKey: feedKey,
    queryFn: async (cursor) => {
      const resp = await listNotifications(filter, {
        limit: PAGE_SIZE,
        cursor: (cursor as string | null) ?? undefined,
      });
      return { rows: resp.data, nextCursor: resp.next_cursor ?? undefined };
    },
    pageSize: PAGE_SIZE,
    getRowId: (d) => d.id,
  });
  /* The feed follows the curation clock (W7, lib/curationSync): a mark-seen, a new
   * event or a retired watchdog anywhere re-reads it within one clock read, but
   * never under the hand (ruling Q3(c)): the rows park while the pointer rests on
   * them or a finger is down, the bell's count follows at once. No poll. */
  const hand = useListHold([feedKey]);

  const markAll = useMutation({
    mutationFn: () => markAllNotificationsSeen(filter),
    onSuccess: () => revalidateTables(qc, ['notification_dispatches']),
  });

  const rows = feed.rows;
  const pages = useMemo(() => {
    const out: WatchdogDispatch[][] = [];
    for (let i = 0; i < rows.length; i += PAGE_SIZE) out.push(rows.slice(i, i + PAGE_SIZE));
    return out;
  }, [rows]);
  /* No poll comes back for a failed read, so it offers its own retry; a failed next
   * page or re-read keeps the rows already drawn, the banner under them. */
  const failed = feed.isError ? (
    <ErrorBanner
      flush={rows.length === 0}
      title="Failed to load:"
      message={feed.error?.message ?? 'The notifications did not load.'}
      retryLabel="Retry"
      onRetry={feed.isFetchNextPageError ? feed.fetchNextPage : feed.refetch}
    />
  ) : null;
  /* Shell's one unread observer (lib/unreadCount), the number the bells show. */
  const { count: unread } = useUnreadCount();

  // Tab title carries the unread count, capped like the nav badge so the two
  // never disagree. Zero → the plain "Notifications" route handle. Not in the
  // phone frame: the title is its header's, beside the bell that has the count.
  const phone = usePhoneShell();
  usePageTitle(!phone && unread > 0 ? `Notifications (${unread > 99 ? '99+' : unread})` : null);
  const tone = phone ? 'phone' : 'desktop';
  const photoSize = useRowPhotoSize(PHOTO_SIZE_KEY);

  return (
    <div className="px-6 py-8 max-w-5xl mx-auto max-md:px-4 max-md:pt-5 max-md:pb-6">
      <Header
        unread={unread}
        narrowed={narrowsFeed(filter)}
        onMarkAll={() => markAll.mutate()}
        markAllPending={markAll.isPending}
      />

      <FeedFilterBar
        filter={filter}
        onChange={setFilter}
        tone={tone}
        /* The phone's row photo is its own strip, at its own size. */
        trailing={
          phone ? null : (
            <div className="ml-auto">
              <RowPhotoSizeToggle size={photoSize} />
            </div>
          )
        }
      />

      <div {...hand} className="mt-7 max-md:mt-4">
        {feed.isLoading ? (
          <div className="text-sm text-[var(--color-ink-3)]">Loading…</div>
        ) : failed && rows.length === 0 ? (
          failed
        ) : rows.length === 0 ? (
          <EmptyState filter={filter} />
        ) : (
          <>
            <ul className="divide-y divide-[var(--color-rule-soft)] border-t border-b border-[var(--color-rule-soft)] max-md:-mx-4">
              {pages.map((page, i) => (
                <RowsPage key={i} rows={page} photoSize={photoSize.value} />
              ))}
            </ul>
            {/* Only while there is more: the list ends silently, as it did under the button. */}
            {feed.hasNextPage && (
              <InfiniteSentinel
                /* A failed next page waits for the banner's retry: it would ask again in a loop. */
                onReach={feed.isFetchNextPageError ? noop : feed.fetchNextPage}
                hasNextPage
                isFetchingNextPage={feed.isFetchingNextPage}
                loadedCount={rows.length}
                total={null}
              />
            )}
            {failed}
          </>
        )}
      </div>
    </div>
  );
}

function Header({
  unread,
  narrowed,
  onMarkAll,
  markAllPending,
}: {
  unread: number;
  /* A From or Type filter is on: the button marks what it shows, and says so. */
  narrowed: boolean;
  onMarkAll: () => void;
  markAllPending: boolean;
}) {
  return (
    <header className="flex items-end justify-between gap-4 max-md:items-center">
      <div className="min-w-0">
        <h1
          className="text-[2.1rem] leading-tight max-md:text-[1.5rem]"
          style={{ fontFamily: 'var(--font-display)', fontWeight: 600 }}
        >
          What changed
        </h1>
        <p className="mt-2 text-sm text-[var(--color-ink-2)] max-md:hidden">
          Watchdog matches and changes to properties in your monitored
          collections — price moves, delistings, relistings, new sources — and
          collections shared with you.{' '}
          {unread > 0 && (
            <span className="text-[var(--color-ink-3)]">
              {fmtCount(unread)} unread.
            </span>
          )}
        </p>
      </div>
      <button
        type="button"
        onClick={onMarkAll}
        disabled={markAllPending || unread === 0}
        className="shrink-0 px-3 py-1.5 text-[0.78rem] rounded-[var(--radius-sm)] border border-[var(--color-rule)] text-[var(--color-ink-2)] hover:border-[var(--color-rule-strong)] hover:text-[var(--color-ink)] disabled:opacity-40 disabled:cursor-not-allowed transition-colors max-md:h-9 max-md:py-0 max-md:text-[13px]"
      >
        {markAllPending ? 'Marking…' : narrowed ? 'Mark these read' : 'Mark all read'}
      </button>
    </header>
  );
}

/* A page of rows under its own photo read: the read is keyed on its cohort, so one
 * cohort that grew with every page would re-read all earlier photos as each next
 * page lands (Browse buckets its photos the same way, lib/hydration). The page is
 * the key's index, never its first row: a new event at the top would otherwise
 * remount every page. */
function RowsPage({ rows, photoSize }: { rows: WatchdogDispatch[]; photoSize: RowPhotoSize }) {
  const listingIds = useMemo(
    () => rows.flatMap((d) => (d.listing_id == null ? [] : [d.listing_id])),
    [rows],
  );
  return (
    <CardHydrationProvider listingIds={listingIds} renders={PHOTOS}>
      {rows.map((d) => (
        <li key={d.id}>
          <NotificationRow dispatch={d} photoSize={photoSize} />
        </li>
      ))}
    </CardHydrationProvider>
  );
}

/* One feed row. A share has no listing subject, so it renders as a text row;
 * an event a watchdog or collection caught renders the listing card. One
 * component per shape so each calls its hooks unconditionally (rules-of-hooks) —
 * the dispatcher itself uses none. */
function NotificationRow({ dispatch: d, photoSize }: { dispatch: WatchdogDispatch; photoSize: RowPhotoSize }) {
  if (d.share_kind != null) return <ShareNotificationRow dispatch={d} />;
  return <StandardNotificationRow dispatch={d} photoSize={photoSize} />;
}

type FeedPages = InfiniteData<InfiniteListPage<WatchdogDispatch>>;

/* The one optimistic write of a row (lib/useOptimisticWrite): the row reads as read
 * and the bell drops one inside the click, so neither waits for a re-read a hand on
 * the list has parked (the pointer is on the row it just clicked). The re-read
 * follows: under the Unread filter the row leaves when the hand does. */
function useMarkSeen(d: WatchdogDispatch): () => void {
  const markSeen = useOptimisticWrite({
    mutationKey: ['write', 'notifications', 'mark-seen'],
    mutationFn: () => markWatchdogDispatchSeen(d.id),
    patch: () => [
      cachePatch<FeedPages>({ queryKey: notificationKeys.anyFeed }, (old) => old && {
        ...old,
        pages: old.pages.map((p) => ({
          ...p,
          rows: p.rows.map((r) => (r.id === d.id ? { ...r, seen_at: new Date().toISOString() } : r)),
        })),
      }),
      cachePatch<{ unread_count: number }>({ queryKey: notificationKeys.unreadCount, exact: true }, (old) =>
        old && { ...old, unread_count: Math.max(0, old.unread_count - 1) }),
    ],
    revalidate: tableReads(['notification_dispatches'], null),
  });
  return () => {
    if (d.seen_at == null) markSeen.mutate();
  };
}

/* A middle-click opens a row's link too, but fires `auxclick`, never `click`;
 * an opened row is a read row either way. */
const onMiddleClick = (fn: () => void) => (e: MouseEvent) => {
  if (e.button === 1) fn();
};

/* The unread dot is decorative; the state rides on the control's description
 * (`id`), so marking a row seen never renames it. */
function UnreadDot({ unread, id, color }: { unread: boolean; id: string; color: string }) {
  return (
    <span className="mt-1.5 w-1.5 shrink-0 max-md:mt-2.5">
      {unread && (
        <>
          <span className="block w-1.5 h-1.5 rounded-full" style={{ background: color }} aria-hidden />
          <span id={id} hidden>
            unread
          </span>
        </>
      )}
    </span>
  );
}

/* A wrapped line ends on " ·", never starts on one. */
const NBSP = '\u00a0';
/* A source that caught the event, its kind first, so a watchdog's name never
 * reads as the ad's title. */
const triggerLabel = (t: DispatchTrigger) => {
  const kind = t.kind === 'collection_monitor' ? 'Collection' : 'Watchdog';
  return t.name ? `${kind} · ${t.name}` : kind;
};
/* A row line on the phone: text and figures as items that wrap whole. */
const PHONE_FIGURES = 'max-md:flex max-md:flex-wrap max-md:items-baseline max-md:gap-x-2 max-md:whitespace-normal';

function StandardNotificationRow({ dispatch: d, photoSize }: { dispatch: WatchdogDispatch; photoSize: RowPhotoSize }) {
  const markSeen = useMarkSeen(d);
  const unread = d.seen_at == null;
  const unreadId = useId();
  const chipId = useId();
  const textId = useId();
  const photo = useRef<ImageCarouselHandle | null>(null);
  const phone = usePhoneShell();
  const meta = CHANGE_META[d.change_kind] ?? {
    label: d.change_kind,
    dot: 'var(--color-ink-3)',
  };
  const place = d.display_label ?? '—';
  const to = dispatchTarget(d);
  const newTab = useNewTabProps();
  /* The row's one control: the text, stretched over the whole row (globals.css
   * `.stretched-link`), named by the kind chip and itself. The photo's chevrons
   * are its siblings above it, never inside a link. */
  const control = {
    id: textId,
    onClick: markSeen,
    'aria-labelledby': `${chipId} ${textId}`,
    'aria-describedby': unread ? unreadId : undefined,
    className:
      'stretched-link block min-w-0 text-left max-md:col-span-2 max-md:col-start-3 max-md:row-start-2',
  };
  const text = (
    <>
      <p className={`text-sm text-[var(--color-ink)] group-hover:text-[var(--color-copper)] transition-colors truncate ${PHONE_FIGURES}`}>
        <span>
          <span className="font-medium">{place}</span>
          {listingKindLabel(d) && (
            <span className="text-[var(--color-ink-3)]">{NBSP}· {listingKindLabel(d)}</span>
          )}
        </span>
        {d.price_czk != null && (
          <span className="text-[var(--color-ink-2)] font-mono tabular-nums whitespace-nowrap">
            <span className="max-md:hidden">{' '}· </span>
            {fmtCzk(d.price_czk)}
          </span>
        )}
      </p>
      <p className={`mt-0.5 text-[0.78rem] text-[var(--color-ink-3)] truncate ${PHONE_FIGURES}`}>
        {/* Every source that caught the event, in the order it caught it (rule 16). */}
        {(d.triggers ?? []).map((t, i) => (
          <span key={`${t.kind}:${t.id}`}>
            {i > 0 && <span className="max-md:hidden">{' '}· </span>}
            {triggerLabel(t)}
          </span>
        ))}
        {/* A New match names why it entered the watchdog's slice (migration 735). */}
        {d.change_kind === 'new' && (
          <span className="whitespace-nowrap">
            <span className="max-md:hidden">{' '}· </span>
            {matchReasonLabel(d)}
          </span>
        )}
        {d.prev_price_czk != null && d.trigger_price_czk != null && (
          <span className="font-mono tabular-nums text-[var(--color-ink-4)] whitespace-nowrap">
            <span className="max-md:hidden">{' '}· </span>
            {fmtCzk(d.prev_price_czk)} → {fmtCzk(d.trigger_price_czk)}
          </span>
        )}
      </p>
    </>
  );

  return (
    /* A grid so the photo can lead on both frames: one line of dot, photo, kind,
     * what it is about, time on the desktop; below 768 px the photo spans two
     * lines, kind and time on the first, what it is about on the second. On the
     * phone the figures are flex items: one that does not fit starts the next
     * line whole, without the " · " (a dot opening a line reads as noise). */
    <div
      onKeyDown={pagePhotosOnArrows(photo)}
      className="group relative grid grid-cols-[0.375rem_auto_auto_minmax(0,1fr)_auto] items-start gap-x-3 py-3.5 max-md:grid-cols-[0.375rem_auto_minmax(0,1fr)_auto] max-md:gap-x-2.5 max-md:gap-y-1.5 max-md:px-4"
    >
      <UnreadDot unread={unread} id={unreadId} color="var(--color-copper)" />

      {/* A finger swipes where a pointer hovers: the phone's own row strip. */}
      {phone ? (
        <Suspense fallback={<span className="block aspect-[4/3] max-md:row-span-2 w-[4.5rem] rounded-[var(--radius-sm)] bg-[var(--color-inset)]" />}>
          <RowPhotoStrip listingId={d.listing_id} to={to} onOpen={markSeen}
            className={`max-md:row-span-2 w-[4.5rem] ${d.is_active === false ? 'saturate-[0.4] brightness-[0.97]' : ''}`}
          />
        </Suspense>
      ) : (
        <ListingRowPhoto
          ref={photo}
          listingId={d.listing_id}
          inactive={d.is_active === false}
          className={`${ROW_PHOTO_WIDTH[photoSize]} max-md:row-span-2`}
        />
      )}

      <span
        id={chipId}
        className="mt-0.5 inline-flex items-center gap-1.5 justify-self-start px-2 py-0.5 text-[0.7rem] rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-paper-2)] text-[var(--color-ink-2)]"
      >
        <span
          aria-hidden
          className="w-1.5 h-1.5 rounded-full"
          style={{ background: meta.dot }}
        />
        {meta.label}
      </span>

      {to === FEED ? (
        <button type="button" {...control}>{text}</button>
      ) : (
        <Link to={to} {...newTab} {...control} onAuxClick={onMiddleClick(markSeen)}>{text}</Link>
      )}

      <RowTime iso={d.dispatched_at} />
    </div>
  );
}

/* When the row was dispatched; the exact time on hover. On the phone it closes
 * the first line, in the roll's mono. */
function RowTime({ iso }: { iso: string }) {
  return (
    <span
      className="shrink-0 text-[0.7rem] tracking-wide text-[var(--color-ink-4)] cursor-help mt-0.5 max-md:col-start-4 max-md:row-start-1 max-md:ml-auto max-md:mt-[5px] max-md:font-mono max-md:text-[11px] max-md:tracking-normal max-md:tabular-nums"
      title={fmtAbsolute(iso)}
    >
      {fmtRelative(iso)}
    </span>
  );
}

/* What each share kind's link says. */
const SHARE_META = {
  collection: { open: 'Open collection' },
  pipeline: { open: 'Open pipeline' },
  dashboard: { open: 'Open dashboard' },
} as const;

/* A share's sentence, from the sharer and the live name (migration 656: no text
 * is stored). Each part falls back on its own: the email once no share joins the
 * two accounts, the name once the thing is no longer readable. */
function shareSentence(d: WatchdogDispatch): string {
  const who = d.actor_email ?? 'Someone';
  switch (d.share_kind) {
    case 'collection':
      return d.share_name
        ? `${who} shared the collection "${d.share_name}" with you`
        : `${who} shared a collection with you`;
    case 'dashboard':
      return d.share_name
        ? `${who} shared the dashboard "${d.share_name}" with you`
        : `${who} shared a dashboard with you`;
    case 'pipeline':
      return `${who} shared their pipeline with you${
        d.share_mode ? ` (${d.share_mode === 'edit' ? 'edit' : 'view only'})` : ''
      }`;
    default:
      return 'Something was shared with you.';
  }
}

/* share: someone shared a collection, their pipeline or a Stats dashboard with
 * me (migrations 610, 641, 647: one kind, one renderer). A text row (shareSentence
 * names the owner and what was shared); pressing the text marks it read, the link
 * marks it read and opens what dispatchTarget names. Two sibling controls, never a
 * link inside a button; no link when there is nothing to open. */
function ShareNotificationRow({ dispatch: d }: { dispatch: WatchdogDispatch }) {
  const markSeen = useMarkSeen(d);
  const unread = d.seen_at == null;
  const unreadId = useId();
  const meta = CHANGE_META[d.change_kind];
  const kind = d.share_kind ? SHARE_META[d.share_kind] : null;
  const to = dispatchTarget(d);
  const newTab = useNewTabProps();

  return (
    <div className="flex items-start gap-3 py-3.5 max-md:flex-wrap max-md:gap-x-2.5 max-md:gap-y-1 max-md:px-4">
      <UnreadDot unread={unread} id={unreadId} color="var(--color-copper)" />
      <button
        type="button"
        onClick={markSeen}
        aria-describedby={unread ? unreadId : undefined}
        className="min-w-0 flex-1 text-left flex items-start gap-3 max-md:flex-col max-md:gap-1.5"
      >
        <span className="mt-0.5 inline-flex items-center gap-1.5 shrink-0 px-2 py-0.5 text-[0.7rem] rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-paper-2)] text-[var(--color-ink-2)]">
          <span aria-hidden className="w-1.5 h-1.5 rounded-full" style={{ background: meta.dot }} />
          {meta.label}
        </span>
        <span className="min-w-0 flex-1 text-sm text-[var(--color-ink)] break-words max-md:flex-none">
          {shareSentence(d)}
        </span>
      </button>
      {kind && to !== FEED && (
        <Link
          to={to}
          {...newTab}
          onClick={markSeen}
          onAuxClick={onMiddleClick(markSeen)}
          className="shrink-0 mt-0.5 text-[0.78rem] text-[var(--color-ink-2)] underline decoration-[var(--color-rule-strong)] underline-offset-2 hover:text-[var(--color-ink)] hover:decoration-[var(--color-ink-3)] transition-colors max-md:order-last max-md:-my-1.5 max-md:inline-flex max-md:min-h-11 max-md:basis-full max-md:items-center max-md:pl-4 max-md:text-[13px]"
        >
          {kind.open}
        </Link>
      )}
      <RowTime iso={d.dispatched_at} />
    </div>
  );
}

function EmptyState({ filter }: { filter: FeedFilter }) {
  return (
    <div className="px-6 py-12 text-center border border-dashed border-[var(--color-rule)] rounded-[var(--radius-md)] max-md:px-4 max-md:py-8">
      <p className="text-[0.7rem] tracking-[0.18em] uppercase text-[var(--color-ink-3)]">
        {narrowsFeed(filter)
          ? 'Nothing matches these filters'
          : filter.unread
            ? 'Nothing unread'
            : 'No notifications yet'}
      </p>
      <p className="mt-2 text-sm text-[var(--color-ink-2)]">
        Turn on monitoring for a collection, or save a watchdog, and changes show
        up here. A collection, a pipeline or a dashboard someone shares with you
        is announced here too.
      </p>
    </div>
  );
}
