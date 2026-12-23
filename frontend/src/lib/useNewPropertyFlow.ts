/* The paste-a-link flow (docs/design/new-property-from-link.md §3.6): one pasted
 * text → the ad it names → that ad's property → its pipeline card. A dropped or
 * picked PDF (spec #2491) runs the same flow from its own first request.
 *
 * The server is authoritative: the text goes to POST /listings/ingest as-is (a
 * file to POST /listings/ingest/file) and the answer is one state. While the
 * worker fetches the page or reads the file (`queued`) or the maintenance lane
 * births the ad's property (`held` with no property yet) the flow re-reads
 * GET /listings/ingest/{source}/{native} every 2 s, with NO cap — a slow birth
 * keeps "Zakládám nemovitost" on screen instead of giving up. A transient
 * failure of one re-read is retried on the same beat; any other error ends the
 * flow inline. Then the card is added through the one card hook (rule 22), under
 * whatever <ActingAs> surrounds the caller.
 *
 * `stay` (the Pipeline board): a toast with "Otevřít" and the page stays; every
 * other surface navigates to the property. A new start, cancel() or unmount
 * aborts the poll; the server keeps what it queued. */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { ingestListing, ingestState, isTransientApiError } from '@/lib/api';
import { ATTACHMENT_MAX_BYTES } from '@/lib/attachments';
import { ingestFile } from '@/lib/documents';
import { ROUTES } from '@/lib/routes';
import { dismissToast, pushToast } from '@/lib/toast';
import type { IngestState } from '@/lib/types';
import { usePipelineCard } from '@/lib/usePipelineCard';

export const INGEST_POLL_MS = 2_000;

export type NewPropertyStep =
  | { kind: 'idle' }
  | { kind: 'looking' }
  | { kind: 'uploading' }
  | { kind: 'fetching' }
  | { kind: 'reading' }
  | { kind: 'attaching' }
  | { kind: 'adding' }
  | { kind: 'refused'; message: string }
  | { kind: 'error'; error: Error };

export type BusyStep = Extract<
  NewPropertyStep,
  { kind: 'looking' | 'uploading' | 'fetching' | 'reading' | 'attaching' | 'adding' }
>;

export const STEP_LABEL: Record<BusyStep['kind'], string> = {
  looking: 'Hledám inzerát…',
  uploading: 'Nahrávám soubor…',
  fetching: 'Stahuji stránku…',
  reading: 'Čtu soubor…',
  attaching: 'Zakládám nemovitost…',
  adding: 'Přidávám do pipeline…',
};

export const isBusy = (step: NewPropertyStep): step is BusyStep => step.kind in STEP_LABEL;

/* The server always sends its sentence; this covers a state this build does not know. */
const UNKNOWN_REFUSAL = 'Inzerát se nepodařilo přidat.';

/* Said before any upload: the server takes one file of at most 25 MB (api/attachments.py). */
export const ONE_FILE = 'Přetáhněte jen jeden soubor.';
export const TOO_BIG = `Soubor je větší než ${ATTACHMENT_MAX_BYTES / (1024 * 1024)} MB.`;

const IDLE: NewPropertyStep = { kind: 'idle' };

const sleep = (ms: number, signal: AbortSignal): Promise<void> =>
  new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(signal.reason);
      return;
    }
    const onAbort = () => {
      clearTimeout(timer);
      reject(signal.reason);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal.addEventListener('abort', onAbort, { once: true });
  });

async function reread(prev: IngestState, signal: AbortSignal): Promise<IngestState> {
  const { source, source_id_native: nativeId } = prev;
  if (source == null || nativeId == null) throw new Error('Odpověď serveru nenese inzerát.');
  for (;;) {
    await sleep(INGEST_POLL_MS, signal);
    try {
      return await ingestState(source, nativeId, { signal });
    } catch (err) {
      if (!isTransientApiError(err)) throw err;
    }
  }
}

/* What a run says while its first request is out, and while the ad is fetched. */
interface RunWords {
  asking: 'looking' | 'uploading';
  queued: 'fetching' | 'reading';
}

const LINK: RunWords = { asking: 'looking', queued: 'fetching' };
const FILE: RunWords = { asking: 'uploading', queued: 'reading' };

export function useNewPropertyFlow({
  stay,
  onDone,
}: {
  stay: boolean;
  /* The card is on the board (added now or already there), before the toast. */
  onDone?: (state: IngestState) => void;
}) {
  const navigate = useNavigate();
  const [step, setStep] = useState<NewPropertyStep>(IDLE);
  const run = useRef<AbortController | null>(null);
  /* The failure is shown inline (the step), never as the global toast. */
  const addCard = usePipelineCard({ onAddError: () => {} }).add.mutateAsync;
  const doneRef = useRef(onDone);
  doneRef.current = onDone;

  useEffect(() => () => run.current?.abort(), []);

  const cancel = useCallback(() => {
    run.current?.abort();
    run.current = null;
    setStep(IDLE);
  }, []);

  const go = useCallback(
    async (ask: (signal: AbortSignal) => Promise<IngestState>, words: RunWords) => {
      run.current?.abort();
      const controller = new AbortController();
      run.current = controller;
      const { signal } = controller;
      const show = (next: NewPropertyStep) => {
        if (!signal.aborted) setStep(next);
      };
      try {
        show({ kind: words.asking });
        let state = await ask(signal);
        while (!(state.state === 'held' && state.property_id != null)) {
          if (state.state !== 'held' && state.state !== 'queued') {
            show({ kind: 'refused', message: state.message_cs ?? UNKNOWN_REFUSAL });
            return;
          }
          show({ kind: state.state === 'queued' ? words.queued : 'attaching' });
          state = await reread(state, signal);
        }
        const propertyId = state.property_id;
        show({ kind: 'adding' });
        const card = await addCard(propertyId);
        if (signal.aborted) return;
        show(IDLE);
        doneRef.current?.(state);
        const to = ROUTES.property.build({ propertyId });
        const message = !card.added
          ? card.stage_label
            ? `Už je v pipeline · ${card.stage_label}`
            : 'Už je v pipeline'
          : state.is_active === false
            ? 'Inzerát je neaktivní, karta přidána'
            : 'Přidáno do pipeline';
        const kind = card.added ? 'ok' : 'info';
        if (stay) {
          /* ttl 0: an action toast must stay reachable (lib/toast). */
          const id = pushToast(kind, message, 0, {
            label: 'Otevřít',
            onClick: () => {
              dismissToast(id);
              navigate(to);
            },
          });
        } else {
          pushToast(kind, message);
          navigate(to);
        }
      } catch (err) {
        if (signal.aborted) return;
        show({ kind: 'error', error: err instanceof Error ? err : new Error(String(err)) });
      }
    },
    [addCard, navigate, stay],
  );

  const start = useCallback(
    (text: string) => go((signal) => ingestListing(text, { signal }), LINK),
    [go],
  );

  /* A drop or a pick: one PDF becomes one ad. Several files, or one too big for
   * the server, are refused here, before any upload. */
  const startFile = useCallback(
    async (files: readonly File[]) => {
      const refuse = (message: string) => {
        run.current?.abort();
        run.current = null;
        setStep({ kind: 'refused', message });
      };
      if (files.length !== 1) return refuse(ONE_FILE);
      const [file] = files;
      if (file.size > ATTACHMENT_MAX_BYTES) return refuse(TOO_BIG);
      return go((signal) => ingestFile(file, { signal }), FILE);
    },
    [go],
  );

  return { step, start, startFile, cancel };
}
