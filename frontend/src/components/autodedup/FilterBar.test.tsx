/* THE ONE AGREEMENT SWITCH (Rozhodnutí, Soudce ×2) is a pick-one, so it is the ONE
 * joined bar (operator ruling 2026-10-27, system.md § Option groups), drawn through
 * Segmented: "Neshody" first with its count, the chosen segment filled copper. */
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';

import { AgreementSwitch, FilterNumber } from './FilterBar';

describe('<AgreementSwitch>', () => {
  it('is one named joined bar, Neshody first, the chosen segment filled copper', () => {
    render(<AgreementSwitch label="Engine" facet={{ disagrees: 4, agrees: 9 }} value="" onChange={() => {}} />);
    const bar = screen.getByRole('group', { name: 'Engine' });
    expect(bar.firstElementChild).toHaveClass('inline-flex', 'border', 'bg-[var(--color-paper-2)]');
    expect(within(bar).getAllByRole('button').map((b) => b.textContent)).toEqual(['Neshody (4)', 'Vše', 'Souhlasí (9)']);
    const all = within(bar).getByRole('button', { name: 'Vše' });
    expect(all).toHaveAttribute('aria-pressed', 'true');
    expect(all).toHaveClass('bg-[var(--color-copper)]', 'text-[var(--color-on-copper)]');
    for (const b of within(bar).getAllByRole('button')) expect(b).not.toHaveClass('border');
  });

  it('sets the agreement clicked, Vše being the empty value', () => {
    const onChange = vi.fn();
    render(<AgreementSwitch label="Engine" facet={undefined} value="disagrees" onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: 'Vše' }));
    expect(onChange).toHaveBeenCalledWith('');
    fireEvent.click(screen.getByRole('button', { name: 'Souhlasí' }));
    expect(onChange).toHaveBeenCalledWith('agrees');
  });
});

/* The bar's number box is the one DecimalField over the URL's text: "0,45" once
 * reached the URL as is and filtered nothing. */
describe('<FilterNumber>', () => {
  it('writes what it reads, key by key, a decimal comma as a point and a cleared box as no filter', () => {
    const urls: string[] = [];
    function Host({ decimal }: { decimal?: boolean }) {
      const [v, setV] = useState('');
      return <FilterNumber label="Skóre ≥" decimal={decimal} value={v} onChange={(next) => { urls.push(next); setV(next); }} />;
    }
    const { unmount } = render(<Host decimal />);
    const score = screen.getByRole('textbox', { name: 'Skóre ≥' });
    for (const value of ['0', '0,', '0,4', '0,45', '']) fireEvent.change(score, { target: { value } });
    expect(urls).toEqual(['0', '0.4', '0.45', '']);
    unmount();

    urls.length = 0;
    render(<Host />);
    const size = screen.getByRole('textbox', { name: 'Skóre ≥' });
    for (const value of ['1', '12', '12,5']) fireEvent.change(size, { target: { value } });
    expect(size).toHaveAttribute('inputmode', 'numeric');
    expect(urls).toEqual(['1', '12']);
  });
});
