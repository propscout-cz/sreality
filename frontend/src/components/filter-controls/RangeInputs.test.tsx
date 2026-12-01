/* RangeInputs — paired min/max number boxes, each the one DecimalField.
 *
 * Behaviour pinned here:
 *   - an empty box emits null on that side, keeping the other side stable
 *   - a decimal comma and spaced thousands read; other text is left alone
 *   - `integer` truncates fractional values
 *   - a value under `min` is never emitted while typing, and settles at it on blur
 */

import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { RangeInputs } from './RangeInputs';

const LABELS = { ariaLabelMin: 'min', ariaLabelMax: 'max' };

describe('<RangeInputs>', () => {
  it('renders the current min and max values', () => {
    render(<RangeInputs minValue={1000} maxValue={5000} onChange={vi.fn()} ariaLabelMin="price min" ariaLabelMax="price max" />);
    expect(screen.getByLabelText('price min')).toHaveValue('1000');
    expect(screen.getByLabelText('price max')).toHaveValue('5000');
  });

  it('emits null on the cleared side and preserves the other', () => {
    const onChange = vi.fn();
    render(<RangeInputs minValue={1000} maxValue={5000} onChange={onChange} {...LABELS} />);
    fireEvent.change(screen.getByLabelText('min'), { target: { value: '' } });
    expect(onChange).toHaveBeenCalledWith(null, 5000);
  });

  it('reads a decimal comma and spaced thousands', () => {
    const onChange = vi.fn();
    render(<RangeInputs minValue={null} maxValue={null} onChange={onChange} {...LABELS} />);
    fireEvent.change(screen.getByLabelText('max'), { target: { value: '52,5' } });
    expect(onChange).toHaveBeenLastCalledWith(null, 52.5);
    fireEvent.change(screen.getByLabelText('min'), { target: { value: '20 000' } });
    expect(onChange).toHaveBeenLastCalledWith(20_000, null);
  });

  it('truncates to integers when `integer`', () => {
    const onChange = vi.fn();
    render(<RangeInputs minValue={null} maxValue={null} integer onChange={onChange} {...LABELS} />);
    fireEvent.change(screen.getByLabelText('min'), { target: { value: '40,9' } });
    expect(onChange).toHaveBeenLastCalledWith(40, null);
  });

  it('leaves text that is not a number alone, emitting nothing', () => {
    const onChange = vi.fn();
    render(<RangeInputs minValue={100} maxValue={null} onChange={onChange} {...LABELS} />);
    const min = screen.getByLabelText('min');
    for (const text of ['abc', '-', '1,2,3']) {
      fireEvent.change(min, { target: { value: text } });
      expect(min).toHaveValue(text);
    }
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.blur(min);
    expect(min).toHaveValue('100');
  });

  /* Typed key by key into a host that keeps both sides, as Browse does. */
  it('types under a floor without emitting, and holds it at the floor once left', () => {
    const seen: Array<[number | null, number | null]> = [];
    function Host() {
      const [[lo, hi], set] = useState<[number | null, number | null]>([null, null]);
      return (
        <RangeInputs
          minValue={lo}
          maxValue={hi}
          min={0}
          onChange={(a, b) => {
            seen.push([a, b]);
            set([a, b]);
          }}
          {...LABELS}
        />
      );
    }
    render(<Host />);
    const max = screen.getByLabelText('max');
    for (const text of ['-', '-5']) fireEvent.change(max, { target: { value: text } });
    expect(max).toHaveValue('-5');
    expect(seen).toEqual([]);
    fireEvent.blur(max);
    expect(max).toHaveValue('0');
    expect(seen).toEqual([[null, 0]]);
  });
});
