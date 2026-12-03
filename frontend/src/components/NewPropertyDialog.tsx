/* The "Nová nemovitost" dialog body — its own chunk (components/NewPropertyProvider
 * opens it). One field, "Odkaz na inzerát", one primary, "Přidat", under them a
 * drop zone for a PDF (spec #2491: dropped or picked, it starts at once), and the
 * flow's one line of progress (lib/useNewPropertyFlow): Hledám inzerát → Stahuji
 * stránku → Zakládám nemovitost (a file: Nahrávám soubor → Čtu soubor → …), or one
 * refusal sentence, or the inline failure block. The phone's Odkaz tab renders the
 * same progress line under its own field.
 *
 * The third way in (#2722): "Přidat tip" swaps the body for the tip form
 * (components/TipForm), for a property that has no ad yet. Opened with
 * `prefill.tip`, the dialog shows that tip's form straight away, to edit or
 * delete it. The link and the PDF stay admins-only (ruling 2); any other
 * signed-in user gets the tip form alone (operator ruling 2026-12-02).
 *
 * Opened from a shared board, the dialog acts through that board's share, so the
 * card lands on the board the operator was looking at. Closing cancels the poll;
 * only the card write itself (a second at most) holds the dialog open. */

import { useCallback, useId, useRef, useState } from 'react';

