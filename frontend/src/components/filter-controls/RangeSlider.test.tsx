/* RangeSlider's number cells — each the one DecimalField.
 *
 * Pinned here: the cells read a decimal comma and spaced thousands and leave
 * other text alone; a side typed at the axis bound means "no bound" (null); a
 * number past the axis is held at it, and min > max swapped, only once the box
 * is left — never per key. The thumbs are FilterForm.test's. */

import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { RangeSlider, type RangeBounds } from './RangeSlider';

type Range = [number | null, number | null];

function Host({ bounds, start, seen }: { bounds: RangeBounds; start: Range; seen: Range[] }) {
  const [value, setValue] = useState<Range>(start);
  return (
    <RangeSlider
      bounds={bounds}
      value={value}
      onChange={(next) => {
        seen.push(next);
        setValue(next);
      }}
      ariaLabel="r"
    />
  );
}

const YIELD = { min: 0, max: 12, step: 0.1 };
const GARDEN = { min: 0, max: 5000, step: 50 };

const setup = (bounds: RangeBounds, start: Range = [null, null]) => {
  const seen: Range[] = [];
  render(<Host bounds={bounds} start={start} seen={seen} />);
  return {
    seen,
    lo: screen.getByRole('textbox', { name: 'r minimum value' }),
    hi: screen.getByRole('textbox', { name: 'r maximum value' }),
  };
};

const type = (box: HTMLElement, keys: string[]) => {
  for (const text of keys) {
    fireEvent.change(box, { target: { value: text } });
    expect(box).toHaveValue(text);
  }
};

describe('<RangeSlider> number cells', () => {
  it('read spaced thousands, key by key', () => {
    const { seen, lo, hi } = setup(GARDEN);
    type(hi, ['2', '2 ', '2 0', '2 00', '2 000']);
    expect(seen.at(-1)).toEqual([null, 2000]);
    expect(lo).toHaveValue('');
  });

  it('read a decimal comma, key by key', () => {
    const { seen, lo } = setup(YIELD);
    type(lo, ['5', '5,', '5,5']);
    expect(seen).toEqual([[5, null], [5.5, null]]);
  });

  it('leave text that is not a number alone, and a clear is no bound', () => {
    const { seen, lo } = setup(GARDEN, [100, null]);
    type(lo, ['abc', '-', '']);
    expect(seen).toEqual([[null, null]]);
    fireEvent.blur(lo);
    expect(lo).toHaveValue('');
  });

  it('read a side at the axis bound as no bound, while the typed text stays', () => {
    const { seen, lo } = setup(YIELD, [null, 8]);
    type(lo, ['0', '0,', '0,5']);
    expect(seen).toEqual([[null, 8], [null, 8], [0.5, 8]]);
  });

  it('hold a number past the axis at it only when the box is left', () => {
    const { seen, lo } = setup(GARDEN);
    type(lo, ['8', '80', '800', '8000']);
    expect(seen.at(-1)).toEqual([800, null]);
    fireEvent.blur(lo);
    expect(seen.at(-1)).toEqual([5000, null]);
    expect(lo).toHaveValue('5000');
  });

  it('hold a number under the axis at it once left, the bound read as no bound and the pair swapped', () => {
    const { seen, lo, hi } = setup(GARDEN, [1000, null]);
    type(hi, ['-', '-5']);
    expect(seen).toEqual([]);
    fireEvent.blur(hi);
    expect(seen).toEqual([[null, 1000]]);
    expect([lo, hi].map((b) => (b as HTMLInputElement).value)).toEqual(['', '1000']);
  });

  it('swap min > max when the box is left, not per key', () => {
    const { seen, hi } = setup(GARDEN, [1000, null]);
    type(hi, ['3', '30', '300']);
    expect(seen.at(-1)).toEqual([1000, 300]);
    fireEvent.blur(hi);
    expect(seen.at(-1)).toEqual([300, 1000]);
  });
});
