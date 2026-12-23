/* MarketGrowthFilter's two thresholds are the one DecimalField: a decimal comma
 * reads, other text is left alone, a clear is no threshold. */

import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import type { PriceStatDataset } from '@/lib/priceStats';

vi.mock('@/lib/priceStats', async (orig) => ({
  ...(await orig<typeof import('@/lib/priceStats')>()),
  fetchDatasets: vi.fn(),
  fetchNoDataCount: vi.fn(),
}));

import { fetchDatasets, fetchNoDataCount } from '@/lib/priceStats';
import MarketGrowthFilter from './MarketGrowthFilter';

const DATASET = { id: 1, name: 'Praha byty', start_ym: '2015-01', end_ym: '2026-10' } as PriceStatDataset;
const RULE = { datasetId: 1, fromYm: '2015-01', toYm: '2026-10', rentMinPct: 3, saleMinPct: null };

describe('<MarketGrowthFilter> thresholds', () => {
  it('reads a decimal comma, leaves other text alone, and a clear is no threshold', async () => {
    vi.mocked(fetchDatasets).mockResolvedValue([DATASET]);
    vi.mocked(fetchNoDataCount).mockResolvedValue(0);
    const onChange = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MarketGrowthFilter value={[RULE]} onChange={onChange} />
      </QueryClientProvider>,
    );
    const rent = await screen.findByRole('textbox', { name: 'Rent growth ≥ %/yr' });
    const sale = screen.getByRole('textbox', { name: 'Sale growth ≥ %/yr' });
    expect(rent).toHaveValue('3');
    for (const text of ['2', '2,', '2,5', '-', '']) fireEvent.change(rent, { target: { value: text } });
    fireEvent.change(sale, { target: { value: '-1,5' } });
    // The host keeps `value`, so each read differs from the 3 it holds.
    expect(onChange.mock.calls.map(([rules]) => [rules[0].rentMinPct, rules[0].saleMinPct])).toEqual([
      [2, null],
      [2, null],
      [2.5, null],
      [null, null],
      [3, -1.5],
    ]);
  });
});
