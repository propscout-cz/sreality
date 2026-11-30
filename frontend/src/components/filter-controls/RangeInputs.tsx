/* RangeInputs — paired min/max number boxes for an open-ended range (price,
 * area, estate, usable, population). Either side can be null; each edit emits
 * both bounds, the other side as it stands. */

import { DecimalField } from '@/components/controls';

export function RangeInputs({
  minValue,
  maxValue,
  minPlaceholder = 'min',
  maxPlaceholder = 'max',
  integer,
  min,
  onChange,
  ariaLabelMin,
  ariaLabelMax,
}: {
  minValue: number | null;
  maxValue: number | null;
  minPlaceholder?: string;
  maxPlaceholder?: string;
  integer?: boolean;
  min?: number;
  onChange: (lo: number | null, hi: number | null) => void;
  ariaLabelMin: string;
  ariaLabelMax: string;
}) {
  return (
    <div className="grid grid-cols-2 gap-2">
      <DecimalField
        cell
        label={ariaLabelMin}
        value={minValue}
        placeholder={minPlaceholder}
        integer={integer}
        min={min}
        onChange={(v) => onChange(v, maxValue)}
      />
      <DecimalField
        cell
        label={ariaLabelMax}
        value={maxValue}
        placeholder={maxPlaceholder}
        integer={integer}
        min={min}
        onChange={(v) => onChange(minValue, v)}
      />
    </div>
  );
}
