/* Notifications — the feed row's accessible NAME must be the row's own text.
 *
 * The unread dot used to carry aria-label="unread", which is injected as the
 * first token of the enclosing <Link> / <button> name — so a row renamed itself
 * the moment it was marked seen. The dot is now decorative and the state rides
 * on the control's DESCRIPTION, which is what these tests pin.
 *
 * Every row opens what lib/dispatchTarget names (the property by property_id,
 * a share by its kind), and older rows load as the end of the list comes into
 * view (keyset cursor).
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

import { notificationKeys } from '@/lib/queries';
import type {
  Collection,
  NotificationUnreadCount,
  WatchdogDispatch,
  WatchdogDispatchesResponse,
  WatchdogSubscription,
} from '@/lib/types';

const baseDispatch: WatchdogDispatch = {
  id: 'd1',
  triggers: [{ kind: 'watchdog', id: 's1', name: 'Praha 2+kk' }],
  property_id: 999,
  listing_id: 501,
  change_kind: 'new',
  share_kind: null,
  share_ref: null,
  actor_email: null,
  share_name: null,
  share_mode: null,
  dispatched_at: '2026-05-12T10:00:00+00:00',
  seen_at: null,
  trigger_price_czk: null,
  prev_price_czk: null,
  match_reason: null,
  category_main: 'byty',
  category_type: 'prodej',
  price_czk: 8_900_000,
  price_unit: null,
  area_m2: 55,
  disposition: '2+kk',
  subtype: null,
  display_label: 'Praha 5',
  is_active: true,
  first_seen_at: null,
  last_seen_at: null,
  mf_gross_yield_pct: null,
  source: 'sreality',
  source_url: null,
};

const share: WatchdogDispatch = {
  ...baseDispatch,
  id: 'd4',
  triggers: [],
  change_kind: 'shared_collection',
  actor_email: 'owner@example.com',
  share_name: 'Vinohrady',
  share_kind: 'collection',
  share_ref: '42',
  property_id: null,
  listing_id: null,
  display_label: null,
  price_czk: null,
};

const feed: WatchdogDispatchesResponse = {
  data: [
    baseDispatch,
    {
      ...baseDispatch,
      id: 'd2',
      // A bazos ad: no sreality id anywhere, and the row still opens its property.
      property_id: 4321,
      listing_id: 502,
      source: 'bazos',
      display_label: 'Brno-střed',
      seen_at: '2026-05-12T11:00:00+00:00',
    },
    share,
  ],
  next_cursor: null,
};

const counts: NotificationUnreadCount = { unread_count: 2 };

/* What the From menu names: the caller's watchdogs and the collections it monitors. */
const W1 = '00000000-0000-4000-8000-0000000000a1';
const W2 = '00000000-0000-4000-8000-0000000000a2';
const WATCHDOGS = [
  { id: W1, name: 'Praha 2+kk' },
  { id: W2, name: 'Domy Brno' },
] as WatchdogSubscription[];
const COLLECTIONS = [
  { id: 7, name: 'Shortlist', monitoring_enabled: true, owner_email: null },
  { id: 8, name: 'Archiv', monitoring_enabled: false, owner_email: null },
  { id: 9, name: 'Cizí', monitoring_enabled: true, owner_email: 'owner@example.com' },
] as Collection[];

// Factory is hoisted — keep it free of outer-scope references.
vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  listNotifications: vi.fn(),
  getNotificationUnreadCount: vi.fn(),
  markWatchdogDispatchSeen: vi.fn(),
  markAllNotificationsSeen: vi.fn(),
  listWatchdogSubscriptions: vi.fn(),
  listCollections: vi.fn(),
}));

/* The count is Shell's (lib/unreadCount), absent here: 0 unless a test names one. */
vi.mock('@/lib/unreadCount', async (orig) => {
  const real = await orig<typeof import('@/lib/unreadCount')>();
  return { ...real, useUnreadCount: vi.fn(real.useUnreadCount) };
});

vi.mock('@/lib/queries', async (orig) => ({
  ...(await orig<typeof import('@/lib/queries')>()),
  fetchImagesForListingIds: vi.fn(),
}));

import {
  getNotificationUnreadCount,
  listCollections,
  listNotifications,
  listWatchdogSubscriptions,
  markAllNotificationsSeen,
  markWatchdogDispatchSeen,
} from '@/lib/api';
import type { FeedFilter } from '@/lib/feedFilter';
import { useUnreadCount } from '@/lib/unreadCount';
import { familyTargets } from '@/lib/curationSync';
import { fetchImagesForListingIds } from '@/lib/queries';
import { revalidate } from '@/lib/revalidate';
import { bareImage } from '@/lib/types';
import { expectNoNestedInteractive } from '@/test/a11y';
import Notifications from './Notifications';

