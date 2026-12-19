/* The tip form: the third way into "Nová nemovitost" (spec #2491 W5, #2722).
 * A broker says a property is coming to market before any ad exists; the
 * operator writes down what they know and the property lands on the board as a
 * card. Only the type is required. The place and the broker are each a search
 * with free text allowed: a picked row also sends its register unit (place) or
 * its id (broker), typed text sends the text alone.
 *
 * The same form edits a tip (`tipId`): it reads the whole tip, saves every field
 * at once, and deletes the tip behind a two-step confirm. Deleting removes the
 * tip only; the card stays on the board, to be closed into a terminal stage
 * like any other deal (rule 22).
 *
 * In the dialog's own chunk, with lib/tips: nothing here is in the first visit. */

import { useEffect, useId, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';

import { DecimalField } from '@/components/controls';
import ErrorBanner from '@/components/ErrorBanner';
import Spinner from '@/components/Spinner';
import { SuggestPanel, usePlaceSuggest } from '@/components/filter-controls/LocationTypeahead';
import { actingKey, useActAs } from '@/lib/acting';
import { searchBrokersByName } from '@/lib/brokers';
import { CATEGORY_MAIN_LABELS } from '@/lib/enums';
import type { PlaceLevel, PlaceRow } from '@/lib/places';
import { ROUTES } from '@/lib/routes';
import { fetchTip, useTipWrites, type TipDeal, type TipFields } from '@/lib/tips';
import { pushToast } from '@/lib/toast';

const DEALS: ReadonlyArray<[TipDeal, string]> = [
  ['prodej', 'Prodej'],
  ['pronajem', 'Pronájem'],
];

const EMPTY: TipFields = {
  category_main: '',
  category_type: null,
  price_czk: null,
  broker_id: null,
  broker_name: null,
  place_text: null,
  place_level: null,
  place_code: null,
  note: null,
};

const text = (value: string): string | null => value.trim() || null;

const LABEL = 'block text-[0.7rem] tracking-[0.18em] uppercase text-[var(--color-ink-3)]';
const INPUT =
  'mt-1 w-full px-3 py-2 rounded-[var(--radius-sm)] bg-[var(--color-inset)] border border-[var(--color-rule)] text-[var(--color-ink)] placeholder:text-[var(--color-ink-4)] disabled:opacity-60';
const PRIMARY =
  'px-4 py-2 rounded-[var(--radius-sm)] border border-[var(--color-copper)] bg-[var(--color-copper)] text-[var(--color-on-copper)] hover:bg-[var(--color-copper-2)] hover:border-[var(--color-copper-2)] transition-colors disabled:bg-[var(--color-rule-strong)] disabled:border-[var(--color-rule-strong)] disabled:text-[var(--color-ink-4)] disabled:cursor-not-allowed';
const QUIET =
  'px-3 py-2 rounded-[var(--radius-sm)] border border-[var(--color-rule)] text-[var(--color-ink-2)] hover:border-[var(--color-rule-strong)] disabled:opacity-60';

export default function TipForm({
  tipId,
  stay,
  onDone,
  onBusy,
}: {
  /* Edit this tip; absent = a new one. */
  tipId?: number;
  /* Opened from the board: stay there. Else go to the board once the card is on it. */
  stay: boolean;
  onDone: () => void;
  /* The dialog holds itself open while a write is out. */
  onBusy?: (busy: boolean) => void;
}) {
  const actAs = useActAs();
  const tipQ = useQuery({
    queryKey: actingKey(actAs, ['tips', tipId]),
    queryFn: () => fetchTip(tipId as number, actAs).then((r) => r.data),
    enabled: tipId != null,
    /* The form writes back every field it shows, so it never starts from a cached read. */
    staleTime: 0,
    gcTime: 0,
  });
  if (tipId != null && !tipQ.data) {
    if (tipQ.error) {
      return <ErrorBanner flush title="Tip se nepodařilo načíst." message={tipQ.error.message} />;
    }
    return (
      <p role="status" className="flex items-center gap-2 text-[var(--color-ink-2)]">
        <Spinner size={12} />
        <span>Načítám tip…</span>
      </p>
    );
  }
  return <TipFormBody tipId={tipId} initial={tipQ.data ?? EMPTY} stay={stay} onDone={onDone} onBusy={onBusy} />;
}

function TipFormBody({
  tipId,
  initial,
  stay,
  onDone,
  onBusy,
}: {
  tipId?: number;
  initial: TipFields;
  stay: boolean;
  onDone: () => void;
  onBusy?: (busy: boolean) => void;
}) {
  const ids = { type: useId(), deal: useId(), broker: useId(), place: useId(), note: useId() };
  const navigate = useNavigate();
  const [fields, setFields] = useState<TipFields>(initial);
  const [error, setError] = useState<Error | null>(null);
  const priceLabel = fields.category_type === 'pronajem' ? 'Cena (Kč měsíčně)' : 'Cena (Kč)';
  const [confirmDelete, setConfirmDelete] = useState(false);
  const writes = useTipWrites({ onError: setError });
  const busy = writes.create.isPending || writes.update.isPending || writes.remove.isPending;
  const set = (patch: Partial<TipFields>) => setFields((f) => ({ ...f, ...patch }));

  useEffect(() => onBusy?.(busy), [busy, onBusy]);

  const finish = (message: string) => {
    onDone();
    pushToast('ok', message);
    if (!stay) navigate(ROUTES.pipeline.build());
  };

  const submit = async () => {
    if (!fields.category_main || busy) return;
    setError(null);
    /* The form's fields only: a tip read back also carries its id and stamps. */
    const sent = Object.fromEntries(
      Object.keys(EMPTY).map((k) => [k, fields[k as keyof TipFields]]),
    ) as unknown as TipFields;
    if (tipId == null) {
      const created = await writes.create.mutateAsync(sent);
      finish(created.data.card.added ? 'Přidáno do pipeline' : 'Tip uložen');
    } else {
      await writes.update.mutateAsync({ id: tipId, fields: sent });
      finish('Tip uložen');
    }
  };

  const remove = async () => {
    if (tipId == null || busy) return;
    setError(null);
    await writes.remove.mutateAsync(tipId);
    finish('Tip smazán, karta zůstala v pipeline');
  };

  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        void submit().catch(() => {});
      }}
    >
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label htmlFor={ids.type} className={LABEL}>
            Typ nemovitosti
          </label>
          <select
            id={ids.type}
            required
            value={fields.category_main}
            onChange={(e) => set({ category_main: e.target.value })}
            disabled={busy}
            className={INPUT}
          >
            <option value="">Vyberte…</option>
            {Object.entries(CATEGORY_MAIN_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={ids.deal} className={LABEL}>
            Prodej / pronájem
          </label>
          <select
            id={ids.deal}
            value={fields.category_type ?? ''}
            onChange={(e) => set({ category_type: (e.target.value || null) as TipDeal | null })}
            disabled={busy}
            className={INPUT}
          >
            <option value="">Nevím</option>
            {DEALS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>
      {/* The app's one typed-number box (components/controls); its label is its accessible name. */}
      <div>
        <p className={LABEL} aria-hidden>
          Cena
        </p>
        <DecimalField
          label={priceLabel}
          value={fields.price_czk}
          onChange={(price_czk) => set({ price_czk })}
          integer
          min={1}
          suffix={fields.category_type === 'pronajem' ? 'Kč/měs' : 'Kč'}
          disabled={busy}
          placeholder="např. 5 900 000"
          className="mt-1"
        />
      </div>
      <BrokerField
        id={ids.broker}
        name={fields.broker_name}
        disabled={busy}
        onChange={(broker_id, broker_name) => set({ broker_id, broker_name })}
      />
      <PlaceField
        id={ids.place}
        value={fields.place_text}
        disabled={busy}
        onChange={(place_text, place_level, place_code) => set({ place_text, place_level, place_code })}
      />
      <div>
        <label htmlFor={ids.note} className={LABEL}>
          Poznámka
        </label>
        <textarea
          id={ids.note}
          rows={3}
          value={fields.note ?? ''}
          onChange={(e) => set({ note: e.target.value || null })}
          disabled={busy}
          className={INPUT}
        />
      </div>
      {error && <ErrorBanner flush title="Tip se nepodařilo uložit." message={error.message} />}
      <div className="flex items-center gap-2 pt-1">
        <button type="submit" disabled={!fields.category_main || busy} className={PRIMARY}>
          {tipId == null ? 'Přidat tip' : 'Uložit'}
        </button>
        {busy && <Spinner size={12} />}
        {tipId != null && !confirmDelete && (
          <button type="button" onClick={() => setConfirmDelete(true)} disabled={busy} className={`ml-auto ${QUIET}`}>
            Smazat tip
          </button>
        )}
      </div>
      {confirmDelete && (
        <div className="flex items-center gap-2 border-t border-[var(--color-rule-soft)] pt-3 text-[0.8rem]">
          <span className="mr-auto text-[var(--color-ink-3)]">Smazat tip? Karta v pipeline zůstane.</span>
          <button
            type="button"
            onClick={() => void remove().catch(() => {})}
            disabled={busy}
            className="rounded-[var(--radius-sm)] border border-[var(--color-brick)] px-2 py-0.5 text-[var(--color-brick)] hover:bg-[var(--color-brick)]/10"
          >
            Smazat
          </button>
          <button type="button" onClick={() => setConfirmDelete(false)} className={QUIET}>
            Zrušit
          </button>
        </div>
      )}
    </form>
  );
}

/* A typed name, or a broker picked from the search (its id rides along). */
function BrokerField({
  id,
  name,
  disabled,
  onChange,
}: {
  id: string;
  name: string | null;
  disabled: boolean;
  onChange: (brokerId: number | null, brokerName: string | null) => void;
}) {
  const [typed, setTyped] = useState(name ?? '');
  const [term, setTerm] = useState('');
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setTerm(typed.trim()), 200);
    return () => clearTimeout(t);
  }, [typed]);
  const searchQ = useQuery({
    queryKey: ['brokers', 'search', term],
    queryFn: () => searchBrokersByName(term, 8),
    enabled: open && term.length >= 2,
    staleTime: 60_000,
    retry: false,
  });
  const matches = open ? searchQ.data ?? [] : [];
  return (
    <div className="relative">
      <div>
        <label htmlFor={id} className={LABEL}>
          Makléř
        </label>
        <input
          id={id}
          autoComplete="off"
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value);
            setOpen(true);
            onChange(null, text(e.target.value));
          }}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          disabled={disabled}
          placeholder="Hledat makléře, nebo napsat jméno"
          className={INPUT}
        />
      </div>
      {matches.length > 0 && (
        <ul
          role="listbox"
          aria-label="Nalezení makléři"
          className="absolute z-20 mt-1 w-full max-h-60 overflow-y-auto rounded-[var(--radius-md)] bg-[var(--color-paper-3)] border border-[var(--color-rule-strong)] py-1"
        >
          {matches.map((b) => (
            <li key={b.broker_id}>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  const picked = b.display_name ?? 'Makléř';
                  setTyped(picked);
                  setOpen(false);
                  onChange(b.broker_id, picked);
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-[var(--color-copper-soft)]"
              >
                <span className="block text-sm text-[var(--color-ink)] truncate">{b.display_name ?? 'Makléř'}</span>
                {b.firm_name && (
                  <span className="block text-[0.7rem] text-[var(--color-ink-3)] truncate">{b.firm_name}</span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/* What the operator typed, or a place picked from the search (its register unit rides along). */
function PlaceField({
  id,
  value,
  disabled,
  onChange,
}: {
  id: string;
  value: string | null;
  disabled: boolean;
  onChange: (text: string | null, level: PlaceLevel | null, code: number | null) => void;
}) {
  const suggest = usePlaceSuggest();
  const [typed, setTyped] = useState(value ?? '');
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const pick = (row: PlaceRow) => {
    const picked = [row.name, row.context].filter(Boolean).join(', ');
    setTyped(picked);
    setOpen(false);
    suggest.reset();
    onChange(picked, row.level, row.id);
  };
  return (
    <div
      ref={box}
      className="relative"
      onBlur={(e) => {
        if (!box.current?.contains(e.relatedTarget as Node | null)) setOpen(false);
      }}
    >
      <div>
        <label htmlFor={id} className={LABEL}>
          Místo
        </label>
        <input
          id={id}
          autoComplete="off"
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value);
            suggest.setQuery(e.target.value);
            setOpen(true);
            onChange(text(e.target.value), null, null);
          }}
          disabled={disabled}
          placeholder="Obec, část obce, ulice… nebo vlastní text"
          className={INPUT}
        />
      </div>
      {open && (
        <SuggestPanel
          isLoading={suggest.isLoading}
          tooShort={suggest.tooShort}
          matches={suggest.matches}
          onPick={pick}
        />
      )}
    </div>
  );
}
