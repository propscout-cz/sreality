/* CollapsibleGroup's accessible name.
 *
 * The copper "there are filters set under here" dot used to carry
 * aria-label="has active filters" on a bare <span> INSIDE the accordion
 * trigger, so the button announced "Essentials has active filters" — the
 * state was folded into the name and `getByRole('button', {name})` stopped
 * matching the band as soon as a filter was set. The dot is decorative now;
 * the state rides on aria-describedby instead. */

import { useState, type ComponentProps } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { CollapsibleGroup, DecimalField, Segmented, SegmentedBar, TextBox } from './controls';

describe('<CollapsibleGroup>', () => {
  it('is named by its band title alone, with or without active filters', () => {
    const { rerender } = render(
      <CollapsibleGroup title="Essentials">
        <p>panel</p>
      </CollapsibleGroup>,
    );
    expect(screen.getByRole('button', { name: 'Essentials' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );

    rerender(
      <CollapsibleGroup title="Essentials" active>
        <p>panel</p>
      </CollapsibleGroup>,
    );
    const trigger = screen.getByRole('button', { name: 'Essentials' });
    expect(trigger).toHaveAccessibleName('Essentials');
    // Nothing is lost: the state is still announced, as a description.
    expect(trigger).toHaveAccessibleDescription('has active filters');
  });
});

/* THE pick-one control (operator ruling 2026-10-27): one joined track, the chosen
 * segment filled copper. Every pick-one group in the app draws it, so its modes
 * are pinned here once. */
describe('<SegmentedBar>', () => {
  const STATUS = [
    { value: 'any', label: 'Vše' },
    { value: 'active', label: 'Aktivní' },
    { value: 'inactive', label: 'Neaktivní' },
  ];
  const CHOSEN = ['bg-[var(--color-copper)]', 'text-[var(--color-on-copper)]'];
  const seg = (name: string) => screen.getByRole('button', { name });

  /* The Browse sidebar's Status bar and the amenity rows, byte for byte; a fill
   * segment's padding is 4px (its label is centred in an equal column, so the
   * padding only says when the label runs out of room) and a label with no room
   * left ends in an ellipsis inside its own segment. */
  it('keeps the fill and compact bars exactly as their callers drew them', () => {
    const { rerender } = render(<SegmentedBar fill label="Stav" options={STATUS} value="any" onChange={() => {}} />);
    const track = screen.getByRole('group', { name: 'Stav' });
    expect(track).toHaveAttribute('class',
      'grid w-full gap-0.5 rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-paper-2)] p-0.5');
    expect(track).toHaveStyle({ gridTemplateColumns: 'repeat(3, minmax(0, 1fr))' });
    expect(seg('Vše')).toHaveAttribute('class',
      'px-1 py-1 text-xs min-w-0 overflow-hidden text-ellipsis whitespace-nowrap rounded-[var(--radius-xs)] transition-colors bg-[var(--color-copper)] text-[var(--color-on-copper)]');
    expect(seg('Aktivní')).toHaveAttribute('class',
      'px-1 py-1 text-xs min-w-0 overflow-hidden text-ellipsis whitespace-nowrap rounded-[var(--radius-xs)] transition-colors text-[var(--color-ink-3)] hover:text-[var(--color-ink-2)]');
    expect(seg('Vše')).toHaveAttribute('aria-pressed', 'true');
    expect(seg('Aktivní')).toHaveAttribute('aria-pressed', 'false');

    rerender(<SegmentedBar label="Stav" options={STATUS} value="any" onChange={() => {}} />);
    expect(screen.getByRole('group', { name: 'Stav' })).toHaveClass('inline-grid');
    expect(seg('Vše')).toHaveClass('px-2.5', 'py-0.5', 'text-[0.7rem]');
    expect(seg('Vše')).not.toHaveClass('text-ellipsis');
  });

  /* "Listing for" in the sidebar at its 240px floor: four 47px columns, and
   * "Pronájem" once ran out of its segment into "Prodej" and past the track. */
  it('keeps a long fill label inside its own segment, its name whole', () => {
    const deals = [
      { value: 'prodej', label: 'Prodej' },
      { value: 'pronajem', label: 'Pronájem' },
      { value: 'drazba', label: 'Dražba' },
      { value: 'podil', label: 'Podíl' },
    ];
    render(<SegmentedBar fill label="Listing for" options={deals} value="pronajem" onChange={() => {}} />);
    expect(screen.getByRole('group', { name: 'Listing for' })).toHaveStyle({ gridTemplateColumns: 'repeat(4, minmax(0, 1fr))' });
    for (const b of screen.getAllByRole('button')) {
      for (const c of ['min-w-0', 'overflow-hidden', 'text-ellipsis', 'whitespace-nowrap', 'px-1']) expect(b).toHaveClass(c);
      expect(b).not.toHaveClass('px-2');
    }
    expect(seg('Pronájem')).toHaveAccessibleName('Pronájem');
  });

  /* ChartBuilder's Hodnota / Zobrazení: "Hodnota: Cena", not a bare "Cena". */
  it('names a segment by its ariaLabel where it has one', () => {
    const opts = [{ value: 'a', label: 'Cena', ariaLabel: 'Hodnota: Cena' }, { value: 'b', label: 'Plocha' }];
    render(<SegmentedBar hug label="Hodnota" options={opts} value="a" onChange={() => {}} />);
    expect(seg('Hodnota: Cena')).toHaveTextContent('Cena');
    expect(seg('Hodnota: Cena')).toHaveAttribute('aria-pressed', 'true');
    expect(seg('Plocha')).not.toHaveAttribute('aria-label');
  });

  /* The account menu: a bar inside role=menu draws menuitemradio segments. */
  it('draws menuitemradio segments, checked for pressed, where asked', () => {
    const onChange = vi.fn();
    render(
      <div role="menu">
        <SegmentedBar fill segmentRole="menuitemradio" label="Light or dark" options={STATUS} value="any" onChange={onChange} />
      </div>,
    );
    expect(screen.getByRole('group', { name: 'Light or dark' })).toHaveClass('grid', 'bg-[var(--color-paper-2)]');
    expect(screen.queryAllByRole('button')).toHaveLength(0);
    const vse = screen.getByRole('menuitemradio', { name: 'Vše' });
    expect(vse).toHaveAttribute('aria-checked', 'true');
    expect(vse).not.toHaveAttribute('aria-pressed');
    expect(vse).toHaveClass(...CHOSEN);
    expect(screen.getByRole('menuitemradio', { name: 'Aktivní' })).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Aktivní' }));
    expect(onChange).toHaveBeenLastCalledWith('active');
  });

  it('sets the value clicked, the lit one included', () => {
    const onChange = vi.fn();
    render(<SegmentedBar options={STATUS} value="any" onChange={onChange} />);
    fireEvent.click(seg('Aktivní'));
    fireEvent.click(seg('Vše'));
    expect(onChange.mock.calls).toEqual([['active'], ['any']]);
  });

  /* Brokers' and Outreach's Vše, the Valuo editor's "neuvedeno". */
  it('takes null as a real option', () => {
    const onChange = vi.fn();
    const opts = [{ value: null, label: 'Vše' }, { value: 'prodej', label: 'Prodej' }];
    const { rerender } = render(<SegmentedBar options={opts} value={'prodej' as string | null} onChange={onChange} />);
    fireEvent.click(seg('Vše'));
    expect(onChange).toHaveBeenLastCalledWith(null);
    rerender(<SegmentedBar options={opts} value={null} onChange={onChange} />);
    expect(seg('Vše')).toHaveAttribute('aria-pressed', 'true');
    expect(seg('Prodej')).toHaveAttribute('aria-pressed', 'false');
  });

  /* "Listing for" has no Vše (ruling 2026-10-20): no deal lights nothing, and the lit deal releases. */
  it('in deselectable mode lights nothing for none and releases the lit segment', () => {
    const onChange = vi.fn();
    const deals = [{ value: 'pronajem', label: 'Pronájem' }, { value: 'prodej', label: 'Prodej' }];
    const { rerender } = render(
      <SegmentedBar deselectable options={deals} value={null as string | null} onChange={onChange} />,
    );
    for (const b of screen.getAllByRole('button')) expect(b).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(seg('Prodej'));
    expect(onChange).toHaveBeenLastCalledWith('prodej');
    rerender(<SegmentedBar deselectable options={deals} value={'prodej' as string | null} onChange={onChange} />);
    expect(seg('Prodej')).toHaveClass(...CHOSEN);
    fireEvent.click(seg('Prodej'));
    expect(onChange).toHaveBeenLastCalledWith(null);
    fireEvent.click(seg('Pronájem'));
    expect(onChange).toHaveBeenLastCalledWith('pronajem');
  });

  it('refuses deselectable where none is not a value', () => {
    // @ts-expect-error — a bar whose values exclude null cannot release to null
    render(<SegmentedBar deselectable options={STATUS} value="any" onChange={() => {}} />);
    expect(seg('Vše')).toBeInTheDocument();
  });

  it('disables one option with its reason, or the whole control', () => {
    const onChange = vi.fn();
    const opts = [
      { value: 'table', label: 'Tabulka' },
      { value: 'box', label: 'Krabice', disabled: true, title: 'Jen pro jednu hodnotu' },
    ];
    const { rerender } = render(<SegmentedBar options={opts} value="table" onChange={onChange} />);
    expect(seg('Krabice')).toBeDisabled();
    expect(seg('Krabice')).toHaveAttribute('title', 'Jen pro jednu hodnotu');
    expect(seg('Krabice')).toHaveClass('opacity-50', 'cursor-not-allowed');
    expect(seg('Krabice')).not.toHaveClass('hover:text-[var(--color-ink-2)]');
    expect(seg('Tabulka')).toBeEnabled();
    fireEvent.click(seg('Krabice'));
    expect(onChange).not.toHaveBeenCalled();

    rerender(<SegmentedBar disabled options={opts} value="table" onChange={onChange} />);
    for (const b of screen.getAllByRole('button')) expect(b).toBeDisabled();
    expect(seg('Tabulka')).toHaveClass(...CHOSEN, 'opacity-50');
  });

  it('draws a glyph before the label, outside the name', () => {
    const opts = [{ value: 'sm', label: 'Malé', glyph: <svg data-testid="glyph" aria-hidden /> }];
    render(<SegmentedBar options={opts} value="sm" onChange={() => {}} />);
    expect(seg('Malé')).toHaveAccessibleName('Malé');
    expect(seg('Malé').firstChild).toBe(screen.getByTestId('glyph'));
    expect(seg('Malé')).toHaveClass('inline-flex', 'items-center', 'gap-1.5');
  });

  /* The Valuo editor: the form box is the TRACK, so the bar reads as one box. */
  it('puts the form box and the aria on the track', () => {
    const { rerender } = render(
      <SegmentedBar label="Novostavba" options={STATUS} value="any" onChange={() => {}} box="absent"
        aria={{ 'aria-invalid': true, 'aria-describedby': 'why' }} />,
    );
    const track = screen.getByRole('group', { name: 'Novostavba' });
    expect(track).toHaveClass('h-[2.125rem]', 'border-dashed', 'aria-[invalid=true]:border-[var(--color-brick)]');
    expect(track).toHaveAttribute('aria-invalid', 'true');
    expect(track).toHaveAttribute('aria-describedby', 'why');
    for (const b of screen.getAllByRole('button')) expect(b).not.toHaveClass('h-[2.125rem]');
    rerender(<SegmentedBar label="Novostavba" options={STATUS} value="any" onChange={() => {}} box="present" />);
    expect(screen.getByRole('group', { name: 'Novostavba' })).not.toHaveClass('border-dashed');
  });

  /* Long labels (emails, counts) each keep their width; the group is a scroller
   * that keeps 4px for the focus ring and gives it back, as the tab strip does,
   * so it stays the root its callers lay out, and the track inside it is drawn. */
  it('in hug mode sizes each segment to its label and scrolls sideways', () => {
    render(<SegmentedBar hug label="Fronta" options={STATUS} value="any" onChange={() => {}} />);
    const group = screen.getByRole('group', { name: 'Fronta' });
    expect(group).toHaveClass('overflow-x-auto', 'p-1', '-m-1', 'min-w-0', 'pointer-events-none');
    const track = group.firstElementChild as HTMLElement;
    expect(track).toHaveClass('inline-flex', 'pointer-events-auto', 'border-[var(--color-rule)]');
    expect(track).not.toHaveClass('grid');
    expect(track).not.toHaveClass('inline-grid');
    expect(track.style.gridTemplateColumns).toBe('');
    for (const b of screen.getAllByRole('button')) {
      expect(b.parentElement).toBe(track);
      expect(b).toHaveClass('shrink-0', 'px-2', 'py-1', 'text-xs');
      expect(b).not.toHaveClass('text-ellipsis');
    }
    expect(seg('Vše')).toHaveClass(...CHOSEN);
  });

  it('in hug mode puts the form box on the track and the aria on the group', () => {
    render(
      <SegmentedBar hug label="Druh" options={STATUS} value="any" onChange={() => {}} box="absent"
        aria={{ 'aria-invalid': true }} />,
    );
    const group = screen.getByRole('group', { name: 'Druh' });
    expect(group).toHaveAttribute('aria-invalid', 'true');
    expect(group.firstElementChild).toHaveClass('h-[2.125rem]', 'border-dashed', '[[aria-invalid=true]>&]:border-[var(--color-brick)]');
  });

  /* The phone's own screens: colour there only ever means a stage. The inset
   * well is ~1.05:1 on paper, so the chosen segment also wears the phone chip's
   * pressed ink-2 hairline (chips.ts), inset: a ring, no border, no width moved. */
  it('in the phone tone marks the chosen segment ink on the inset well, never copper', () => {
    render(<SegmentedBar tone="phone" label="Řadit" options={STATUS} value="any" onChange={() => {}} />);
    const track = screen.getByRole('group', { name: 'Řadit' });
    expect(seg('Vše')).toHaveClass('bg-[var(--color-inset)]', 'text-[var(--color-ink)]', 'ring-1', 'ring-inset', 'ring-[var(--color-ink-2)]');
    for (const c of ['border', 'font-medium']) expect(seg('Vše')).not.toHaveClass(c);
    expect(seg('Aktivní')).toHaveClass('text-[var(--color-ink-2)]');
    expect(seg('Aktivní')).not.toHaveClass('ring-1');
    expect(track).toHaveClass('h-8', 'border-[var(--color-rule-strong)]');
    expect(track.outerHTML).not.toContain('copper');
    for (const b of screen.getAllByRole('button')) expect(b).toHaveClass('text-[13px]');
  });
});

/* Segmented is the joined bar (ruling 2026-10-27): its callers (Pipeline Stav,
 * Brokers, the Valuo editor, …) became one bar at once; `variant` is a no-op. */
describe('<Segmented>', () => {
  const OPTIONS = [{ value: 'a', label: 'A' }, { value: 'b', label: 'B' }];

  it('draws the one hugging bar, the chosen segment filled copper whatever the variant', () => {
    const { rerender } = render(<Segmented label="Stav" options={OPTIONS} value="a" onChange={() => {}} />);
    const soft = screen.getByRole('button', { name: 'A' }).className;
    expect(screen.getByRole('group', { name: 'Stav' }).firstElementChild).toHaveClass('inline-flex', 'border-[var(--color-rule)]');
    expect(screen.getByRole('button', { name: 'A' })).toHaveClass('bg-[var(--color-copper)]', 'text-[var(--color-on-copper)]');
    expect(screen.getByRole('button', { name: 'B' })).toHaveAttribute('aria-pressed', 'false');
    rerender(<Segmented label="Stav" options={OPTIONS} value="a" onChange={() => {}} variant="solid" />);
    expect(screen.getByRole('button', { name: 'A' }).className).toBe(soft);
  });

  it('sets the value clicked, null included', () => {
    const onChange = vi.fn();
    render(<Segmented options={[{ value: null, label: 'Vše' }, ...OPTIONS]} value="a" onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: 'Vše' }));
    fireEvent.click(screen.getByRole('button', { name: 'A' }));
    expect(onChange.mock.calls).toEqual([[null], ['a']]);
  });
});

