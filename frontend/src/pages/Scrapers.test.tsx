/* Scrapers: every limit types on the one number box, and a save sends the
 * number it read (a blank box inherits on a portal, unsets on the global card). */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { AppSetting, PortalAdminRow } from '@/lib/api';

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  listPortals: vi.fn(),
  listAppSettings: vi.fn(),
  updatePortalLimits: vi.fn(() => new Promise(() => {})),
  updateAppSetting: vi.fn(() => new Promise(() => {})),
}));

import { listAppSettings, listPortals, updateAppSetting, updatePortalLimits } from '@/lib/api';
import Scrapers from './Scrapers';

const GLOBAL: AppSetting = {
  key: 'scraper_limits_global', value: { index_rate: 2, detail_workers: 4, max_detail_per_run: null }, description: null, updated_at: null,
};
const PORTAL = {
  source: 'bazos', label: 'Bazoš', kind: 'scraper', sort_order: 1, is_enabled: true, supports_complete_walk: true,
  overrides: { detail_workers: 2 }, effective: { index_rate: 2, detail_workers: 2 }, baked_default: null,
} as PortalAdminRow;

const typeKeys = (box: HTMLElement, keys: string[]) => {
  for (const value of keys) fireEvent.change(box, { target: { value } });
};

function renderPage() {
  vi.mocked(listPortals).mockResolvedValue({ data: [PORTAL] });
  vi.mocked(listAppSettings).mockResolvedValue({ data: [GLOBAL] });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Scrapers />
    </QueryClientProvider>,
  );
}

describe('<Scrapers> limits', () => {
  it('saves the global limits typed key by key, a decimal comma read as a point and a blank unset', async () => {
    renderPage();
    const rate = await screen.findByRole('textbox', { name: 'Index rate (req/s)' });
    typeKeys(rate, ['2', '2,', '2,5']);
    const workers = screen.getByRole('textbox', { name: 'Detail workers' });
    expect(workers).toHaveAttribute('inputmode', 'numeric');
    typeKeys(workers, ['1', '12']);
    typeKeys(screen.getByRole('textbox', { name: 'Image workers' }), ['']);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(updateAppSetting).toHaveBeenCalled());
    expect(vi.mocked(updateAppSetting).mock.calls[0]).toEqual(['scraper_limits_global', expect.objectContaining({
      index_rate: 2.5, detail_workers: 12, image_workers: null, max_detail_per_run: null,
    })]);
  });

  it('sends a portal only the limits it sets, its blanks inheriting', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Bazoš/ }));
    const card = screen.getByRole('button', { name: /Bazoš/ }).parentElement as HTMLElement;
    const rate = within(card).getByRole('textbox', { name: 'Index rate (req/s)' });
    expect(rate).toHaveAttribute('placeholder', '2');
    typeKeys(rate, ['0', '0,', '0,7', '0,75']);
    fireEvent.click(within(card).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(updatePortalLimits).toHaveBeenCalledWith('bazos', { index_rate: 0.75, detail_workers: 2 }));
  });
});