const EVERY_ALERT: FeedFilter = { source: [], watchdog: [], collection: [], type: [], unread: false };

/* The cache holds the first page as the infinite list stores it, and the API
 * answers the mount's refetch with that same page. */
function renderPage(page: WatchdogDispatchesResponse = feed, url = '/notifications') {
  vi.mocked(listNotifications).mockResolvedValue(page);
  vi.mocked(getNotificationUnreadCount).mockResolvedValue(counts);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(notificationKeys.feed(EVERY_ALERT), {
    pages: [{ rows: page.data, nextCursor: page.next_cursor ?? undefined }],
    pageParams: [null],
  });
  qc.setQueryData(notificationKeys.unreadCount, counts);
  const view = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Notifications />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, qc };
}

beforeEach(async () => {
  const real = await vi.importActual<typeof import('@/lib/unreadCount')>('@/lib/unreadCount');
  vi.mocked(useUnreadCount).mockImplementation(real.useUnreadCount);
  vi.mocked(listNotifications).mockReset();
  vi.mocked(markWatchdogDispatchSeen).mockReset();
  vi.mocked(fetchImagesForListingIds).mockReset();
  vi.mocked(fetchImagesForListingIds).mockResolvedValue(new Map());
  vi.mocked(markAllNotificationsSeen).mockReset();
  vi.mocked(markAllNotificationsSeen).mockResolvedValue({ updated: 0 });
  vi.mocked(listWatchdogSubscriptions).mockResolvedValue({ data: WATCHDOGS, total: WATCHDOGS.length });
  vi.mocked(listCollections).mockResolvedValue({ data: COLLECTIONS, total: COLLECTIONS.length });
});

describe('<Notifications> row names', () => {
  it('names an unread listing row by its own text and describes it as unread', () => {
    renderPage();
    const row = screen.getByRole('link', { name: /^New match Praha 5/ });
    expect(row).toHaveAccessibleDescription('unread');
  });

  it('names a read listing row identically — the name never flips on mark-seen', () => {
    renderPage();
    const read = screen.getByRole('link', { name: /^New match Brno-střed/ });
    expect(read).toHaveAccessibleDescription('');
  });
});

describe('<Notifications> New match rows', () => {
  it('name why the property entered the slice, a price cut with its two prices', () => {
    const cut: WatchdogDispatch = {
      ...baseDispatch,
      id: 'cut',
      match_reason: 'price',
      trigger_price_czk: 8_400_000,
      prev_price_czk: 9_000_000,
    };
    renderPage({ ...feed, data: [cut, { ...baseDispatch, id: 'old', display_label: 'Kolín' }] });
    const row = screen.getByRole('link', { name: /^New match Praha 5/ });
    expect(row).toHaveTextContent('Watchdog · Praha 2+kk · Price cut');
    expect(row).toHaveTextContent(/9\s000\s000.*→.*8\s400\s000/);
    /* Told before reasons existed: newly listed, as every New match then was. */
    expect(screen.getByRole('link', { name: /^New match Kolín/ })).toHaveTextContent('Newly listed');
  });
});

/* A row leads with the photos of the ad it fired on (components/RowPhoto over
   lib/hydration). The photo is a decoration: it never gates the row, never names
   it, its box is there before it, and its chevrons are no part of the row's link. */
