/* The Notifications feed's filter bar, one markup for both frames: where an alert comes
 * from (From), which events (Type) and unread only, over the one filter of lib/feedFilter.
 * From and Type are the app's filter menus (components/FilterMenu: a popover on the desktop,
 * the bottom sheet in the phone frame) holding pick-several chips; the row under the bar
 * names every choice that is on, each with its own ×. Two pairs never stand together, and
 * picking one side lets go of the other: a whole source and its named members ("All
 * watchdogs" already holds each of them), and the shared source and a type (a share is no
 * property event). Every collection of mine is offered, monitored or not, as one whose
 * monitoring was switched off keeps its alerts. A picked watchdog or collection the lists
 * no longer hold (retired, a stale link) stays as a clearable "#id" chip, never an
 * invisible filter. */
import { useId, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';

import { ActiveFilters, FilterMenu, type ActiveFilter, type FilterWords } from '@/components/FilterMenu';
import { Label, PickButton, SegmentedBar, type SegmentOption } from '@/components/controls';
import ReadFailedMark, { readFailed } from '@/components/ReadFailedMark';
import { listWatchdogSubscriptions } from '@/lib/api';
import { CHANGE_META } from '@/lib/changeKinds';
import { useCollections } from '@/lib/collectionCache';
import { collectionLabel } from '@/lib/collectionRules';
import { fromCount, toggled, type FeedFilter } from '@/lib/feedFilter';
import { WATCHDOG_KINDS, toggleNotifyKind } from '@/lib/notifyKinds';
import { watchdogKeys } from '@/lib/queries';
import type { NotificationSourceKind, WatchdogKind } from '@/lib/types';

const WORDS: FilterWords = {
  failed: 'did not load',
  done: 'Done',
  active: 'Active filters',
  remove: 'Remove filter',
};
const RETRY_WORDS = { failed: WORDS.failed, retry: 'Retry' };

const WHOLE_SOURCE: Record<NotificationSourceKind, string> = {
  collection_monitor: 'All collections',
  watchdog: 'All watchdogs',
  share: 'Shared with me',
};

const READ_OPTS: ReadonlyArray<SegmentOption<boolean>> = [
  { value: false, label: 'All' },
  { value: true, label: 'Unread' },
];

interface Named<T> {
  id: T;
  label: string;
}

/* The known items, then every picked id they no longer hold. */
const withStale = <T,>(known: Named<T>[], picked: T[], stale: (id: T) => string): Named<T>[] => [
  ...known,
  ...picked.filter((id) => !known.some((k) => k.id === id)).map((id) => ({ id, label: stale(id) })),
];

function ChipGroup({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  return (
    <div role="group" aria-labelledby={id}>
      <Label id={id}>{label}</Label>
      <div className="mt-1.5 flex flex-wrap gap-1">{children}</div>
    </div>
  );
}

export default function FeedFilterBar({
  filter,
  onChange,
  tone,
  trailing,
}: {
  filter: FeedFilter;
  onChange: (next: FeedFilter) => void;
  tone: 'desktop' | 'phone';
  /* A control of the page's own, last in the bar's row (the photo size switch). */
  trailing?: ReactNode;
}) {
  const watchdogsRead = useQuery({
    queryKey: watchdogKeys.subscriptions,
    queryFn: () => listWatchdogSubscriptions(),
  });
  const { mine, byId, query: collectionsRead } = useCollections();

  /* A source with named members: its group in From, and its side of the never-together rule. */
  const members = <K extends 'watchdog' | 'collection'>(
    kind: NotificationSourceKind,
    key: K,
    title: string,
    word: string,
    items: Named<FeedFilter[K][number]>[],
    read: { isError: boolean; data: unknown; refetch: () => unknown },
  ) => ({
    kind,
    key,
    title,
    read,
    chips: items.map(({ id, label }) => ({
      id,
      label,
      active: `${word} · ${label}`,
      on: (filter[key] as (typeof id)[]).includes(id),
      toggle: () =>
        onChange({
          ...filter,
          source: filter.source.filter((s) => s !== kind),
          [key]: toggled(filter[key] as (typeof id)[], id),
        }),
    })),
  });
  const groups = [
    members(
      'collection_monitor',
      'collection',
      'Collections',
      'Collection',
      withStale(
        mine.map((c) => ({ id: c.id, label: c.name })),
        filter.collection,
        (id) => {
          const c = byId.get(id);
          return c ? collectionLabel(c) : `#${id}`;
        },
      ),
      collectionsRead,
    ),
    members(
      'watchdog',
      'watchdog',
      'Watchdogs',
      'Watchdog',
      withStale(
        (watchdogsRead.data?.data ?? []).map((w) => ({ id: w.id, label: w.name })),
        filter.watchdog,
        (id) => `#${id.slice(0, 8)}`,
      ),
      watchdogsRead,
    ),
  ];

  const toggleSource = (kind: NotificationSourceKind) => {
    const on = !filter.source.includes(kind);
    const named = groups.find((g) => g.kind === kind)?.key;
    onChange({
      ...filter,
      source: toggled(filter.source, kind),
      ...(named && { [named]: [] }),
      ...(on && kind === 'share' && { type: [] }),
    });
  };
  const toggleType = (kind: WatchdogKind) =>
    onChange({
      ...filter,
      source: filter.source.filter((s) => s !== 'share'),
      type: toggleNotifyKind(filter.type, kind),
    });

  const whole = (kind: NotificationSourceKind) => (
    <PickButton variant="solid" on={filter.source.includes(kind)} onClick={() => toggleSource(kind)}>
      {WHOLE_SOURCE[kind]}
    </PickButton>
  );

  const active: ActiveFilter[] = [
    ...filter.source.map((kind) => ({
      key: `source:${kind}`,
      label: WHOLE_SOURCE[kind],
      onRemove: () => toggleSource(kind),
    })),
    ...groups.flatMap((g) =>
      g.chips.filter((c) => c.on).map((c) => ({ key: `${g.key}:${c.id}`, label: c.active, onRemove: c.toggle })),
    ),
    ...filter.type.map((kind) => ({
      key: `type:${kind}`,
      label: CHANGE_META[kind].label,
      onRemove: () => toggleType(kind),
    })),
  ];

  return (
    <div className="mt-6 max-md:mt-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <FilterMenu
          label="From"
          count={fromCount(filter)}
          failed={groups.some((g) => readFailed(g.read))}
          words={WORDS}
        >
          <div className="space-y-3">
            {groups.map((g) => (
              <ChipGroup key={g.kind} label={g.title}>
                {whole(g.kind)}
                {g.chips.map((c) => (
                  <PickButton key={c.id} variant="solid" on={c.on} onClick={c.toggle}>
                    {c.label}
                  </PickButton>
                ))}
                {readFailed(g.read) && (
                  <ReadFailedMark
                    what={g.title}
                    onRetry={() => void g.read.refetch()}
                    variant="header"
                    words={RETRY_WORDS}
                  />
                )}
              </ChipGroup>
            ))}
            <ChipGroup label="Shared">{whole('share')}</ChipGroup>
          </div>
        </FilterMenu>
        <FilterMenu label="Type" count={filter.type.length} words={WORDS}>
          <div className="flex flex-wrap gap-1">
            {WATCHDOG_KINDS.map(({ kind, hint }) => (
              <PickButton
                key={kind}
                variant="solid"
                on={filter.type.includes(kind)}
                onClick={() => toggleType(kind)}
                title={hint}
              >
                {CHANGE_META[kind].label}
              </PickButton>
            ))}
          </div>
        </FilterMenu>
        <SegmentedBar
          hug
          tone={tone}
          label="Read state"
          options={READ_OPTS}
          value={filter.unread}
          onChange={(unread) => onChange({ ...filter, unread })}
        />
        {trailing}
      </div>
      <ActiveFilters filters={active} words={WORDS} />
    </div>
  );
}
