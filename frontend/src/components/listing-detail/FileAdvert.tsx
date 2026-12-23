/* "Inzerát skončil" (spec #2491): for an admin, while the property's main ad is a live
 * `file` ad. Pressing it ends the document once (POST /documents/{sha}/end); the ad then
 * closes the way every ad does, through the gone step's dwell (rule 3), so the page says
 * when. The PDF's name beside the "Soubor" chip comes from lib/documents. */

import { useRef } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { useAuth } from '@/lib/auth';
import { endDocument, isFileAdvert, type DocumentRow } from '@/lib/documents';
import { fmtShortDate } from '@/lib/format';
import type { PropertySource } from '@/lib/types';

export const CLOSES_SOON = 'Inzerát se zavře do jednoho až dvou dnů.';

export function EndFileAdvert({
  canonical,
  documents,
}: {
  canonical: PropertySource | null;
  documents: Map<string, DocumentRow>;
}) {
  const { isAdmin } = useAuth();
  const client = useQueryClient();
  const sha = canonical?.source_id_native ?? '';
  /* A second click can land before the pending state disables the button: one call only. */
  const sent = useRef(false);
  const end = useMutation({
    mutationFn: () => endDocument(sha),
    onSuccess: () => void client.invalidateQueries({ queryKey: ['documents'] }),
    /* The failure is said beside the button, never as the global toast; a retry may send again. */
    onError: () => {
      sent.current = false;
    },
  });
  if (!isAdmin || !canonical || !isFileAdvert(canonical) || !canonical.is_active) return null;
  const endedAt = end.data?.ended_at ?? documents.get(sha)?.ended_at ?? null;

  if (endedAt) {
    return (
      <p role="status" className="text-[0.8rem] text-[var(--color-ink-2)]">
        Inzerát skončil <span className="font-mono tabular-nums">{fmtShortDate(endedAt)}</span>. {CLOSES_SOON}
      </p>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <button
        type="button"
        onClick={() => {
          if (sent.current) return;
          sent.current = true;
          end.mutate();
        }}
        disabled={end.isPending}
        className="rounded-[var(--radius-sm)] border border-[var(--color-rule-strong)] bg-[var(--color-paper)] px-2.5 py-1 text-[0.8rem] text-[var(--color-ink-2)] hover:border-[var(--color-brick)] hover:text-[var(--color-brick)] disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
      >
        Inzerát skončil
      </button>
      {end.isError ? (
        <span role="alert" className="text-[0.8rem] text-[var(--color-brick)]">
          Nepodařilo se to uložit: {end.error.message}
        </span>
      ) : (
        <span className="text-[0.75rem] text-[var(--color-ink-3)]">{CLOSES_SOON}</span>
      )}
    </div>
  );
}