/* The one typed-number input (every filter box, RunPanel's estimate inputs, the Valuo editor, the map's knobs). */
describe('<DecimalField>', () => {
  const type = (text: string, props: Partial<ComponentProps<typeof DecimalField>> = {}) => {
    const onChange = vi.fn();
    const { unmount } = render(
      <DecimalField label="Plocha" value={40} onChange={onChange} suffix="m²" {...props} />,
    );
    fireEvent.change(screen.getByRole('textbox', { name: 'Plocha' }), { target: { value: text } });
    unmount();
    return onChange.mock.calls;
  };

  it('reads a comma or a point as the decimal mark, any space as a thousands gap, an empty box as null', () => {
    expect(type(' 52,5 ')).toEqual([[52.5]]);
    expect(type('52.5')).toEqual([[52.5]]);
    expect(type('20 000')).toEqual([[20_000]]);
    expect(type('1 250,5')).toEqual([[1250.5]]);
    expect(type('')).toEqual([[null]]);
  });

  it('ignores text that is not a number, the value it already holds, and every edit when read-only', () => {
    expect(type('52 m')).toEqual([]);
    expect(type('-')).toEqual([]);
    expect(type('1e3')).toEqual([]);
    expect(type('0x10')).toEqual([]);
    expect(type('40,0')).toEqual([]);
    expect(type('52', { readOnly: true })).toEqual([]);
  });

  it('in integer mode emits a whole number, never a cut fraction', () => {
    expect(type('-2', { integer: true })).toEqual([[-2]]);
    expect(type('2,0', { integer: true })).toEqual([[2]]);
    expect(type('2,5', { integer: true })).toEqual([]);
  });

  it('reads a point before each three digits as thousands, any other point as the decimal mark', () => {
    expect(type('20.000')).toEqual([[20_000]]);
    expect(type('20.000.000')).toEqual([[20_000_000]]);
    expect(type('-1.234,5')).toEqual([[-1234.5]]);
    expect(type('7.5')).toEqual([[7.5]]);
    expect(type('0.125')).toEqual([[0.125]]);
    expect(type('20.0000')).toEqual([[20]]);
    expect(type('1.2.3')).toEqual([]);
  });

  function Held({ init, spy, onSubmit, ...box }: { init: number | null; spy?: (n: number | null) => void; onSubmit?: () => void } & Partial<Parameters<typeof DecimalField>[0]>) {
    const [v, setV] = useState(init);
    return (
      <form onSubmit={(e) => { e.preventDefault(); onSubmit?.(); }}>
        <DecimalField label="Plocha" value={v} onChange={(n) => { spy?.(n); setV(n); }} {...box} />
        <button type="submit">Save</button>
        <button type="button" onClick={() => setV(null)}>clear</button>
      </form>
    );
  }

  it.each([['1e3', false], ['1.2.3', false], ['12 m', false], ['2,7', true]] as const)(
    'gives the old value back for %j, whatever its readable start, and refuses the next submit once', async (text, integer) => {
      const user = userEvent.setup();
      const [onSubmit, spy] = [vi.fn(), vi.fn()];
      render(<Held init={50} integer={integer} spy={spy} onSubmit={onSubmit} />);
      const box = screen.getByRole<HTMLInputElement>('textbox', { name: 'Plocha' });
      await user.clear(box);
      await user.type(box, `${text}{Enter}`);
      expect(box).toHaveValue('50');
      expect(spy).toHaveBeenLastCalledWith(50);
      expect(box.validationMessage).toBe(`“${text}” is not a ${integer ? 'whole ' : ''}number, so the old value is back.`);
      expect(onSubmit).not.toHaveBeenCalled();
      await user.clear(box);
      await user.type(box, text);
      await user.click(screen.getByRole('button', { name: 'Save' }));
      expect(box).toHaveValue('50');
      expect(onSubmit).not.toHaveBeenCalled();
      await user.type(box, '{Enter}');
      expect(onSubmit).toHaveBeenCalledTimes(1);
    });

  it('follows Back while it is being typed in, and leaving it brings nothing back', () => {
    const spy = vi.fn();
    render(<Held init={null} spy={spy} />);
    const box = screen.getByRole('textbox', { name: 'Plocha' });
    fireEvent.change(box, { target: { value: '20000' } });
    fireEvent.click(screen.getByRole('button', { name: 'clear' }));
    fireEvent(window, new PopStateEvent('popstate'));
    expect(box).toHaveValue('');
    fireEvent.blur(box);
    expect(spy.mock.calls).toEqual([[20_000]]);
  });

  it('emits nothing outside [min, max] while typing', () => {
    expect(type('5000', { min: 10_000 })).toEqual([]);
    expect(type('120', { max: 100 })).toEqual([]);
    expect(type('10 000', { min: 10_000 })).toEqual([[10_000]]);
    expect(type('', { min: 10_000 })).toEqual([[null]]);
  });

  /* Typed key by key into a host that keeps the value: the box once showed
   * String(value), so "52," lost its comma and the next key gave 525. */
  it('keeps an unfinished number as typed, key by key', () => {
    const seen: Array<number | null> = [];
    function Host() {
      const [v, setV] = useState<number | null>(null);
      const onChange = (n: number | null) => {
        seen.push(n);
        setV(n);
      };
      return <DecimalField label="Plocha" value={v} onChange={onChange} />;
    }
    render(<Host />);
    const box = screen.getByRole('textbox', { name: 'Plocha' });
    for (const text of ['5', '52', '52,', '52,5', '-', '-1', '50.', '50.0', '20 00', '20 000']) {
      fireEvent.change(box, { target: { value: text } });
      expect(box).toHaveValue(text);
    }
    expect(seen).toEqual([5, 52, 52.5, -1, 50, 2000, 20_000]);
  });

  /* A host that rewrites what it is handed (a floor, a bound read as "none")
   * never rewrites the text under the typist; the box shows it once left. */
  it('keeps the typed text while the value changes outside, and shows the value once left', () => {
    const { rerender } = render(<DecimalField label="Plocha" value={52.5} onChange={() => {}} />);
    const box = screen.getByRole('textbox', { name: 'Plocha' });
    expect(box).toHaveValue('52,5');
    fireEvent.change(box, { target: { value: '52 m' } });
    rerender(<DecimalField label="Plocha" value={60} onChange={() => {}} />);
    expect(box).toHaveValue('52 m');
    fireEvent.blur(box);
    expect(box).toHaveValue('60');
    rerender(<DecimalField label="Plocha" value={70.25} onChange={() => {}} />);
    expect(box).toHaveValue('70,25');
  });

  it('settles a number outside [min, max] at its bound on blur, and a finished one goes to onCommit when given', () => {
    const blur = (text: string, range: { min?: number; max?: number }, commit = false) => {
      const onChange = vi.fn();
      const onCommit = vi.fn();
      const { unmount } = render(
        <DecimalField label="Počet" value={null} onChange={onChange} onCommit={commit ? onCommit : undefined} {...range} />,
      );
      const box = screen.getByRole('textbox', { name: 'Počet' });
      fireEvent.change(box, { target: { value: text } });
      fireEvent.blur(box);
      unmount();
      return [onChange.mock.calls, onCommit.mock.calls];
    };
    expect(blur('5000', { min: 10_000 })).toEqual([[[10_000]], []]);
    expect(blur('5000', { min: 10_000 }, true)).toEqual([[], [[10_000]]]);
    expect(blur('25', { max: 12 }, true)).toEqual([[], [[12]]]);
    expect(blur('7,5', {}, true)).toEqual([[[7.5]], [[7.5]]]);
    expect(blur('x', {}, true)).toEqual([[], [[null]]]);
  });

  /* Enter in a form once submitted the last number a key passed on the way (the 2 of 25 under a max of 12). */
  it('settles on Enter before a form submits, and the blur after it commits nothing twice', async () => {
    const submitted: Array<number | null> = [];
    const onCommit = vi.fn();
    function Host() {
      const [v, setV] = useState<number | null>(null);
      return (
        <>
          <form onSubmit={(e) => { e.preventDefault(); submitted.push(v); }}>
            <DecimalField label="Počet" value={v} onChange={setV} max={12} />
          </form>
          <DecimalField label="Plocha" value={null} onCommit={onCommit} />
        </>
      );
    }
    render(<Host />);
    const user = userEvent.setup();
    await user.type(screen.getByRole('textbox', { name: 'Počet' }), '25{Enter}');
    expect(submitted).toEqual([12]);
    expect(screen.getByRole('textbox', { name: 'Počet' })).toHaveValue('12');
    await user.type(screen.getByRole('textbox', { name: 'Plocha' }), '7,5{Enter}');
    await user.tab();
    expect(onCommit.mock.calls).toEqual([[7.5]]);
  });

  /* The filter forms' box (Browse, Brokers): the inset box, whole numbers on a numeric keypad. */
  it('emits no cut fraction when `integer`, and draws the inset box when `cell`', () => {
    const onChange = vi.fn();
    render(<DecimalField cell integer label="Cena" value={null} onChange={onChange} placeholder="Kč" />);
    const box = screen.getByRole('textbox', { name: 'Cena' });
    fireEvent.change(box, { target: { value: '1500,9' } });
    expect(onChange).not.toHaveBeenCalled();
    expect(box).toHaveAttribute('inputmode', 'numeric');
    expect(box).toHaveAttribute('placeholder', 'Kč');
    expect(box).toHaveClass('w-full', 'px-2', 'py-1.5');
  });

  /* A `className` replaces the inset box's classes. */
  it('shows a `cell` fraction with a comma, the typed text until left, and takes a caller look whole', () => {
    const { rerender } = render(<DecimalField cell label="Sleva" value={7.5} onChange={() => {}} />);
    const box = screen.getByRole('textbox', { name: 'Sleva' });
    expect(box).toHaveValue('7,5');
    expect(box).toHaveAttribute('inputmode', 'decimal');
    fireEvent.change(box, { target: { value: '7,25' } });
    expect(box).toHaveValue('7,25');
    fireEvent.blur(box);
    expect(box).toHaveValue('7,5');
    rerender(<DecimalField cell label="Sleva" value={2.25} placeholder={0.5} onChange={() => {}} className="w-16 px-1" />);
    expect(box).toHaveValue('2,25');
    expect(box).toHaveAttribute('placeholder', '0,5');
    expect(box).toHaveAttribute('class', 'w-16 px-1');
  });
});

