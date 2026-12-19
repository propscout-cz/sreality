import type { AriaAttributes, ChangeEvent, InputHTMLAttributes, ReactNode } from 'react';
import { useEffect, useId, useRef, useState } from 'react';

export type TriValue = 'any' | 'yes' | 'no';

/* -------------------------------------------------------------------------- */
/* CollapsibleGroup — the top tier of the filter panel: an expand/collapse    */
/* band that holds several ControlGroups. The header is a full-width button    */
/* (WAI-ARIA accordion: aria-expanded + aria-controls on the trigger). Reads   */
/* as the dominant landmark via the rule-strong divider, the chevron, and the  */
/* wide-tracked display heading — a tier clearly above the ControlGroup titles */
/* nested inside it. `active` surfaces a copper dot while collapsed so folding  */
/* a band never hides a filter the operator has set.                           */
/* -------------------------------------------------------------------------- */

export function CollapsibleGroup({
  title,
  children,
  defaultOpen = false,
  active = false,
}: {
  title: string;
  children: ReactNode;
  defaultOpen?: boolean;
  active?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const panelId = useId();
  const activeHintId = useId();
  const showActive = active && !open;
  return (
    <section className="border-t border-[var(--color-rule-strong)] first:border-t-0">
      <h3 className="m-0">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-controls={panelId}
          aria-describedby={showActive ? activeHintId : undefined}
          className="group flex w-full items-center gap-2.5 pt-5 pb-4 text-left"
        >
          <span
            className="text-[1.125rem] leading-tight tracking-[-0.005em] font-semibold text-[var(--color-ink)]"
            style={{ fontFamily: 'var(--font-display)' }}
          >
            {title}
          </span>
          {showActive && (
            <span
              aria-hidden="true"
              className="h-1.5 w-1.5 rounded-full bg-[var(--color-copper)]"
            />
          )}
          <svg
            viewBox="0 0 16 16"
            width="14"
            height="14"
            fill="none"
            aria-hidden="true"
            className={[
              'ml-auto shrink-0 text-[var(--color-ink-4)] transition-[transform,color] duration-200',
              'group-hover:text-[var(--color-ink-2)]',
              open ? 'rotate-180' : '',
            ].join(' ')}
          >
            <path
              d="M4 6l4 4 4-4"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </button>
      </h3>
      {/* The dot's meaning, kept OUT of the trigger: text inside the button
        * joins its accessible name, and "Essentials has active filters" is a
        * state, not a name. */}
      {showActive && (
        <span id={activeHintId} className="sr-only">
          has active filters
        </span>
      )}
      {open && (
        <div id={panelId} className="pb-6 space-y-6">
          {children}
        </div>
      )}
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* ControlGroup — a titled group of sections (mid tier). A plain div with      */
/* role="group" + aria-labelledby, NOT a fieldset: a fieldset's padding-top    */
/* lands below its legend, so the title hugged the divider with an oversized   */
/* gap beneath it. The heading sits one notch quieter than a CollapsibleGroup  */
/* band (ink-2, smaller) and clearly above the small-caps Section labels.      */
/* `bordered` (default true) draws the rule-strong divider for standalone use; */
/* inside a band, pass bordered={false} so the band owns the separation and    */
/* groups stack on whitespace alone.                                           */
/* -------------------------------------------------------------------------- */

export function ControlGroup({
  title,
  children,
  className = '',
  bordered = true,
  layout = 'stack',
}: {
  title: string;
  children: ReactNode;
  className?: string;
  bordered?: boolean;
  /* 'stack' (default) lays the rows out one-per-line. 'grid' flows them
   * into an auto-fitting multi-column grid: each row gets a min width of
   * 11rem and the browser packs as many columns as the group's width
   * allows. Because the sidebar is operator-resizable, widening it
   * directly turns a tall single column of rows into a short 2–3 column
   * block — no viewport breakpoints, the layout tracks the actual
   * container width. Only pass 'grid' for groups whose rows are all
   * compact (range inputs / selects / tri-state toggles); pill grids and
   * full-width widgets stay 'stack'. */
  layout?: 'stack' | 'grid';
}) {
  const headingId = useId();
  return (
    <div
      role="group"
      aria-labelledby={headingId}
      className={[
        bordered
          ? 'pt-7 border-t border-[var(--color-rule-strong)] first:border-t-0 first:pt-0'
          : '',
        className,
      ]
        .filter(Boolean)
        .join(' ')}
    >
      <p
        id={headingId}
        className="mb-4 text-[0.78rem] tracking-[0.05em] uppercase text-[var(--color-ink-2)] font-semibold"
        style={{ fontFamily: 'var(--font-display)' }}
      >
        {title}
      </p>
      <div
        className={
          layout === 'grid'
            ? 'grid gap-x-4 gap-y-5 [grid-template-columns:repeat(auto-fit,minmax(11rem,1fr))]'
            : 'space-y-5'
        }
      >
        {children}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Section + Label scaffolding                                                */
/* Labels are deliberately quieter than ControlGroup titles: smaller, wider   */
/* tracking, ink-tertiary. They mark fields inside a group, never groups.    */
/* -------------------------------------------------------------------------- */

/* Field — the ONE caption-over-control(s) primitive.
 *
 * Six copies of this existed (Section here, plus a local `Field` in Brokers,
 * Outreach, Datasets, Settings and DefinitionEditor). Three of them wrapped
 * their children in a bare <label>. For a single <input> that is correct HTML;
 * for a GROUP of pills it is two defects at once: the first pill inherits the
 * whole row's text as its accessible name (and the rest get no association at
 * all), and a click on the caption ACTIVATES that first pill — clicking the
 * word "Nabídka" silently selected "Prodej". Tests had grown textContent
 * workarounds to route around it.
 *
 * `as="group"` is the DEFAULT and the safe form: role="group" +
 * aria-labelledby. A group name is ancestor context — it never replaces or
 * pollutes a child's name, a group of one is legal, and the element has no
 * activation behaviour, so a mis-classified site degrades to "no click-to-
 * focus", never to a false relationship. `as="control"` is the plain <label>
 * wrap, for exactly one labelable child (input / textarea / select / button).
 *
 * `help` renders under the caption and is announced via aria-describedby on
 * the group form. */
// eslint-disable-next-line no-restricted-syntax -- THE Field; the ban exists so a seventh local copy cannot appear
export function Field({
  label,
  help,
  aside,
  as = 'group',
  className = '',
  children,
}: {
  label: string;
  help?: string;
  /* A tag after the caption (the group form only): beside it, never part of the name. */
  aside?: ReactNode;
  as?: 'group' | 'control';
  className?: string;
  children: ReactNode;
}) {
  const captionId = useId();
  const helpId = useId();
  const caption = <Label id={captionId}>{label}</Label>;
  const helpEl = help ? (
    <p id={helpId} className="mt-0.5 text-[0.7rem] text-[var(--color-ink-4)]">
      {help}
    </p>
  ) : null;

  if (as === 'control') {
    // Help sits OUTSIDE the <label>: everything inside a label joins the
    // control's accessible name, and "System prompt one sentence — …" is not a
    // name. The wrap itself is sanctioned: exactly one labelable child.
    return (
      <div className={className}>
        <label className="block">
          {caption}
          <div className="mt-2">{children}</div>
        </label>
        {helpEl}
      </div>
    );
  }
  return (
    <div
      role="group"
      aria-labelledby={captionId}
      aria-describedby={help ? helpId : undefined}
      className={className}
    >
      {aside ? <div className="flex flex-wrap items-center gap-x-2">{caption}{aside}</div> : caption}
      {helpEl}
      <div className="mt-2">{children}</div>
    </div>
  );
}

/* Section is Field's original name in the Browse sidebar. Kept as an alias so
 * its 18 call sites stay untouched and pixel-stable; it now carries the group
 * role and name it always should have. */
export function Section({ label, children }: { label: string; children: ReactNode }) {
  return <Field label={label}>{children}</Field>;
}

export function Label({ children, id }: { children: ReactNode; id?: string }) {
  return (
    <p id={id} className="text-[0.62rem] tracking-[0.18em] uppercase text-[var(--color-ink-3)] font-medium">
      {children}
    </p>
  );
}

/* Segmented — a Field's pick-one: the joined bar (SegmentedBar `hug`), each
 * segment its label's width. Every pick-one group is that one bar (operator
 * ruling 2026-10-27), so `variant` is a no-op kept for its callers. A pick-one
 * of more than six options is a PickButton row instead, never this. */
export function Segmented<T extends string | number | null>({
  options,
  value,
  onChange,
  label,
  aria,
  box,
}: {
  options: ReadonlyArray<{ value: T; label: string }>;
  value: T;
  onChange: (v: T) => void;
  variant?: 'soft' | 'solid';
  /* Names the choice when no Field caption does. */
  label?: string;
  aria?: AriaAttributes;
  box?: FormBox;
}) {
  return <SegmentedBar hug options={options} value={value} onChange={onChange} label={label} aria={aria} box={box} />;
}

/* -------------------------------------------------------------------------- */
/* PickButton — the chip: pick-several rows, include / exclude chips, and a   */
/* pick-one of more than six options (a pick-one of six or fewer is the       */
/* joined SegmentedBar, system.md § Option groups). Two visual modes: 'soft'  */
/* (tinted copper on selected) is the default; 'solid' (filled copper, the    */
/* on-copper text) is louder, for the Disposition grid and MultiselectChips.  */
/* `negative` paints a pressed cell brick: an EXCLUDE pick, the same colour   */
/* an excluded location chip carries.                                         */
/* -------------------------------------------------------------------------- */

export function PickButton({
  on,
  onClick,
  children,
  variant = 'soft',
  negative = false,
  className = '',
  ariaLabel,
  title,
  disabled = false,
}: {
  on: boolean;
  onClick: () => void;
  children: ReactNode;
  variant?: 'soft' | 'solid';
  negative?: boolean;
  className?: string;
  ariaLabel?: string;
  title?: string;
  disabled?: boolean;
}) {
  const onClasses = negative
    ? variant === 'solid'
      ? 'bg-[var(--color-brick)] text-[var(--color-on-brick)] border-[var(--color-brick)]'
      : 'bg-[var(--color-brick-soft)] text-[var(--color-brick)] border-[var(--color-brick)]'
    : variant === 'solid'
      ? 'bg-[var(--color-copper)] text-[var(--color-on-copper)] border-[var(--color-copper)]'
      : 'bg-[var(--color-copper-soft)] text-[var(--color-copper)] border-[var(--color-copper)]';
  // Resting label is ink-2, not ink-3: ink-3 on paper-2 is 3.9:1 (below the
  // 4.5:1 AA floor for 12px text); ink-2 is 7.6:1. Hover keeps the border cue.
  const offClasses =
    'bg-[var(--color-paper-2)] text-[var(--color-ink-2)] border-[var(--color-rule)] hover:border-[var(--color-rule-strong)]';
  const disabledClasses =
    'bg-[var(--color-paper-2)] text-[var(--color-ink-3)] border-[var(--color-rule)] opacity-50 cursor-not-allowed';
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={on}
      aria-label={ariaLabel}
      title={title}
      className={[
        'px-2 py-1.5 text-xs rounded-[var(--radius-sm)] border transition-colors',
        disabled ? disabledClasses : on ? onClasses : offClasses,
        className,
      ].join(' ')}
    >
      {children}
    </button>
  );
}

/* -------------------------------------------------------------------------- */
/* Switch — pill on/off toggle. One implementation shared by every boolean    */
/* control in the app (region-priority toggles, the NEW DEDUP boolean         */
/* settings) instead of each screen redrawing its own pill.                   */
/* -------------------------------------------------------------------------- */

export function Switch({
  on,
  onChange,
  pending = false,
  disabled = false,
  ariaLabel,
}: {
  on: boolean;
  onChange: (next: boolean) => void;
  pending?: boolean;
  disabled?: boolean;
  ariaLabel?: string;
}) {
  return (
    <button
      type="button"
      onClick={() => onChange(!on)}
      aria-pressed={on}
      aria-label={ariaLabel}
      disabled={pending || disabled}
      className={[
        'inline-flex shrink-0 items-center justify-center w-9 h-5 rounded-full border transition-colors',
        on
          ? 'bg-[var(--color-sage-soft)] border-[var(--color-sage)]/60'
          : 'bg-[var(--color-paper-2)] border-[var(--color-rule)]',
        pending ? 'opacity-50 cursor-wait' : disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer',
      ].join(' ')}
    >
      <span
        className={[
          'w-3 h-3 rounded-full transition-transform',
          on ? 'translate-x-2 bg-[var(--color-sage)]' : '-translate-x-2 bg-[var(--color-ink-4)]',
        ].join(' ')}
        aria-hidden
      />
    </button>
  );
}

/* The form box: a form grid's controls (the Valuo editor) as ONE box, the inset text box's 34 px (a select draws 1 px
 * short of it, a pick 4 px), dashed while `absent` (nothing is sent: dashed = absent, system.md), brick while
 * aria-invalid. A control without `box` keeps its own size and every class it had. */
export type FormBox = 'present' | 'absent';
export const formBox = (box?: FormBox) =>
  box ? `h-[2.125rem] aria-[invalid=true]:border-[var(--color-brick)]${box === 'absent' ? ' border-dashed' : ''}` : '';

/* The filter forms' inset box: tabular monospace so values align down a column. */
const INSET = 'w-full min-w-0 px-2 py-1.5 text-sm font-mono tabular-nums rounded-[var(--radius-sm)] bg-[var(--color-inset)] border border-[var(--color-rule)] text-[var(--color-ink)] placeholder:text-[var(--color-ink-4)]';

/* A form box's text or date input: the inset box; `label` is its accessible name. */
export const TextBox = ({ label, box, ...input }: InputHTMLAttributes<HTMLInputElement> & { label: string; box: FormBox }) => (
  <input aria-label={label} {...input} className={`${INSET} ${formBox(box)}`} />
);

/* Typed text as a number: a comma or a point is the decimal mark, any space (a
 * no-break one too) groups thousands and so does a point before each three
 * digits (20.000), empty is null, anything else undefined. */
const readNumber = (text: string, integer?: boolean): number | null | undefined => {
  const typed = text.replace(/\s/g, '');
  if (typed === '') return null;
  const raw = (/^-?[1-9]\d{0,2}(\.\d{3})+(,\d*)?$/.test(typed) ? typed.replace(/\./g, '') : typed).replace(',', '.');
  if (!/^-?(\d+\.?\d*|\.\d+)$/.test(raw)) return undefined; // Number() alone reads 1e3 and 0x10
  const n = Number(raw);
  return integer && !Number.isInteger(n) ? undefined : n;
};

const showNumber = (n: number | null) => (n == null ? '' : String(n).replace('.', ','));

/* DecimalField — the one typed-number input. The text belongs to the user until
 * they leave the box: a key emits only text that reads as a number inside
 * [min, max] and differs from `value`, and nothing outside rewrites the box
 * meanwhile (rebuilding it from the value made 52,5, -10 and 20 000 untypeable,
 * and a floor applied per key turned the 2 of 20 000 into 10 000), Back or
 * Forward apart. On blur, or on Enter before it submits a form, the finished
 * value settles, a number outside the range at its bound, and goes to `onCommit`
 * when given, else to `onChange` if `value` does not hold it; the box then shows
 * `value`, a fraction as 7,5. Text that reads as no number settles at the value
 * held before it was typed, and the form's next submit is refused with that said. `cell` draws the bare input, the filter forms' box unless a `className`
 * replaces its classes; otherwise a wrapper takes `className` and an optional
 * unit, and `box` draws the form box with the unit inside. `label` is the
 * accessible name. */
export function DecimalField({
  label,
  value,
  onChange,
  onCommit,
  placeholder,
  suffix,
  readOnly,
  disabled,
  integer,
  min,
  max,
  cell,
  className = '',
  aria,
  box,
}: {
  label: string;
  value: number | null;
  onChange?: (v: number | null) => void;
  onCommit?: (v: number | null) => void;
  placeholder?: string | number;
  suffix?: string;
  readOnly?: boolean;
  disabled?: boolean;
  integer?: boolean;
  min?: number;
  max?: number;
  cell?: boolean;
  className?: string;
  aria?: AriaAttributes;
  box?: FormBox;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const clamp = (n: number) => Math.max(min ?? -Infinity, Math.min(max ?? Infinity, n));
  const held = useRef(value);
  const typing = draft !== null;
  useEffect(() => {
    if (!typing) return;
    const drop = () => setDraft(null);
    window.addEventListener('popstate', drop);
    return () => window.removeEventListener('popstate', drop);
  }, [typing]);
  const onType = (e: ChangeEvent<HTMLInputElement>) => {
    if (readOnly) return;
    if (!typing) held.current = value;
    e.target.setCustomValidity('');
    setDraft(e.target.value);
    const n = readNumber(e.target.value, integer);
    if (n !== undefined && (n === null || n === clamp(n)) && n !== value) onChange?.(n);
  };
  const settle = (input: HTMLInputElement) => {
    input.setCustomValidity('');
    if (draft === null) return;
    const n = readNumber(draft, integer);
    if (n === undefined) input.setCustomValidity(`“${draft}” is not a ${integer ? 'whole ' : ''}number, so the old value is back.`);
    const settled = n === undefined ? held.current : n === null ? null : clamp(n);
    setDraft(null);
    if (onCommit) onCommit(settled);
    else if (settled !== value) onChange?.(settled);
  };
  const input = (
    <input
      type="text"
      aria-label={label}
      {...aria}
      inputMode={integer ? 'numeric' : 'decimal'}
      readOnly={readOnly}
      disabled={disabled}
      value={draft ?? showNumber(value)}
      placeholder={typeof placeholder === 'number' ? showNumber(placeholder) : placeholder}
      onChange={onType}
      onBlur={(e) => settle(e.currentTarget)}
      onKeyDown={(e) => { if (e.key === 'Enter') settle(e.currentTarget); }}
      className={cell ? className || INSET : [
        `flex-1 min-w-0 ${box ? 'pl-2 pr-8 py-1.5' : 'px-3 py-2'} text-sm font-mono tabular-nums rounded-[var(--radius-sm)] border border-[var(--color-rule)] text-[var(--color-ink)] placeholder:text-[var(--color-ink-4)]`,
        readOnly
          ? 'bg-[var(--color-paper-2)] text-[var(--color-ink-2)] cursor-default'
          : 'bg-[var(--color-inset)]',
        formBox(box),
      ].join(' ').trim()}
    />
  );
  if (cell) return input;
  return (
    <div className={['flex items-stretch gap-2 min-w-0', className].join(' ') + (box ? ' relative' : '')}>
      {input}
      {suffix && (
        <span className={`${box ? 'absolute right-2 top-1/2 -translate-y-1/2 pointer-events-none ' : ''}self-center text-[0.78rem] tracking-wide text-[var(--color-ink-3)]`}>
          {suffix}
        </span>
      )}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* TriRow — any / yes / no segmented control on a single label row. Used     */
/* by Filters.tsx (and any future spec form) with structurally identical      */
/* string unions; the generic <T extends TriValue> keeps each caller's        */
/* narrower type intact at the boundary.                                      */
/* -------------------------------------------------------------------------- */

const TRI_OPTS: ReadonlyArray<{ value: TriValue; label: string }> = [
  { value: 'any', label: 'any' },
  { value: 'yes', label: 'yes' },
  { value: 'no',  label: 'no'  },
];

export function TriRow<T extends TriValue>({
  label,
  value,
  onChange,
}: {
  label: string;
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="text-sm text-[var(--color-ink-2)]">{label}</span>
      <SegmentedBar options={TRI_OPTS as ReadonlyArray<{ value: T; label: string }>} value={value} onChange={onChange} />
    </div>
  );
}

/* SegmentedBar — THE pick-one control (operator ruling 2026-10-27; system.md
 * § Option groups): one track of adjoining segments, the chosen one filled
 * copper. Width: `fill` stretches equal segments across the container at the
 * reading size; `hug` gives each segment its label's width at that size and
 * scrolls sideways when too long; neither is the compact amenity row (equal
 * segments, small type). `tone="phone"` is the phone screens' bar: chosen = ink
 * on the inset well inside the phone chip's ink-2 hairline, never colour.
 * `deselectable` (only where null is a value) lights nothing for none and
 * releases the lit segment to null; otherwise a click on the lit segment sets
 * it again. The root is always the named group, which
 * carries `aria`; `box` makes the track the form box. A `fill` segment too narrow
 * for its label (the filter sidebar dragged to its 240px floor) ends it in an
 * ellipsis inside its own box, its name kept whole. `segmentRole="menuitemradio"`
 * serves a bar inside a role=menu (the account menu), aria-checked for pressed. */
export interface SegmentOption<T> {
  value: T;
  label: string;
  /* An icon before the label (the caller's aria-hidden svg). */
  glyph?: ReactNode;
  /* Native hover box: what this option does here, or why it is off. */
  title?: string;
  disabled?: boolean;
  /* The segment's own name where its label leans on the caption ("Hodnota: Cena"). */
  ariaLabel?: string;
}

const BAR_TRACK = {
  desktop: 'gap-0.5 rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-paper-2)] p-0.5',
  phone: 'gap-0.5 rounded-[var(--radius-sm)] border border-[var(--color-rule-strong)] p-0.5',
};
/* hug: the group is the tab strip's scroller (Tabs.tsx), 4px of room for the
 * focus ring given back, so it takes no pointer; the track inside takes the
 * clicks and the swipes, and wears the box (the group carries aria-invalid). */
const BAR_SCROLLER =
  'pointer-events-none -m-1 flex min-w-0 overflow-x-auto p-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden';
const hugBox = (box: FormBox) =>
  `h-[2.125rem] [[aria-invalid=true]>&]:border-[var(--color-brick)]${box === 'absent' ? ' border-dashed' : ''}`;

export function SegmentedBar<T extends string | number | boolean | null>({
  options,
  value,
  onChange,
  label,
  fill = false,
  hug = false,
  tone = 'desktop',
  deselectable,
  disabled = false,
  aria,
  box,
  segmentRole,
}: {
  options: ReadonlyArray<SegmentOption<T>>;
  value: T;
  onChange: (v: T) => void;
  label?: string;
  fill?: boolean;
  hug?: boolean;
  tone?: 'desktop' | 'phone';
  deselectable?: null extends T ? boolean : never;
  disabled?: boolean;
  aria?: AriaAttributes;
  box?: FormBox;
  segmentRole?: 'menuitemradio';
}) {
  const phone = tone === 'phone';
  /* A fill segment's padding only bounds its centred label (the columns are
   * equal), so it is 4px: the label fits the sidebar's default width whole. */
  const size = phone
    ? 'px-3 text-[13px]'
    : fill
      ? 'px-1 py-1 text-xs'
      : hug
        ? 'px-2 py-1 text-xs'
        : 'px-2.5 py-0.5 text-[0.7rem]';
  const look = (on: boolean, off: boolean) => {
    if (phone) {
      /* The phone chip's pressed hairline (chips.ts), inset so no width moves:
       * the inset well alone is ~1.05:1 on paper. */
      if (on) return 'bg-[var(--color-inset)] text-[var(--color-ink)] ring-1 ring-inset ring-[var(--color-ink-2)]';
      return off ? 'text-[var(--color-ink-2)]' : 'text-[var(--color-ink-2)] active:bg-[var(--color-inset)]';
    }
    if (on) return 'bg-[var(--color-copper)] text-[var(--color-on-copper)]';
    return off ? 'text-[var(--color-ink-3)]' : 'text-[var(--color-ink-3)] hover:text-[var(--color-ink-2)]';
  };
  const track = [
    hug ? 'inline-flex pointer-events-auto' : fill ? 'grid w-full' : 'inline-grid',
    BAR_TRACK[tone],
    box ? (hug ? hugBox(box) : formBox(box)) : phone ? 'h-8' : '',
  ]
    .filter(Boolean)
    .join(' ');
  const segments = options.map((opt) => {
    const on = value === opt.value;
    const off = disabled || !!opt.disabled;
    return (
      <button
        key={String(opt.value)}
        type="button"
        disabled={off}
        title={opt.title}
        aria-label={opt.ariaLabel}
        onClick={() => onChange(on && deselectable ? (null as T) : opt.value)}
        className={[
          size,
          opt.glyph ? 'inline-flex items-center justify-center gap-1.5' : '',
          hug ? 'shrink-0' : '',
          fill ? 'min-w-0 overflow-hidden text-ellipsis' : '',
          'whitespace-nowrap rounded-[var(--radius-xs)] transition-colors',
          look(on, off),
          off ? 'cursor-not-allowed opacity-50' : '',
        ]
          .filter(Boolean)
          .join(' ')}
        {...(segmentRole ? { role: segmentRole, 'aria-checked': on } : { 'aria-pressed': on })}
      >
        {opt.glyph}
        {opt.label}
      </button>
    );
  });
  if (hug) {
    return (
      <div role="group" aria-label={label} {...aria} className={BAR_SCROLLER}>
        <div className={track}>{segments}</div>
      </div>
    );
  }
  return (
    <div
      role="group"
      aria-label={label}
      {...aria}
      className={track}
      style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))` }}
    >
      {segments}
    </div>
  );
}