describe('<Notifications> row photos', () => {
  const boxes = () => document.querySelectorAll('li [class*="aspect-[4/3]"]');
  const rowOf = (name: RegExp) => screen.getByRole('link', { name }).closest('li')!;
  const photos = (n: number) =>
    new Map([[501, Array.from({ length: n }, (_, i) => bareImage(i + 1, null, `https://cdn.example/501-${i + 1}.jpg`))]]);

  it('lead a listing row with its ad\'s first photo, and leave the row\'s name as its own text', async () => {
    vi.mocked(fetchImagesForListingIds).mockResolvedValue(photos(1));
    const { container } = renderPage();
    const row = rowOf(/^New match Praha 5/);
    await waitFor(() => expect(row.querySelector('img')).not.toBeNull());
    const img = row.querySelector('img')!;
    expect(img).toHaveAttribute('src', 'https://cdn.example/501-1.jpg');
    expect(img).toHaveAttribute('alt', '');
    expect(img).toHaveAttribute('loading', 'lazy');
    /* Dot, then the photo, then the kind chip. */
    expect(row.firstElementChild!.children[1]).toContainElement(img);
    expect(screen.getByRole('link', { name: /^New match Praha 5/ })).not.toContainElement(img);
    expectNoNestedInteractive(container);
  });

  it('page through the ad\'s photos in place, by chevron and by the arrow keys from the row', async () => {
    vi.mocked(fetchImagesForListingIds).mockResolvedValue(photos(3));
    renderPage();
    const row = rowOf(/^New match Praha 5/);
    await waitFor(() => expect(row.querySelector('img')).not.toBeNull());
    fireEvent.click(within(row).getByRole('button', { name: 'Next photo' }));
    expect(row.querySelector('img')).toHaveAttribute('src', 'https://cdn.example/501-2.jpg');
    fireEvent.keyDown(screen.getByRole('link', { name: /^New match Praha 5/ }), { key: 'ArrowLeft' });
    fireEvent.keyDown(screen.getByRole('link', { name: /^New match Praha 5/ }), { key: 'ArrowLeft' });
    expect(row.querySelector('img')).toHaveAttribute('src', 'https://cdn.example/501-3.jpg');
    /* Paging is not opening: the row was never marked read. */
    expect(markWatchdogDispatchSeen).not.toHaveBeenCalled();
  });

  it('draw the photo at the page\'s step, each double the last, remembered', async () => {
    renderPage();
    expect(boxes()[0]).toHaveClass('w-[4.5rem]');
    fireEvent.click(screen.getByRole('button', { name: 'Medium' }));
    expect(boxes()[0]).toHaveClass('w-36');
    fireEvent.click(screen.getByRole('button', { name: 'Large' }));
    expect(boxes()[0]).toHaveClass('w-72');
    expect(localStorage.getItem('sreality.notifications.photoSize')).toBe('lg');
    localStorage.removeItem('sreality.notifications.photoSize');
  });

  it('ask for the photos of the ads the rows fired on; a share has no ad and no box', async () => {
    renderPage();
    await waitFor(() => expect(fetchImagesForListingIds).toHaveBeenCalledTimes(1));
    expect(vi.mocked(fetchImagesForListingIds).mock.calls[0][0]).toEqual([501, 502]);
    expect(boxes()).toHaveLength(2);
    expect(screen.getByText(/owner@example\.com shared/).closest('li')!.querySelector('img')).toBeNull();
  });

  it('keep an empty box for an ad with no photo, and a dashed one for a photo that will not load', async () => {
    vi.mocked(fetchImagesForListingIds).mockResolvedValue(photos(1));
    renderPage();
    const row = rowOf(/^New match Praha 5/);
    await waitFor(() => expect(row.querySelector('img')).not.toBeNull());

    const bare = rowOf(/^New match Brno-střed/);
    expect(bare.querySelector('img')).toBeNull();
    expect(bare.querySelector('[class*="border-dashed"]')).toBeNull();
    expect(boxes()).toHaveLength(2);

    fireEvent.error(row.querySelector('img')!);
    expect(row.querySelector('img')).toBeNull();
    expect(row.querySelector('[class*="border-dashed"]')).not.toBeNull();
  });

  it('read each page\'s photos in its own buckets, so the next page never re-reads the last', async () => {
    const rows = Array.from({ length: 51 }, (_, i) => ({
      ...baseDispatch,
      id: `r${i}`,
      listing_id: 1000 + i,
      display_label: `Místo ${i}`,
    }));
    renderPage({ ...feed, data: rows });
    await waitFor(() => expect(fetchImagesForListingIds).toHaveBeenCalledTimes(4));
    const sizes = vi.mocked(fetchImagesForListingIds).mock.calls.map(([ids]) => ids.length);
    expect(sizes.sort((a, b) => a - b)).toEqual([1, 2, 24, 24]);
  });
});