import Dialog, { DialogClose } from '@/components/Dialog';
import ErrorBanner from '@/components/ErrorBanner';
import {
  DropHint,
  PickFile,
  useFileDrop,
  useStrayFileDropGuard,
} from '@/components/listing-detail/NoteAttachments';
import { FileIcon } from '@/components/icons';
import Spinner from '@/components/Spinner';
import TipForm from '@/components/TipForm';
import type { NewPropertyPrefill } from '@/components/NewPropertyProvider';
import { ActingAs } from '@/lib/acting';
import { ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { firstUrl } from '@/lib/pastedLink';
import { STEP_LABEL, isBusy, useNewPropertyFlow, type NewPropertyStep } from '@/lib/useNewPropertyFlow';

/* The file picker's filter: the server reads PDFs only. */
export const PDF_ACCEPT = 'application/pdf,.pdf';

export default function NewPropertyDialog({
  prefill,
  onClose,
}: {
  prefill: NewPropertyPrefill;
  onClose: () => void;
}) {
  return (
    <ActingAs share={prefill.acting ?? null}>
      <NewPropertyModal prefill={prefill} onClose={onClose} />
    </ActingAs>
  );
}

function NewPropertyModal({ prefill, onClose }: { prefill: NewPropertyPrefill; onClose: () => void }) {
  const titleId = useId();
  const fieldId = useId();
  const fieldRef = useRef<HTMLInputElement>(null);
  const submitRef = useRef<HTMLButtonElement>(null);
  const [text, setText] = useState(prefill.url ?? '');
  /* The file the last drop or pick named, shown in the zone while its run lasts. */
  const [fileName, setFileName] = useState<string | null>(null);
  /* The third way in: a tip, a property with no ad yet (#2722). Editing one opens straight on it,
     and it is a non-admin's only way in. */
  const { isAdmin } = useAuth();
  const [tipChosen, setTipMode] = useState(prefill.tip != null);
  const tipMode = tipChosen || !isAdmin;
  const [tipBusy, setTipBusy] = useState(false);
  const flow = useNewPropertyFlow({ stay: prefill.stay === true, onDone: onClose });
  const busy = isBusy(flow.step);
  const adding = flow.step.kind === 'adding' || tipBusy;

  const requestClose = useCallback(() => {
    if (!adding) onClose();
  }, [adding, onClose]);

  const submit = () => {
    if (!text.trim() || busy) return;
    setFileName(null);
    void flow.start(text);
  };

  const addFiles = (files: File[]) => {
    if (busy) return;
    setFileName(files.length === 1 ? files[0].name : null);
    void flow.startFile(files);
  };
  const drop = useFileDrop(addFiles);
  useStrayFileDropGuard();

  if (tipMode) {
    return (
      <Dialog open onClose={requestClose} labelledBy={titleId} className="w-full max-w-lg">
        <header className="flex items-baseline justify-between gap-4 px-6 pt-5 pb-3">
          <h2
            id={titleId}
            className="text-[1.35rem] leading-tight"
            style={{ fontFamily: 'var(--font-display)', fontWeight: 600 }}
          >
            {prefill.tip != null ? 'Tip' : 'Nová nemovitost · tip'}
          </h2>
          <DialogClose onClick={requestClose} disabled={adding} label="Zavřít" className="-mr-1" />
        </header>
        <div className="px-6 pb-6 text-sm">
          {prefill.tip == null && (
            <p className="mb-3 text-[0.75rem] leading-relaxed text-[var(--color-ink-3)]">
              Nemovitost, která ještě nemá inzerát. Uvidíte ji jen vy a ti, s nimiž sdílíte pipeline; do Procházení,
              mapy ani statistik se nedostane.
              {isAdmin && (
                <>
                  {' '}
                  <button
                    type="button"
                    onClick={() => setTipMode(false)}
                    disabled={adding}
                    className="text-[var(--color-copper)] hover:underline underline-offset-2"
                  >
                    Zpět na odkaz nebo PDF
                  </button>
                </>
              )}
            </p>
          )}
          <TipForm tipId={prefill.tip} stay={prefill.stay === true} onDone={onClose} onBusy={setTipBusy} />
        </div>
      </Dialog>
    );
  }

  /* A different link: the old link's or file's progress no longer applies. */
  const editLink = (next: string) => {
    setText(next);
    setFileName(null);
    if (flow.step.kind !== 'idle') flow.cancel();
  };

  return (
    <Dialog
      open
      onClose={requestClose}
      labelledBy={titleId}
      initialFocus={prefill.url ? submitRef : fieldRef}
      className="w-full max-w-lg"
    >
      <header className="flex items-baseline justify-between gap-4 px-6 pt-5 pb-3">
        <h2
          id={titleId}
          className="text-[1.35rem] leading-tight"
          style={{ fontFamily: 'var(--font-display)', fontWeight: 600 }}
        >
          Nová nemovitost
        </h2>
        <DialogClose onClick={requestClose} disabled={adding} label="Zavřít" className="-mr-1" />
      </header>

      <div className="relative px-6 pb-6 text-sm" {...drop.handlers}>
        {drop.over && <DropHint label="Pusťte PDF — přidáme ho jako inzerát" />}
        <label
          htmlFor={fieldId}
          className="block text-[0.7rem] tracking-[0.18em] uppercase text-[var(--color-ink-3)]"
        >
          Odkaz na inzerát
        </label>
        <div className="mt-2 flex items-stretch gap-2">
          <input
            id={fieldId}
            ref={fieldRef}
            type="url"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            value={text}
            onChange={(e) => editLink(e.target.value)}
            onPaste={(e) => {
              /* A share-sheet message pastes as its link alone; the server still reads whatever is sent. */
              const pasted = e.clipboardData.getData('text');
              const url = firstUrl(pasted);
              if (url && url !== pasted.trim()) {
                e.preventDefault();
                editLink(url);
              }
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                submit();
              }
            }}
            disabled={adding}
            placeholder="https://…"
            className="flex-1 min-w-0 px-3 py-2 rounded-[var(--radius-sm)] bg-[var(--color-inset)] border border-[var(--color-rule)] text-[var(--color-ink)] placeholder:text-[var(--color-ink-4)] disabled:opacity-60"
          />
          <button
            ref={submitRef}
            type="button"
            onClick={submit}
            disabled={!text.trim() || busy}
            className="shrink-0 px-4 py-2 rounded-[var(--radius-sm)] border border-[var(--color-copper)] bg-[var(--color-copper)] text-[var(--color-on-copper)] hover:bg-[var(--color-copper-2)] hover:border-[var(--color-copper-2)] transition-colors disabled:bg-[var(--color-rule-strong)] disabled:border-[var(--color-rule-strong)] disabled:text-[var(--color-ink-4)] disabled:cursor-not-allowed"
          >
            Přidat
          </button>
        </div>
        {/* An empty slot that receives a file: dashed, one step inset (system.md § Depth). */}
        <div
          data-testid="pdf-drop-zone"
          className="mt-2 flex items-center gap-2 rounded-[var(--radius-sm)] border border-dashed border-[var(--color-rule-strong)] bg-[var(--color-inset)] px-3 py-2.5"
        >
          <FileIcon className="h-4 w-4 shrink-0 text-[var(--color-ink-3)]" />
          {fileName ? (
            <span className="min-w-0 flex-1 truncate text-[var(--color-ink)]" title={fileName}>
              {fileName}
            </span>
          ) : (
            <span className="min-w-0 flex-1 text-[var(--color-ink-3)]">…nebo přetáhněte PDF</span>
          )}
          <PickFile
            accept={PDF_ACCEPT}
            onFiles={addFiles}
            label="PDF s inzerátem"
            disabled={busy}
            className="shrink-0 text-[0.8rem] text-[var(--color-copper)] hover:underline underline-offset-2 disabled:text-[var(--color-ink-4)] disabled:no-underline disabled:cursor-not-allowed"
          >
            Vybrat soubor
          </PickFile>
        </div>
        <NewPropertyProgress step={flow.step} className="mt-3" />
        <p className="mt-4 text-[0.75rem] leading-relaxed text-[var(--color-ink-3)]">
          Inzerát, který máme, přidáme do pipeline hned. Nový nejdřív stáhneme z portálu nebo přečteme z PDF —
          obvykle do minuty.
        </p>
        {/* The third way in (#2722): no ad yet, only what a broker said. */}
        <button
          type="button"
          onClick={() => {
            if (flow.step.kind !== 'idle') flow.cancel();
            setTipMode(true);
          }}
          disabled={busy}
          className="mt-3 text-[0.8rem] text-[var(--color-copper)] hover:underline underline-offset-2 disabled:text-[var(--color-ink-4)] disabled:no-underline"
        >
          Inzerát ještě není? Přidat tip
        </button>
      </div>
    </Dialog>
  );
}

