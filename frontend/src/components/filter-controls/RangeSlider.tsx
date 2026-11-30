/* RangeSlider — dual-thumb slider stacked over a pair of number inputs.
 *
 * Extracted from the original Browse `RangeFilter` in Filters.tsx so
 * both the Browse sidebar and the registry-driven <FilterForm> render
 * the same widget for bounded numeric ranges (price, area, estate
 * area, usable area, garden area).
 *
 * Conventions inherited from the Browse implementation:
 *   - Value is a [lo, hi] tuple of nullable numbers; null on either
 *     side means "unbounded on that end".
 *   - The slider always shows thumbs at the current value clamped to
 *     bounds; the paired inputs show the actual numeric value (null
 *     renders as empty).
 *   - Dragging the lo thumb above the hi value clamps; the same for
 *     hi below lo. A typed number is held inside the bounds, and
 *     min > max swapped, when the box is left (never per key).
 *   - A side at the very edge of bounds, dragged or typed, is
 *     reported as `null` (an explicit "no lower / upper bound").
 *   - `unit` is rendered next to the inputs in a quieter style.
 */

import { DecimalField } from '@/components/controls';

export interface RangeBounds {
  min: number;
  max: number;
  step: number;
}

type Range = [number | null, number | null];

export function RangeSlider({
  bounds,
  value,
  onChange,
  unit,
  ariaLabel,
}: {
  bounds: RangeBounds;
  value: Range;
  onChange: (next: Range) => void;
  unit?: string;
  ariaLabel?: string;
}) {
  const lo = value[0] ?? bounds.min;
  const hi = value[1] ?? bounds.max;
  const span = bounds.max - bounds.min;

  const setLo = (n: number) => {
    const clamped = Math.max(bounds.min, Math.min(n, hi));
    onChange([clamped === bounds.min ? null : clamped, value[1]]);
  };
  const setHi = (n: number) => {
    const clamped = Math.min(bounds.max, Math.max(n, lo));
    onChange([value[0], clamped === bounds.max ? null : clamped]);
  };

  const axis =([a, b]: Range): Range => [a === bounds.min ? null : a, b === bounds.max ? null : b];
  const baseAria = ariaLabel ?? 'range';
  const cell = (side: 0 | 1) => {
    const pair = (v: number | null): Range => (side === 0 ? [v, value[1]] : [value[0], v]);
    const commit = (v: number | null) => {
      const [a, b] = pair(v);
      const next = axis(a != null && b != null && a > b ? [b, a] : [a, b]);
      if (next[0] !== value[0] || next[1] !== value[1]) onChange(next);
    };
    return (
      <DecimalField
        cell
        label={`${baseAria} ${side === 0 ? 'minimum' : 'maximum'} value`}
        value={value[side]}
        placeholder={String(side === 0 ? bounds.min : bounds.max)}
        min={bounds.min}
        max={bounds.max}
        onChange={(v) => onChange(axis(pair(v)))}
        onCommit={commit}
      />
    );
  };

  return (
    <div>
      <div className="relative h-6">
        <div className="absolute inset-x-0 top-1/2 h-0.5 -translate-y-1/2 bg-[var(--color-rule-strong)] rounded-full" />
        <div
          className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-[var(--color-copper)] rounded-full"
          style={{
            left:  `${((lo - bounds.min) / span) * 100}%`,
            right: `${100 - ((hi - bounds.min) / span) * 100}%`,
          }}
        />
        <input
          type="range"
          min={bounds.min}
          max={bounds.max}
          step={bounds.step}
          value={lo}
          onChange={(e) => setLo(Number(e.target.value))}
          className="range-slider"
          aria-label={`${baseAria} minimum`}
        />
        <input
          type="range"
          min={bounds.min}
          max={bounds.max}
          step={bounds.step}
          value={hi}
          onChange={(e) => setHi(Number(e.target.value))}
          className="range-slider"
          style={{ zIndex: 1 }}
          aria-label={`${baseAria} maximum`}
        />
      </div>
      <div className="mt-3 flex items-center gap-2">
        {cell(0)}
        <span className="text-[var(--color-ink-3)] text-sm">—</span>
        {cell(1)}
        {unit ? (
          <span className="text-[var(--color-ink-3)] text-xs ml-1 tracking-wide">{unit}</span>
        ) : null}
      </div>
    </div>
  );
}
