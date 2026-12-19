/* `/dokument/:sha` — a `file` ad's page (spec #2491): the PDF an admin uploaded, which
 * is market data, so any signed-in user may read it (ruling 2). The bytes sit behind the
 * JWT (GET /documents/{sha}), so an <iframe> cannot load them by URL: the page fetches
 * them, shows them in the browser's own PDF viewer and offers "Stáhnout". Signed out,
 * the Shell's guard sends the visit to the login first, like every app page. */

import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';

import ErrorBanner from '@/components/ErrorBanner';
import Spinner from '@/components/Spinner';
import { ApiError } from '@/lib/api';
import { documentKeys, fetchDocumentBlob, fetchDocuments, type DocumentRow } from '@/lib/documents';
import { fmtBytes } from '@/lib/attachments';
import { fmtShortDate } from '@/lib/format';
import { usePageTitle } from '@/lib/pageTitle';

const SHA256 = /^[0-9a-f]{64}$/;
const UNKNOWN = 'Takový dokument nemáme.';

type Bytes = { kind: 'loading' } | { kind: 'ready'; url: string } | { kind: 'failed'; error: Error };

/* The PDF as an object URL, freed when the page leaves; the error kept, so a 404 reads as
 * "no such document" and anything else as a failure. */
function usePdf(sha: string | null): Bytes {
  const [bytes, setBytes] = useState<Bytes>({ kind: 'loading' });
  useEffect(() => {
    if (!sha) return;
    const controller = new AbortController();
    let url: string | null = null;
    setBytes({ kind: 'loading' });
    fetchDocumentBlob(sha, controller.signal)
      .then((blob) => {
        /* Typed as a PDF whatever the response said, so the browser's viewer takes it. */
        url = URL.createObjectURL(blob.type === 'application/pdf' ? blob : new Blob([blob], { type: 'application/pdf' }));
        setBytes({ kind: 'ready', url });
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setBytes({ kind: 'failed', error: err instanceof Error ? err : new Error(String(err)) });
        }
      });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [sha]);
  return bytes;
}

export default function DocumentPage() {
  const { sha: param } = useParams();
  const sha = param && SHA256.test(param) ? param : null;
  const bytes = usePdf(sha);
  const rowQ = useQuery<Map<string, DocumentRow>, Error>({
    queryKey: documentKeys.rows(sha ? [sha] : []),
    queryFn: ({ signal }) => fetchDocuments([sha as string], { signal }),
    enabled: sha != null,
    staleTime: 60_000,
  });
  const row = sha ? rowQ.data?.get(sha) ?? null : null;
  const name = row?.filename ?? 'Dokument';
  usePageTitle(row?.filename ?? null);

  const missing = !sha || (bytes.kind === 'failed' && bytes.error instanceof ApiError && bytes.error.status === 404);

  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="truncate text-2xl" style={{ fontFamily: 'var(--font-display)' }} title={name}>
            {name}
          </h1>
          {row && (
            <p className="mt-1 text-[0.8rem] text-[var(--color-ink-3)]">
              PDF · <span className="font-mono tabular-nums">{fmtBytes(row.byte_size)}</span> · nahráno{' '}
              <span className="font-mono tabular-nums">{fmtShortDate(row.uploaded_at)}</span>
              {row.ended_at && (
                <>
                  {' '}· inzerát skončil <span className="font-mono tabular-nums">{fmtShortDate(row.ended_at)}</span>
                </>
              )}
            </p>
          )}
        </div>
        {bytes.kind === 'ready' && (
          <a
            href={bytes.url}
            download={row?.filename ?? `${sha}.pdf`}
            className="shrink-0 rounded-[var(--radius-sm)] border border-[var(--color-rule-strong)] bg-[var(--color-paper)] px-3 py-1.5 text-sm text-[var(--color-ink-2)] hover:border-[var(--color-copper)] hover:text-[var(--color-copper)] transition-colors"
          >
            Stáhnout
          </a>
        )}
      </div>

      <div className="mt-4">
        {missing ? (
          <p role="alert" className="text-sm text-[var(--color-ink-2)]">
            {UNKNOWN}
          </p>
        ) : bytes.kind === 'failed' ? (
          <ErrorBanner title="Dokument se nepodařilo načíst." message={bytes.error.message} />
        ) : bytes.kind === 'loading' ? (
          <p role="status" className="flex items-center gap-2 text-sm text-[var(--color-ink-2)]">
            <Spinner size={12} />
            <span>Načítám dokument…</span>
          </p>
        ) : (
          <iframe
            src={bytes.url}
            title={name}
            className="block h-[calc(100vh-11rem)] min-h-[420px] w-full rounded-[var(--radius-sm)] border border-[var(--color-rule)] bg-[var(--color-paper-2)]"
          />
        )}
      </div>
    </div>
  );
}