describe('<Notifications> listing rows', () => {
  it('open the property page by property_id, whatever portal the ad is on', () => {
    renderPage();
    expect(screen.getByRole('link', { name: /^New match Praha 5/ })).toHaveAttribute('href', '/property/999');
    expect(screen.getByRole('link', { name: /^New match Brno-střed/ })).toHaveAttribute('href', '/property/4321');
  });

  /* The feed is triaged row by row: on the desktop a row opens in a new tab and
     the feed stays put. Opening it is reading it, whether by a click or by a
     middle-click (which fires auxclick, never click). */
  it('open in a new tab and mark the row read on a click or a middle-click', async () => {
    vi.mocked(markWatchdogDispatchSeen).mockResolvedValue({ ...baseDispatch, seen_at: '2026-05-12T12:00:00+00:00' });
    renderPage();
    const row = screen.getByRole('link', { name: /^New match Praha 5/ });
    expect(row).toHaveAttribute('target', '_blank');
    expect(row).toHaveAttribute('rel', 'noopener');

    fireEvent(row, new MouseEvent('auxclick', { bubbles: true, button: 2 })); // a right click marks nothing
    expect(markWatchdogDispatchSeen).not.toHaveBeenCalled();
    fireEvent(row, new MouseEvent('auxclick', { bubbles: true, button: 1 }));
    await waitFor(() => expect(markWatchdogDispatchSeen).toHaveBeenCalledTimes(1));
    expect(markWatchdogDispatchSeen).toHaveBeenCalledWith('d1');
  });

  it('open and mark the row read on a plain click too', async () => {
    vi.mocked(markWatchdogDispatchSeen).mockResolvedValue({ ...baseDispatch, seen_at: '2026-05-12T12:00:00+00:00' });
    renderPage();
    fireEvent.click(screen.getByRole('link', { name: /^New match Praha 5/ }));
    await waitFor(() => expect(markWatchdogDispatchSeen).toHaveBeenCalledTimes(1));
  });

  /* A watchdog's name alone read like the ad's title (operator, 2026-11-03), so the row says
     what kind of source told it first. */
  it('name their source by its kind, then its name', () => {
    const monitored: WatchdogDispatch = {
      ...baseDispatch, id: 'd3', triggers: [{ kind: 'collection_monitor', id: '7', name: 'Vinohrady' }],
      property_id: 77, change_kind: 'price_drop', display_label: 'Praha 2',
    };
    const gone: WatchdogDispatch = {
      ...baseDispatch, id: 'd5', triggers: [{ kind: 'watchdog', id: 's1', name: null }], property_id: 78,
      display_label: 'Kladno',
    };
    renderPage({ ...feed, data: [baseDispatch, monitored, gone] });
    expect(within(screen.getByRole('link', { name: /^New match Praha 5/ })).getByText('Watchdog · Praha 2+kk'))
      .toBeInTheDocument();
    expect(within(screen.getByRole('link', { name: /^Price drop Praha 2/ })).getByText('Collection · Vinohrady'))
      .toBeInTheDocument();
    expect(within(screen.getByRole('link', { name: /^New match Kladno/ })).getByText('Watchdog')).toBeInTheDocument();
  });

  /* One market event is one row (rule 16): every watchdog and collection that caught it is
     named on its grey line, in the order the API sends them (first catch first). */
  it('name every source that caught the event, in wire order', () => {
    const both: WatchdogDispatch = {
      ...baseDispatch, id: 'd7', change_kind: 'price_drop', property_id: 79, display_label: 'Beroun',
      triggers: [
        { kind: 'watchdog', id: 's2', name: 'Domy - Praha a Střední Čechy' },
        { kind: 'collection_monitor', id: '9', name: 'monitoring' },
      ],
    };
    const reversed: WatchdogDispatch = {
      ...both, id: 'd8', property_id: 80, display_label: 'Kolín',
      triggers: [...both.triggers].reverse(),
    };
    renderPage({ ...feed, data: [both, reversed] });
    const line = within(screen.getByRole('link', { name: /^Price drop Beroun/ }))
      .getByText('Watchdog · Domy - Praha a Střední Čechy').closest('p')!;
    expect(line.textContent).toBe('Watchdog · Domy - Praha a Střední Čechy · Collection · monitoring');
    /* On the phone a wrapped line never opens on the separator. */
    const sep = within(line).getByText('·', { exact: false, selector: 'span.max-md\\:hidden' });
    expect(sep.textContent).toBe(' · ');
    expect(within(screen.getByRole('link', { name: /^Price drop Kolín/ })).getByText('Collection · monitoring')
      .closest('p')!.textContent).toBe('Collection · monitoring · Watchdog · Domy - Praha a Střední Čechy');
  });

  it('render a row with nothing to open as a button that only marks it read', async () => {
    vi.mocked(markWatchdogDispatchSeen).mockResolvedValue({ ...baseDispatch, property_id: null });
    renderPage({ ...feed, data: [{ ...baseDispatch, property_id: null }] });
    expect(screen.queryByRole('link', { name: /^New match Praha 5/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /^New match Praha 5/ }));
    await waitFor(() => expect(markWatchdogDispatchSeen).toHaveBeenCalledWith('d1'));
  });
});

/* The feed's one filter (lib/feedFilter): the URL holds it, the list asks for it and
 * "Mark read" marks it. From and Type are the app's filter menus (components/FilterMenu). */
