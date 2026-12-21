/* Notifications at phone width (W5a): the SAME page inside the phone frame, no
 * phone fork. The frame's bell and the page read Shell's one unread observer
 * (one request), the page keeps every control, and its phone layout is the
 * `max-md:` pass. jsdom loads no CSS, so the layout is pinned on the classes
 * that carry it (as Health's phone pass is); the measured fit — no horizontal
 * scroll at 375 px and 320 px, prices never split — was checked in headless
 * Chromium, not here. */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import Shell from '@/components/Shell';
import * as api from '@/lib/api';
import * as auth from '@/lib/auth';
import * as queries from '@/lib/queries';
import { TitleController } from '@/lib/pageTitle';
import { PHONE_SHELL_QUERY } from '@/lib/phoneShell';
import { bareImage, type WatchdogDispatch } from '@/lib/types';
import { expectNoNestedInteractive } from '@/test/a11y';

import Notifications from './Notifications';

vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: vi.fn(),
}));
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listNotifications: vi.fn(),
  getNotificationUnreadCount: vi.fn(),
  markWatchdogDispatchSeen: vi.fn(async () => ({})),
  listWatchdogSubscriptions: vi.fn(),
  listCollections: vi.fn(),
}));
vi.mock('@/lib/queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/queries')>()),
  fetchImagesForListingIds: vi.fn(),
}));

const row: WatchdogDispatch = {
  id: 'd1',
  source_kind: 'collection_monitor',
  subscription_id: null,
  subscription_name: null,
  collection_id: 7,
  collection_name: 'Vinohrady investice',
  property_id: 999,
  listing_id: 501,
  change_kind: 'price_drop',
  actor_email: null,
  share_name: null,
  share_mode: null,
  share_kind: null,
  share_ref: null,
  dispatched_at: '2026-10-21T10:00:00+00:00',
  seen_at: null,
  trigger_price_czk: 11_900_000,
  prev_price_czk: 12_500_000,
  match_reason: null,
  category_main: 'byty',
  category_type: 'prodej',
  price_czk: 11_900_000,
  price_unit: null,
  area_m2: 86,
  disposition: '3+kk',
  subtype: null,
  display_label: 'Praha 2 – Vinohrady, Korunní',
  is_active: true,
  first_seen_at: null,
  last_seen_at: null,
  mf_gross_yield_pct: null,
  source: 'sreality',
  source_url: null,
};

const share: WatchdogDispatch = {
  ...row,
  id: 'd2',
  source_kind: 'share',
  change_kind: 'shared_collection',
  share_kind: 'collection',
  share_ref: '42',
  collection_id: 42,
  collection_name: 'Vinohrady',
  property_id: null,
  listing_id: null,
  display_label: null,
  price_czk: null,
  prev_price_czk: null,
  trigger_price_czk: null,
  actor_email: 'owner@example.com',
  share_name: 'Vinohrady',
  share_mode: null,
};

const originalMatchMedia = window.matchMedia;
function setNarrow(narrow: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: query === PHONE_SHELL_QUERY ? narrow : false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}

beforeEach(() => {
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
  vi.mocked(queries.fetchImagesForListingIds).mockResolvedValue(new Map());
  vi.mocked(api.getNotificationUnreadCount).mockResolvedValue({ unread_count: 2 });
  vi.mocked(api.listWatchdogSubscriptions).mockResolvedValue({ data: [], total: 0 });
  vi.mocked(api.listCollections).mockResolvedValue({ data: [], total: 0 });
  vi.mocked(api.listNotifications).mockResolvedValue({
    data: [row, share],
    next_cursor: null,
  });
  vi.mocked(auth.useAuth).mockReturnValue({
    isAdmin: false,
    session: null,
    user: { email: 'operator@example.cz' },
    loading: false,
    agendas: { notifications: true },
    signOut: vi.fn(),
  } as unknown as ReturnType<typeof auth.useAuth>);
  setNarrow(true);
});

afterEach(() => {
  window.matchMedia = originalMatchMedia;
  vi.clearAllMocks();
});