/* The flow's one line: progress, a refusal sentence, or the failure block. */
export function NewPropertyProgress({ step, className = '' }: { step: NewPropertyStep; className?: string }) {
  if (step.kind === 'idle') return null;
  if (step.kind === 'refused') {
    return (
      <p role="alert" className={`${className} text-[var(--color-brick)]`}>
        {step.message}
      </p>
    );
  }
  if (step.kind === 'error') return <ErrorBlock error={step.error} className={className} />;
  return (
    <p role="status" className={`${className} flex items-center gap-2 text-[var(--color-ink-2)]`}>
      <Spinner size={12} />
      <span>{STEP_LABEL[step.kind]}</span>
    </p>
  );
}

function errorHeadline(error: Error): string {
  if (!(error instanceof ApiError)) return 'Inzerát se nepodařilo přidat.';
  if (error.kind === 'network') return 'Chyba sítě — zkontrolujte připojení.';
  if (error.kind === 'timeout') return 'Server neodpověděl včas.';
  if (error.status === 401) return 'Přihlášení vypršelo — přihlaste se znovu.';
  if (error.status === 403) return 'Přidávat inzeráty mohou zatím jen správci.';
  return `Požadavek selhal (HTTP ${error.status}).`;
}

function ErrorBlock({ error, className }: { error: Error; className: string }) {
  const headline = errorHeadline(error);
  return (
    <div className={className}>
      <ErrorBanner flush title={headline} message={error.message === headline ? '' : error.message} />
    </div>
  );
}