describe('<Notifications> filters', () => {
  const lastFilter = () => vi.mocked(listNotifications).mock.lastCall?.[0];
  const open = async (menu: 'From' | 'Type') => {
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${menu}`) }));
    return screen.findByRole('group', { name: menu });
  };

  it('offers each whole source, every watchdog and every collection of mine, monitored or not', async () => {
    renderPage();
    const from = await open('From');
    await within(from).findByRole('button', { name: 'Shortlist' });
    expect(within(from).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'All collections', 'Shortlist', 'Archiv', 'All watchdogs', 'Praha 2+kk', 'Domy Brno', 'Shared with me',
    ]);
    expect(within(from).queryByRole('button', { name: 'System' })).toBeNull();
  });

  it('asks for the named watchdogs, and for the whole source in their place', async () => {
    renderPage();
    const from = await open('From');
    fireEvent.click(await within(from).findByRole('button', { name: 'Praha 2+kk' }));
    fireEvent.click(within(from).getByRole('button', { name: 'Shortlist' }));
    await waitFor(() => expect(lastFilter()).toEqual({ ...EVERY_ALERT, watchdog: [W1], collection: [7] }));
    expect(screen.getByRole('button', { name: /^From · 2/ })).toBeInTheDocument();

    fireEvent.click(within(from).getByRole('button', { name: 'All watchdogs' }));
    await waitFor(() =>
      expect(lastFilter()).toEqual({ ...EVERY_ALERT, source: ['watchdog'], collection: [7] }));
    expect(within(from).getByRole('button', { name: 'Praha 2+kk' })).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(within(from).getByRole('button', { name: 'Domy Brno' }));
    await waitFor(() => expect(lastFilter()).toEqual({ ...EVERY_ALERT, watchdog: [W2], collection: [7] }));
  });

  it('asks for the picked event kinds in stored order, under the labels the alerts carry', async () => {
    renderPage();
    const type = await open('Type');
    expect(within(type).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'New match', 'Price drop', 'Price rise', 'Left the market', 'Back on the market', 'New portal',
    ]);
    fireEvent.click(within(type).getByRole('button', { name: 'Left the market' }));
    fireEvent.click(within(type).getByRole('button', { name: 'Price drop' }));
    await waitFor(() => expect(lastFilter()).toEqual({ ...EVERY_ALERT, type: ['price_drop', 'inactive'] }));
  });

  it('names every choice that is on under the bar, each with its own remove', async () => {
    renderPage(feed, `/notifications?source=collection_monitor&watchdog=${W1}&type=inactive`);
    const active = await screen.findByRole('list', { name: 'Active filters' });
    await within(active).findByText('Watchdog · Praha 2+kk');
    expect(within(active).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'All collections', 'Watchdog · Praha 2+kk', 'Left the market',
    ]);
    expect(lastFilter()).toEqual({ ...EVERY_ALERT, source: ['collection_monitor'], watchdog: [W1], type: ['inactive'] });

    fireEvent.click(within(active).getByRole('button', { name: 'Remove filter Watchdog · Praha 2+kk' }));
    await waitFor(() => expect(lastFilter()).toEqual({ ...EVERY_ALERT, source: ['collection_monitor'], type: ['inactive'] }));
  });

  it('keeps a picked watchdog or collection the lists no longer hold as a clearable #id', async () => {
    const gone = '00000000-0000-4000-8000-0000000000ff';
    renderPage(feed, `/notifications?watchdog=${gone}&collection=8,77`);
    const active = await screen.findByRole('list', { name: 'Active filters' });
    await within(active).findByText('Collection · Archiv');
    expect(within(active).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Collection · Archiv', 'Collection · #77', 'Watchdog · #00000000',
    ]);
  });

  it('drops what the API would refuse from a hand-edited link, never failing the feed', async () => {
    renderPage(feed, '/notifications?watchdog=nope&collection=x,1e21,-3,7.5,7&type=shared_collection,new&source=system&read=unread');
    await waitFor(() =>
      expect(lastFilter()).toEqual({ ...EVERY_ALERT, collection: [7], type: ['new'], unread: true }));
  });

  /* A share is no property event: the two never stand together, the last pick wins. */
  it('lets go of Shared when a type is picked, and of the types when Shared is', async () => {
    renderPage(feed, '/notifications?source=share,watchdog');
    const type = await open('Type');
    fireEvent.click(within(type).getByRole('button', { name: 'Price drop' }));
    await waitFor(() =>
      expect(lastFilter()).toEqual({ ...EVERY_ALERT, source: ['watchdog'], type: ['price_drop'] }));
    fireEvent.click(screen.getByRole('button', { name: /^Type/ }));

    const from = await open('From');
    fireEvent.click(within(from).getByRole('button', { name: 'Shared with me' }));
    await waitFor(() => expect(lastFilter()).toEqual({ ...EVERY_ALERT, source: ['watchdog', 'share'] }));
  });

  it('reads a link that holds both Shared and a type as the type alone', async () => {
    renderPage(feed, '/notifications?source=share&type=price_drop');
    await waitFor(() => expect(lastFilter()).toEqual({ ...EVERY_ALERT, type: ['price_drop'] }));
  });

  it('marks read what the filter shows, under the one button', async () => {
    vi.mocked(useUnreadCount).mockReturnValue({ visible: true, count: 2 });
    renderPage(feed, `/notifications?watchdog=${W1}`);
    fireEvent.click(screen.getByRole('button', { name: 'Mark all read' }));
    await waitFor(() =>
      expect(markAllNotificationsSeen).toHaveBeenCalledWith({ ...EVERY_ALERT, watchdog: [W1] }));
  });

  it('marks everything read under no filter, and under Unread alone', async () => {
    vi.mocked(useUnreadCount).mockReturnValue({ visible: true, count: 2 });
    renderPage(feed, '/notifications?read=unread');
    fireEvent.click(screen.getByRole('button', { name: 'Mark all read' }));
    await waitFor(() =>
      expect(markAllNotificationsSeen).toHaveBeenCalledWith({ ...EVERY_ALERT, unread: true }));
  });

  it('says nothing matches when a filter leaves the feed empty', async () => {
    renderPage({ ...feed, data: [] }, '/notifications?type=price_rise');
    expect(await screen.findByText('Nothing matches these filters')).toBeInTheDocument();
  });

  /* Operator ruling 2026-10-27: a pick-one is the one joined bar (SegmentedBar),
   * chosen filled copper on the desktop. */
  it('draws Read state as the joined bar and asks for unread rows only', async () => {
    renderPage();
    const bar = screen.getByRole('group', { name: 'Read state' });
    const track = bar.firstElementChild as HTMLElement;
    expect(track).toHaveClass('border', 'bg-[var(--color-paper-2)]');
    const buttons = within(bar).getAllByRole('button');
    expect(buttons.map((b) => b.textContent)).toEqual(['All', 'Unread']);
    for (const b of buttons) expect(b.parentElement).toBe(track);
    const all = within(bar).getByRole('button', { name: 'All' });
    expect(all).toHaveClass('bg-[var(--color-copper)]', 'text-[var(--color-on-copper)]');

    fireEvent.click(within(bar).getByRole('button', { name: 'Unread' }));
    expect(within(bar).getByRole('button', { name: 'Unread' })).toHaveAttribute('aria-pressed', 'true');
    expect(all).toHaveAttribute('aria-pressed', 'false');
    await waitFor(() => expect(lastFilter()).toEqual({ ...EVERY_ALERT, unread: true }));
  });
});

describe('<Notifications> share rows', () => {
  it('shows the sentence and links to the shared collection', () => {
    renderPage();
    const text = screen.getByRole('button', { name: /^Shared collection owner@example\.com shared the collection "Vinohrady"/ });
    expect(text).toHaveAccessibleDescription('unread');
    expect(screen.getByRole('link', { name: 'Open collection' })).toHaveAttribute('href', '/collection/42');
    expect(screen.getByRole('link', { name: 'Open collection' })).toHaveAttribute('target', '_blank');
  });

  it('marks the share read when the collection is opened', async () => {
    vi.mocked(markWatchdogDispatchSeen).mockResolvedValue({ ...share, seen_at: '2026-05-12T12:00:00+00:00' });
    renderPage();
    fireEvent.click(screen.getByRole('link', { name: 'Open collection' }));
    await waitFor(() => expect(markWatchdogDispatchSeen).toHaveBeenCalledWith('d4'));
  });

  /* The same kind and the same renderer for a pipeline share (migration 641). */
  it('renders a pipeline share with the one renderer, linking to the pipeline', () => {
    const pipelineShare = {
      ...share,
      id: 'd5',
      share_name: null,
      share_mode: 'edit' as const,
      change_kind: 'shared_pipeline' as const,
      share_kind: 'pipeline' as const,
      share_ref: '0b0b0b0b-0000-4000-8000-000000000002',
    };
    renderPage({ ...feed, data: [pipelineShare] });
    expect(
      screen.getByRole('button', { name: /^Shared pipeline owner@example\.com shared their pipeline with you \(edit\)/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open pipeline' })).toHaveAttribute('href', '/pipeline');
    expect(screen.queryByRole('link', { name: 'Open collection' })).toBeNull();
  });

  /* A dashboard share (migration 647) names its kind and the dashboard's uuid;
   * the link opens Browse › Stats, which loads the dashboard from the URL. */
  it('renders a dashboard share with the one renderer, linking to the Stats tab', async () => {
    vi.mocked(markWatchdogDispatchSeen).mockResolvedValue({ ...share, id: 'd6', seen_at: '2026-05-12T12:00:00+00:00' });
    const dashboardShare = {
      ...share,
      id: 'd6',
      share_name: 'Ceny Praha',
      change_kind: 'shared_dashboard' as const,
      share_kind: 'dashboard' as const,
      share_ref: '6f1c2d3e-0000-4000-8000-000000000001',
    };
    renderPage({ ...feed, data: [dashboardShare] });
    expect(
      screen.getByRole('button', { name: /^Shared dashboard owner@example\.com shared the dashboard "Ceny Praha" with you/ }),
    ).toBeInTheDocument();
    const link = screen.getByRole('link', { name: 'Open dashboard' });
    expect(link).toHaveAttribute('href', '/browse?tab=stats&dashboard=6f1c2d3e-0000-4000-8000-000000000001');
    expect(screen.queryByRole('link', { name: 'Open pipeline' })).toBeNull();
    fireEvent.click(link);
    await waitFor(() => expect(markWatchdogDispatchSeen).toHaveBeenCalledWith('d6'));
  });

  it('renders a share it cannot open as text alone, with no link', () => {
    renderPage({ ...feed, data: [{ ...share, share_ref: null }] });
    expect(screen.getByRole('button', { name: /^Shared collection owner@example\.com shared the collection "Vinohrady"/ }))
      .toBeInTheDocument();
    expect(screen.queryByRole('link')).toBeNull();
  });

  /* R11: no text is stored (migration 656), so once the share ends the API sends
   * neither the sharer's address nor the collection's name, and the row says so. */
  it('names neither the sharer nor the collection once the share has ended', () => {
    renderPage({ ...feed, data: [{ ...share, actor_email: null, share_name: null }] });
    expect(screen.getByRole('button', { name: /^Shared collection Someone shared a collection with you/ })).toBeInTheDocument();
    expect(screen.queryByText(/owner@example\.com/)).toBeNull();
  });

  it('nests no control inside another', () => {
    const { container } = renderPage();
    expectNoNestedInteractive(container);
  });
});

/* jsdom has no IntersectionObserver; this one records each observer so a test
 * can bring the end of the list into view by hand. */
class FakeIO {
  static instances: FakeIO[] = [];
  constructor(readonly callback: IntersectionObserverCallback) {
    FakeIO.instances.push(this);
  }
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
  takeRecords(): IntersectionObserverEntry[] {
    return [];
  }
  reach(): void {
    this.callback(
      [{ isIntersecting: true } as IntersectionObserverEntry],
      this as unknown as IntersectionObserver,
    );
  }
}

describe('<Notifications> older rows on reaching the end', () => {
  const fullPage: WatchdogDispatchesResponse = {
    ...feed,
    data: Array.from({ length: 50 }, (_, i) => ({ ...baseDispatch, id: `p1-${i}`, display_label: `Řádek ${i}` })),
    next_cursor: 'cursor-1',
  };
  const older: WatchdogDispatchesResponse = {
    ...feed,
    data: [{ ...baseDispatch, id: 'p2-0', display_label: 'Nejstarší' }],
    next_cursor: null,
  };

  beforeEach(() => {
    FakeIO.instances = [];
    vi.stubGlobal('IntersectionObserver', FakeIO);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('loads the page after next_cursor when the end of the list comes into view', async () => {
    renderPage(fullPage);
    let answerOlder: (page: WatchdogDispatchesResponse) => void = () => {};
    vi.mocked(listNotifications).mockImplementation((_filter, page) =>
      page.cursor === 'cursor-1'
        ? new Promise((resolve) => {
            answerOlder = resolve;
          })
        : Promise.resolve(fullPage),
    );
    expect(screen.queryByRole('button', { name: 'Load more' })).toBeNull();
    expect(FakeIO.instances).toHaveLength(1);

    act(() => FakeIO.instances[0].reach());
    await waitFor(() =>
      expect(listNotifications).toHaveBeenCalledWith(EVERY_ALERT, { cursor: 'cursor-1', limit: 50 }),
    );
    /* The same word the busy button used to show. */
    expect(await screen.findByText('Loading…')).toBeInTheDocument();

    act(() => answerOlder(older));
    /* By text: a role query computes all 51 rows' names on every poll. */
    expect(await screen.findByText(/^Nejstarší/)).toBeInTheDocument();
    expect(screen.getByText('Řádek 0')).toBeInTheDocument();
    /* Exhausted, the list ends silently, as it did under the button. */
    await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull());
    expect(screen.queryByText('End of results')).toBeNull();
  });

  it('watches nothing and adds no end line when the API names no next page', async () => {
    renderPage({ ...fullPage, next_cursor: null });
    await waitFor(() => expect(listNotifications).toHaveBeenCalled());
    expect(FakeIO.instances).toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Load more' })).toBeNull();
    expect(screen.queryByText('End of results')).toBeNull();
    expect(vi.mocked(listNotifications).mock.calls.every(([, page]) => page.cursor === undefined)).toBe(true);
  });
});

describe('<Notifications> header', () => {
  it('titles the page with the h1 alone, no small-caps label above it', () => {
    renderPage();
    const title = screen.getByRole('heading', { level: 1, name: 'What changed' });
    expect(title.previousElementSibling).toBeNull();
    expect(screen.queryByText('Notifications', { selector: 'p' })).toBeNull();
  });
});

/* The count is Shell's one observer (lib/unreadCount); the page polls none of
 * its own, so outside Shell it reads zero and has nothing to mark. */
/* W7, ruling Q1b re-ruled 2026-11-01: "if I resolve a notification in another window
 * or the app, I want the count to update everywhere." */
describe('<Notifications> follows the curation clock', () => {
  const read = { ...feed, data: feed.data.map((d) => ({ ...d, seen_at: '2026-05-12T12:00:00+00:00' })) };
  const name = /^New match Praha 5/;

  it('polls nothing: the feed re-reads on the clock alone', () => {
    const { qc } = renderPage();
    const query = qc.getQueryCache().find({ queryKey: notificationKeys.feed(EVERY_ALERT) });
    expect(query?.observers[0].options.refetchInterval).toBeUndefined();
  });

  it('a row marked read elsewhere reads as read within one clock answer', async () => {
    const { qc } = renderPage();
    await waitFor(() => expect(listNotifications).toHaveBeenCalled());
    expect(screen.getByRole('link', { name })).toHaveAccessibleDescription('unread');
    vi.mocked(listNotifications).mockResolvedValue(read);
    await act(async () => {
      void revalidate(qc, familyTargets(qc, 'notifications', null));
    });
    await waitFor(() => expect(screen.getByRole('link', { name })).toHaveAccessibleDescription(''));
  });

  it('holds the rows under the pointer and pays when it leaves', async () => {
    const { qc } = renderPage();
    await waitFor(() => expect(listNotifications).toHaveBeenCalled());
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const row = screen.getByRole('link', { name });
    fireEvent.pointerOver(row);
    const before = vi.mocked(listNotifications).mock.calls.length;
    vi.mocked(listNotifications).mockResolvedValue(read);
    await act(async () => {
      void revalidate(qc, familyTargets(qc, 'notifications', null));
    });
    expect(listNotifications).toHaveBeenCalledTimes(before);
    expect(screen.getByRole('link', { name })).toHaveAccessibleDescription('unread');

    fireEvent.pointerLeave(row);
    await waitFor(() => expect(screen.getByRole('link', { name })).toHaveAccessibleDescription(''));
  });

  it('a click under the pointer reads as read and drops the count at once, the write still in flight', async () => {
    const { qc } = renderPage();
    await waitFor(() => expect(listNotifications).toHaveBeenCalled());
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    let answer!: (row: typeof baseDispatch) => void;
    vi.mocked(markWatchdogDispatchSeen).mockReturnValue(new Promise((resolve) => {
      answer = resolve as typeof answer;
    }) as never);
    const row = screen.getByRole('link', { name });
    fireEvent.pointerOver(row);
    const unreadBefore = qc.getQueryData<{ unread_count: number }>(notificationKeys.unreadCount)!.unread_count;
    fireEvent.click(row);
    expect(qc.getQueryData<{ unread_count: number }>(notificationKeys.unreadCount)!.unread_count).toBe(unreadBefore - 1);
    await waitFor(() => expect(row).toHaveAccessibleDescription(''));
    fireEvent.click(row); // already read: no second write
    expect(markWatchdogDispatchSeen).toHaveBeenCalledTimes(1);
    await act(async () => {
      answer({ ...baseDispatch, seen_at: '2026-05-12T12:00:00+00:00' });
    });
    expect(row).toHaveAccessibleDescription('');
  });

  it('a failed read offers a retry; a failed re-read keeps the rows, the banner under them', async () => {
    const { qc } = renderPage();
    await waitFor(() => expect(listNotifications).toHaveBeenCalled());
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    vi.mocked(listNotifications).mockRejectedValue(new Error('down'));
    await act(async () => {
      void revalidate(qc, familyTargets(qc, 'notifications', null));
    });
    expect(await screen.findByText(/Failed to load/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name })).toBeInTheDocument();

    vi.mocked(listNotifications).mockResolvedValue(read);
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(screen.queryByText(/Failed to load/)).toBeNull());
    expect(screen.getByRole('link', { name })).toHaveAccessibleDescription('');
  });

  it('a mark-seen that fails puts the row and the count back', async () => {
    const { qc } = renderPage();
    await waitFor(() => expect(listNotifications).toHaveBeenCalled());
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const unreadBefore = qc.getQueryData<{ unread_count: number }>(notificationKeys.unreadCount)!.unread_count;
    vi.mocked(markWatchdogDispatchSeen).mockRejectedValue(new Error('down'));
    fireEvent.click(screen.getByRole('link', { name }));
    await waitFor(() => expect(screen.getByRole('link', { name })).toHaveAccessibleDescription('unread'));
    expect(qc.getQueryData<{ unread_count: number }>(notificationKeys.unreadCount)!.unread_count).toBe(unreadBefore);
  });
});

describe('<Notifications> unread count', () => {
  it('reads the shared observer and polls no count of its own', () => {
    vi.mocked(getNotificationUnreadCount).mockClear();
    renderPage();
    expect(getNotificationUnreadCount).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Mark all read' })).toBeDisabled();
  });
});
