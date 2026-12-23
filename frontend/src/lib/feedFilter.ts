/* The Notifications feed's ONE filter: what the URL says, what the list asks for and what
 * "Mark all read" marks (api/notifications.FeedFilter, the same clause for both statements).
 * Its keys are the URL's own. Where an alert comes FROM adds up (a whole source, named
 * watchdogs, named collections); the event types and unread narrow it. A share is no
 * property event, so a type and the shared source never stand together (the type wins a
 * link that holds both). Every key is absent at its default, so a pristine feed is a clean
 * /notifications and a filtered one is a link (lib/useUrlFilters). */
import { useCallback, useMemo } from 'react';

import { WATCHDOG_KINDS } from './notifyKinds';
import type { NotificationSourceKind, WatchdogKind } from './types';
import { useUrlFilters } from './useUrlFilters';

export interface FeedFilter {
  source: NotificationSourceKind[];
  watchdog: string[];
  collection: number[];
  type: WatchdogKind[];
  unread: boolean;
}

/* The bar's order: Collections, Watchdogs, Shared. */
const SOURCES: readonly NotificationSourceKind[] = ['collection_monitor', 'watchdog', 'share'];

const URL_DEFAULTS = { source: '', watchdog: '', collection: '', type: '', read: '' };

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const ROW_ID = /^[1-9]\d{0,14}$/;
const csv = (raw: string) => (raw ? raw.split(',') : []);

/* A value the API would refuse (a hand-edited link) is dropped, never sent: one bad id
 * must not turn the whole feed into an error. */
function fromUrl(url: typeof URL_DEFAULTS): FeedFilter {
  const type = WATCHDOG_KINDS.map((k) => k.kind).filter((k) => csv(url.type).includes(k));
  return {
    source: SOURCES.filter((s) => csv(url.source).includes(s) && !(s === 'share' && type.length)),
    watchdog: csv(url.watchdog).filter((id) => UUID.test(id)),
    collection: csv(url.collection).filter((id) => ROW_ID.test(id)).map(Number),
    type,
    unread: url.read === 'unread',
  };
}

export function useFeedFilter(): [FeedFilter, (next: FeedFilter) => void] {
  const [url, setUrl] = useUrlFilters(URL_DEFAULTS);
  const filter = useMemo(() => fromUrl(url), [url]);
  const set = useCallback(
    ({ unread, ...lists }: FeedFilter) =>
      setUrl({
        source: lists.source.join(','),
        watchdog: lists.watchdog.join(','),
        collection: lists.collection.join(','),
        type: lists.type.join(','),
        read: unread ? 'unread' : '',
      }),
    [setUrl],
  );
  return [filter, set];
}

/* How many From choices are on. */
export const fromCount = (f: FeedFilter) => f.source.length + f.watchdog.length + f.collection.length;
export const narrowsFeed = (f: FeedFilter) => fromCount(f) + f.type.length > 0;

export const toggled = <T,>(list: readonly T[], item: T): T[] =>
  list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