function renderPhone() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/notifications']}>
        <TitleController routes={[{ path: '/notifications', handle: { title: 'Notifications' } }]}>
          <Routes>
            <Route element={<Shell />}>
              <Route path="/notifications" element={<Notifications />} />
            </Route>
          </Routes>
        </TitleController>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('<Notifications> at phone width', () => {
  it('sits in the phone frame under the bell, which reads the same one count', async () => {
    renderPhone();
    /* The frame's header is the first banner; the page's own header follows. */
    const header = screen.getAllByRole('banner')[0];
    const bell = await within(header).findByRole('link', { name: 'Upozornění: 2 nepřečtená' });
    expect(bell).toHaveAttribute('aria-current', 'page');
    expect(within(header).getByRole('button', { name: 'Nové' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Mark all read' })).toBeEnabled());
    expect(api.getNotificationUnreadCount).toHaveBeenCalledTimes(1);
    /* The bell carries the count; the header's title does not repeat it. */
    expect(within(header).getByRole('heading', { level: 1 })).toHaveTextContent(/^Notifications$/);
    expect(document.title).not.toContain('(2)');
  });

  it('keeps every control of the desktop page, filter names in English', async () => {
    const { container } = renderPhone();
    expect(await screen.findByRole('link', { name: /^Price drop Praha 2/ })).toHaveAttribute('href', '/property/999');
    /* In place, not a new tab: that would leave the installed app. */
    expect(screen.getByRole('link', { name: /^Price drop Praha 2/ })).not.toHaveAttribute('target');
    for (const name of ['From', 'Type', 'All', 'Unread', 'Mark all read']) {
      expect(screen.getByRole('button', { name })).toBeInTheDocument();
    }
    expect(screen.getByRole('link', { name: 'Open collection' })).toHaveAttribute('href', '/collection/42');
    expectNoNestedInteractive(container);
  });

  it('lays out to the phone gutters with hairlines to the edge', async () => {
    renderPhone();
    const rowLink = await screen.findByRole('link', { name: /^Price drop Praha 2/ });
    const list = rowLink.closest('ul')!;
    expect(list.className).toContain('max-md:-mx-4');
    expect(list.parentElement!.parentElement!.className).toContain('max-md:px-4');
    /* A row turns into two lines beside its photo: chip and time, then what it is about. */
    const row = rowLink.parentElement!;
    expect(row.className).toContain('max-md:grid-cols-[0.375rem_auto_minmax(0,1fr)_auto]');
    expect(row.className).toContain('max-md:px-4');
    const [, photo, chip, about, time] = Array.from(row.children) as HTMLElement[];
    expect(about).toBe(rowLink);
    expect(photo).toHaveClass('max-md:row-span-2');
    expect(chip).toHaveClass('justify-self-start');
    expect(about).toHaveClass('max-md:col-start-3', 'max-md:col-span-2', 'max-md:row-start-2');
    expect(time).toHaveClass('max-md:col-start-4', 'max-md:row-start-1');
    /* The frame's header names the page and its bell carries the count; the
     * page adds no label above its title. */
    expect(screen.queryByText('Notifications', { selector: 'p' })).toBeNull();
  });

  /* Operator ruling 2026-10-27: a phone screen's pick-one is the joined bar in the
   * phone tone — chosen = ink on the inset well, never copper (colour on the phone
   * only ever means a stage). */
  /* A finger swipes where a pointer hovers: the row's photo is the phone strip,
     each slide its own link (no hover chevrons, no size switch), and a tap on it
     marks the row read as a tap on its text does. */
  it('swipes the row photo as a strip, and a tap on it marks the row read', async () => {
    vi.mocked(queries.fetchImagesForListingIds).mockResolvedValue(
      new Map([[501, [bareImage(1, null, 'https://cdn.example/1.jpg'), bareImage(2, null, 'https://cdn.example/2.jpg')]]]),
    );
    renderPhone();
    const photos = await screen.findByRole('group', { name: 'Fotky, 2' });
    expect(photos.parentElement!.parentElement).toHaveClass('card-action', 'w-[4.5rem]');
    const slide = within(photos).getByRole('link', { name: 'Fotka 1 z 2' });
    expect(slide).toHaveAttribute('href', '/property/999');
    expect(screen.queryByRole('button', { name: 'Next photo' })).toBeNull();
    expect(screen.queryByRole('group', { name: 'Photo size' })).toBeNull();
    fireEvent.click(slide);
    await waitFor(() => expect(api.markWatchdogDispatchSeen).toHaveBeenCalledWith(row.id));
  });

  it('draws the read filter as a phone-tone joined bar', async () => {
    renderPhone();
    await screen.findByRole('link', { name: /^Price drop Praha 2/ });
    const bar = screen.getByRole('group', { name: 'Read state' });
    const track = bar.firstElementChild as HTMLElement;
    expect(track).toHaveClass('h-8', 'border-[var(--color-rule-strong)]');
    const all = within(bar).getByRole('button', { name: 'All' });
    expect(all.parentElement).toBe(track);
    expect(all).toHaveAttribute('aria-pressed', 'true');
    expect(all).toHaveClass('bg-[var(--color-inset)]', 'text-[var(--color-ink)]');
    for (const b of within(bar).getAllByRole('button')) expect(b.className).not.toContain('copper');
  });

  /* The same menus as the desktop, in the phone's own panel. */
  it('opens From and Type as bottom sheets with a Done word', async () => {
    renderPhone();
    await screen.findByRole('link', { name: /^Price drop Praha 2/ });
    for (const menu of ['From', 'Type']) {
      fireEvent.click(screen.getByRole('button', { name: menu }));
      const sheet = await screen.findByRole('dialog', { name: menu });
      expect(within(sheet).getByRole('button', { name: menu === 'From' ? 'All watchdogs' : 'Price drop' })).toBeInTheDocument();
      fireEvent.click(within(sheet).getByRole('button', { name: 'Done' }));
      await waitFor(() => expect(screen.queryByRole('dialog', { name: menu })).toBeNull());
    }
  });

  /* Colour on the phone's own screens means a stage: a lit menu and an active filter are ink on inset. */
  it('draws a lit menu and its active filter without copper', async () => {
    renderPhone();
    await screen.findByRole('link', { name: /^Price drop Praha 2/ });
    fireEvent.click(screen.getByRole('button', { name: 'Type' }));
    const sheet = await screen.findByRole('dialog', { name: 'Type' });
    fireEvent.click(within(sheet).getByRole('button', { name: 'Price drop' }));
    fireEvent.click(within(sheet).getByRole('button', { name: 'Done' }));
    const lit = await screen.findByRole('button', { name: /^Type · 1/ });
    expect(lit).toHaveClass('bg-[var(--color-inset)]', 'text-[var(--color-ink)]');
    expect(lit.className).not.toContain('copper');
    const chip = within(screen.getByRole('list', { name: 'Active filters' })).getByRole('listitem');
    expect(chip).toHaveClass('bg-[var(--color-inset)]');
    expect(chip.className).not.toContain('copper');
  });

  it('wraps a price whole, never opening a line on its separator', async () => {
    renderPhone();
    const rowLink = await screen.findByRole('link', { name: /^Price drop Praha 2/ });
    const [price, move] = Array.from(rowLink.querySelectorAll('span.font-mono'));
    expect(price.textContent).toMatch(/^ · 11\s900\s000\sKč$/);
    expect(move.firstElementChild).toHaveClass('max-md:hidden');
    expect(price.className).toContain('whitespace-nowrap');
    expect(price.firstElementChild).toHaveClass('max-md:hidden');
    expect(price.firstElementChild!.textContent).toBe(' · ');
  });
});

describe('<Notifications> on the desktop', () => {
  it('keeps the unread count in the tab title', async () => {
    setNarrow(false);
    renderPhone();
    await waitFor(() => expect(document.title).toMatch(/Notifications \(2\)$/));
  });
});