/* The form box (the Valuo editor's controls) is opt-in: every other caller keeps
 * its classes byte for byte, pinned here; `box` adds one height, the dashed
 * absent state and the brick refusal, and puts DecimalField's unit inside. */
describe('the form box', () => {
  const RULE = 'rounded-[var(--radius-sm)] border border-[var(--color-rule)] text-[var(--color-ink)]';
  const INSET = 'w-full min-w-0 px-2 py-1.5 text-sm font-mono tabular-nums rounded-[var(--radius-sm)] bg-[var(--color-inset)] border border-[var(--color-rule)] text-[var(--color-ink)] placeholder:text-[var(--color-ink-4)]';

  it('leaves every control without one as it was', () => {
    render(
      <>
        <Segmented label="Druh" options={[{ value: 'a', label: 'A' }]} value="b" onChange={() => {}} />
        <DecimalField label="Nájem" value={1} onChange={() => {}} suffix="Kč" className="mt-1.5" />
        <DecimalField cell label="Cena" value={null} onChange={() => {}} />
      </>,
    );
    expect(screen.getByRole('group', { name: 'Druh' }).firstElementChild).toHaveAttribute('class',
      'inline-flex pointer-events-auto gap-0.5 rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-paper-2)] p-0.5');
    const rent = screen.getByRole('textbox', { name: 'Nájem' });
    expect(rent.parentElement).toHaveAttribute('class', 'flex items-stretch gap-2 min-w-0 mt-1.5');
    expect(rent).toHaveAttribute('class',
      `flex-1 min-w-0 px-3 py-2 text-sm font-mono tabular-nums ${RULE} placeholder:text-[var(--color-ink-4)] bg-[var(--color-inset)]`);
    expect(screen.getByText('Kč')).toHaveAttribute('class', 'self-center text-[0.78rem] tracking-wide text-[var(--color-ink-3)]');
    expect(screen.getByRole('textbox', { name: 'Cena' })).toHaveAttribute('class', INSET);
  });

  it('draws one 34 px box, dashed while absent, brick while refused, the unit inside', () => {
    const invalid = { 'aria-invalid': true } as const;
    render(
      <>
        <Segmented label="Novostavba" options={[{ value: 'a', label: 'A' }]} value="a" onChange={() => {}} box="absent" aria={invalid} />
        <DecimalField label="Plocha" value={50} onChange={() => {}} suffix="m²" box="present" />
        <TextBox label="Poloha" box="absent" defaultValue="" />
      </>,
    );
    const group = screen.getByRole('group', { name: 'Novostavba' });
    expect(group).toHaveAttribute('aria-invalid', 'true');
    expect(group.firstElementChild).toHaveClass('h-[2.125rem]', 'border-dashed', '[[aria-invalid=true]>&]:border-[var(--color-brick)]');
    const area = screen.getByRole('textbox', { name: 'Plocha' });
    expect(area).toHaveClass('h-[2.125rem]', 'pl-2', 'pr-8', 'py-1.5', 'aria-[invalid=true]:border-[var(--color-brick)]');
    expect(area).not.toHaveClass('px-3', 'py-2', 'border-dashed');
    expect(area.parentElement).toHaveClass('relative');
    expect(screen.getByText('m²')).toHaveClass('absolute', 'right-2', 'top-1/2', '-translate-y-1/2', 'pointer-events-none');
    expect(screen.getByRole('textbox', { name: 'Poloha' })).toHaveAttribute('class', `${INSET} h-[2.125rem] aria-[invalid=true]:border-[var(--color-brick)] border-dashed`);
  });
});
