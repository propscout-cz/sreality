/* The Notifications feed's ONE filter: what the URL says, what the list asks for and what
 * "Mark read" marks (api/notifications.FeedFilter, the same clause for both statements).
 * Where an alert comes FROM adds up (a whole source, named watchdogs, named collections);
 * the event kinds and unread narrow it. Every key is absent at its default, so a pristine
 * feed is a clean /notifications and a filtered one is a link (lib/useUrlFilters). */
import { useCallback, useMemo } from 'react';

import { WATCHDOG_KINDS } from './notifyKinds';
import type { NotificationSourceKind, WatchdogKind } from './types';
import { useUrlFilters } from './useUrlFilters';

export interface FeedFilter {
  sources: NotificationSourceKind[];
  watchdogs: string[];
  collections: number[];
  kinds: WatchdogKind[];
  unread: boolean;
}

export const EVERY_ALERT: FeedFilter = { sources: [], watchdogs: [], collections: [], kinds: [], unread: false };

/* The bar's order: Collections, Watchdogs, Shared. */
export const FEED_SOURCES: readonly NotificationSourceKind[] = ['collection_monitor', 'watchdog', 'share'];

const URL_DEFAULTS = { source: '', watchdog: '', collection: '', type: '', read: '' };
export type FeedUrlState = typeof URL_DEFAULTS;
type UrlState = FeedUrlState;

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const csv = (raw: string) => (raw ? raw.split(',') : []);

/* A value the API would refuse (a hand-edited link) is dropped, never sent: one bad id
 * must not turn the whole feed into an error. */
function fromUrl(url: UrlState): FeedFilter {
  return {
    sources: FEED_SOURCES.filter((s) => csv(url.source).includes(s)),
    watchdogs: csv(url.watchdog).filter((id) => UUID.test(id)),
    collections: csv(url.collection).map(Number).filter((id) => Number.isInteger(id) && id > 0),
    kinds: WATCHDOG_KINDS.map((k) => k.kind).filter((k) => csv(url.type).includes(k)),
    unread: url.read === 'unread',
  };
}

const toUrl = (f: FeedFilter): UrlState => ({
  source: f.sources.join(','),
  watchdog: f.watchdogs.join(','),
  collection: f.collections.join(','),
  type: f.kinds.join(','),
  read: f.unread ? 'unread' : '',
});

export function useFeedFilter(): [FeedFilter, (next: FeedFilter) => void] {
  const [url, setUrl] = useUrlFilters(URL_DEFAULTS);
  const filter = useMemo(() => fromUrl(url), [url]);
  const set = useCallback((next: FeedFilter) => setUrl(toUrl(next)), [setUrl]);
  return [filter, set];
}

/* How many From choices are on; with the kinds, what "Mark read" no longer covers whole. */
export const fromCount = (f: FeedFilter) => f.sources.length + f.watchdogs.length + f.collections.length;
export const narrowsFeed = (f: FeedFilter) => fromCount(f) + f.kinds.length > 0;

export const toggled = <T,>(list: readonly T[], item: T): T[] =>
  list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
