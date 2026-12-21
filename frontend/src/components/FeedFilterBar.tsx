/* The Notifications feed's filter bar, one markup for both frames: where an alert comes
 * from (From), which events (Type) and unread only, over the one filter of lib/feedFilter.
 * From and Type are the app's filter menus (components/FilterMenu: a popover on the desktop,
 * the bottom sheet in the phone frame) holding pick-several chips; the row under the bar
 * names every choice that is on, each with its own ×. A whole source and its named members
 * never stand together: "All watchdogs" already holds each of them, so picking one side
 * lets go of the other. A picked watchdog or collection the lists no longer hold (retired,
 * unmonitored, a stale link) stays as a clearable "#id" chip, never an invisible filter. */
import { useId, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';

import { ActiveFilters, FilterMenu, type ActiveFilter, type FilterWords } from '@/components/FilterMenu';
import { Label, PickButton, SegmentedBar, type SegmentOption } from '@/components/controls';
import { readFailed } from '@/components/ReadFailedMark';
import { listWatchdogSubscriptions } from '@/lib/api';
import { CHANGE_META } from '@/lib/changeKinds';
import { useCollections } from '@/lib/collectionCache';
import { collectionLabel } from '@/lib/collectionRules';
import { fromCount, toggled, type FeedFilter } from '@/lib/feedFilter';
import { WATCHDOG_KINDS } from '@/lib/notifyKinds';
import { watchdogKeys } from '@/lib/queries';
import type { NotificationSourceKind } from '@/lib/types';

const WORDS: FilterWords = {
  failed: 'did not load',
  done: 'Done',
  active: 'Active filters',
  remove: 'Remove filter',
};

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

function ChipGroup({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  return (
    <div role="group" aria-labelledby={id}>
      <Label id={id}>{label}</Label>
      <div className="mt-1.5 flex flex-wrap gap-1">{children}</div>
    </div>
  );
}

function Retry({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <button type="button" onClick={onRetry} className="text-xs text-[var(--color-brick)] underline underline-offset-2">
      {what} {WORDS.failed}. Retry
    </button>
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

  const known = watchdogsRead.data?.data ?? [];
  const watchdogs: Named<string>[] = [
    ...known.map((w) => ({ id: w.id, label: w.name })),
    ...filter.watchdogs
      .filter((id) => !known.some((w) => w.id === id))
      .map((id) => ({ id, label: `#${id.slice(0, 8)}` })),
  ];
  const monitored = mine.filter((c) => c.monitoring_enabled);
  const collections: Named<number>[] = [
    ...monitored.map((c) => ({ id: c.id, label: c.name })),
    ...filter.collections
      .filter((id) => !monitored.some((c) => c.id === id))
      .map((id) => {
        const c = byId.get(id);
        return { id, label: c ? collectionLabel(c) : `#${id}` };
      }),
  ];

  const toggleSource = (kind: NotificationSourceKind) =>
    onChange({
      ...filter,
      sources: toggled(filter.sources, kind),
      watchdogs: kind === 'watchdog' ? [] : filter.watchdogs,
      collections: kind === 'collection_monitor' ? [] : filter.collections,
    });
  const without = (kind: NotificationSourceKind) => filter.sources.filter((s) => s !== kind);
  const toggleWatchdog = (id: string) =>
    onChange({ ...filter, sources: without('watchdog'), watchdogs: toggled(filter.watchdogs, id) });
  const toggleCollection = (id: number) =>
    onChange({
      ...filter,
      sources: without('collection_monitor'),
      collections: toggled(filter.collections, id),
    });
  const toggleKind = (kind: (typeof filter.kinds)[number]) =>
    /* Stored order, whatever order they were clicked in: one link per filter. */
    onChange({
      ...filter,
      kinds: WATCHDOG_KINDS.map((k) => k.kind).filter((k) => toggled(filter.kinds, kind).includes(k)),
    });

  const whole = (kind: NotificationSourceKind) => (
    <PickButton variant="solid" on={filter.sources.includes(kind)} onClick={() => toggleSource(kind)}>
      {WHOLE_SOURCE[kind]}
    </PickButton>
  );

  const active: ActiveFilter[] = [
    ...filter.sources.map((kind) => ({
      key: `source:${kind}`,
      label: WHOLE_SOURCE[kind],
      onRemove: () => toggleSource(kind),
    })),
    ...collections
      .filter((c) => filter.collections.includes(c.id))
      .map((c) => ({ key: `collection:${c.id}`, label: `Collection · ${c.label}`, onRemove: () => toggleCollection(c.id) })),
    ...watchdogs
      .filter((w) => filter.watchdogs.includes(w.id))
      .map((w) => ({ key: `watchdog:${w.id}`, label: `Watchdog · ${w.label}`, onRemove: () => toggleWatchdog(w.id) })),
    ...filter.kinds.map((kind) => ({
      key: `kind:${kind}`,
      label: CHANGE_META[kind].label,
      onRemove: () => toggleKind(kind),
    })),
  ];

  return (
    <div className="mt-6 max-md:mt-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <FilterMenu
          label="From"
          count={fromCount(filter)}
          failed={readFailed(watchdogsRead) || readFailed(collectionsRead)}
          words={WORDS}
        >
          <div className="space-y-3">
            <ChipGroup label="Collections">
              {whole('collection_monitor')}
              {collections.map((c) => (
                <PickButton
                  key={c.id}
                  variant="solid"
                  on={filter.collections.includes(c.id)}
                  onClick={() => toggleCollection(c.id)}
                >
                  {c.label}
                </PickButton>
              ))}
              {readFailed(collectionsRead) && (
                <Retry what="Collections" onRetry={() => void collectionsRead.refetch()} />
              )}
            </ChipGroup>
            <ChipGroup label="Watchdogs">
              {whole('watchdog')}
              {watchdogs.map((w) => (
                <PickButton
                  key={w.id}
                  variant="solid"
                  on={filter.watchdogs.includes(w.id)}
                  onClick={() => toggleWatchdog(w.id)}
                >
                  {w.label}
                </PickButton>
              ))}
              {readFailed(watchdogsRead) && (
                <Retry what="Watchdogs" onRetry={() => void watchdogsRead.refetch()} />
              )}
            </ChipGroup>
            <ChipGroup label="Shared">{whole('share')}</ChipGroup>
          </div>
        </FilterMenu>
        <FilterMenu label="Type" count={filter.kinds.length} words={WORDS}>
          <div className="flex flex-wrap gap-1">
            {WATCHDOG_KINDS.map(({ kind, hint }) => (
              <PickButton
                key={kind}
                variant="solid"
                on={filter.kinds.includes(kind)}
                onClick={() => toggleKind(kind)}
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
