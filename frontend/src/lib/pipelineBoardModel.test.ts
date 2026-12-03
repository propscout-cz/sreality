/* The board's row -> card projection, for a tip (migration 783): while the
 * card's property has no ad, the tip stands in for it (its type, deal and price
 * fill what the property lacks); once an ad arrives, the card is the ad's. */

import { describe, expect, it } from 'vitest';

import { PIPELINE_BOARD_COLS, composePipelineCards, type PipelineBoardRow } from './pipelineBoardModel';

const TIP = {
  id: 9,
  category_main: 'dum',
  category_type: 'prodej',
  price_czk: 12_500_000,
  broker_id: null,
  broker_name: 'Jana Tipová',
  place_text: 'Řevnice',
};

/* A property with no ad, as properties_public shows it: no listing, nothing rolled up. */
const BARE: PipelineBoardRow = {
  property_id: 501,
  stage_id: 1,
  board_position: 1,
  entered_stage_at: '2026-12-02T10:00:00Z',
  added_at: '2026-12-02T10:00:00Z',
  sreality_id: null,
  source: null,
  source_id_native: null,
  listing_id: null,
  category_main: null,
  display_label: null,
  disposition: null,
  subtype: null,
  area_m2: null,
  price_czk: null,
  mf_gross_yield_pct: null,
  total_price_change_pct: null,
  price_change_count: null,
  obec_id: null,
  okres_id: null,
  region_id: null,
  cast_obce_id: null,
  ulice_id: null,
  obec: null,
  is_active: false,
  category_type: null,
  price_per_m2: null,
  price_per_m2_basis: null,
  edited_by_account_id: null,
  edited_at: null,
  tip: TIP,
};

describe('composePipelineCards, a tip', () => {
  it('reads the tip column', () => {
    expect(PIPELINE_BOARD_COLS.split(', ').at(-1)).toBe('tip');
  });

  it('stands the tip in for the ad the property does not have yet', () => {
    const [card] = composePipelineCards([BARE]);
    expect(card.tip).toEqual(TIP);
    expect([card.category_main, card.category_type, card.price_czk]).toEqual(['dum', 'prodej', 12_500_000]);
    /* Not on the market: the status filter still reads it as inactive, and no per-m² figure is made up. */
    expect([card.is_active, card.price_per_m2, card.display_label]).toEqual([false, null, null]);
  });

  it('is the ad once the property has one (a merge)', () => {
    const [card] = composePipelineCards([
      { ...BARE, listing_id: 777, category_main: 'byt', category_type: 'pronajem', price_czk: 25_000, is_active: true },
    ]);
    expect(card.tip).toBeNull();
    expect([card.category_main, card.category_type, card.price_czk]).toEqual(['byt', 'pronajem', 25_000]);
  });

  it('a card with no tip is unchanged', () => {
    const [card] = composePipelineCards([{ ...BARE, tip: null }]);
    expect(card.tip).toBeNull();
    expect([card.category_main, card.price_czk]).toEqual([null, null]);
  });
});
