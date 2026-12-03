/* The `file` portal's documents (spec #2491, migration 750): what the property page and
 * the document page read about an uploaded PDF, its bytes, and the admin's "Inzerát
 * skončil". Read the queries.ts way (pgRead, one column list), but kept out of
 * queries.ts: only lazy chunks read a document, and queries.ts is in the first visit. */

import { useQuery } from '@tanstack/react-query';

import { apiGetBlob, apiPost, uploadFile } from './api';
import { pgRead, type PgReadOptions } from './pgRead';
import { supabase } from './supabase';
import type { IngestState, PropertySource } from './types';

/* POST /listings/ingest/file (admin): an uploaded PDF gets the same answer a pasted link
 * does; the `file` ad is keyed on the file's sha256 and re-read like a link's. */
export const ingestFile = (file: File, { signal }: { signal?: AbortSignal } = {}): Promise<IngestState> =>
  uploadFile<IngestState>('/listings/ingest/file', file, {}, { signal });

/* The columns authenticated may read on documents (migration 750 grants six; the storage key
 * and the uploader stay server-side). */
const DOCUMENT_COLS = 'sha256,filename,byte_size,uploaded_at,ended_at';

export interface DocumentRow {
  sha256: string;
  filename: string;
  byte_size: number;
  uploaded_at: string;
  /* When an admin ended the offer; null = live. */
  ended_at: string | null;
}

export const documentKeys = {
  rows: (shas: readonly string[]) => ['documents', [...shas].sort()] as const,
};

/* The documents behind a set of file ads (their source_id_native is the sha256). */
export const fetchDocuments = async (
  shas: readonly string[],
  { signal }: PgReadOptions = {},
): Promise<Map<string, DocumentRow>> => {
  if (shas.length === 0) return new Map();
  const { data } = await pgRead<DocumentRow[] | null>(
    supabase.from('documents').select(DOCUMENT_COLS).in('sha256', [...shas]),
    { signal },
  );
  return new Map((data ?? []).map((d) => [d.sha256, d]));
};

export const isFileAdvert = (advert: Pick<PropertySource, 'source'>): boolean => advert.source === 'file';

const NO_DOCUMENTS = new Map<string, DocumentRow>();

/* The documents behind a property's file ads, by sha256; empty, and no read, when it has none. */
export function useFileDocuments(sources: readonly PropertySource[]): Map<string, DocumentRow> {
  const shas = sources.filter(isFileAdvert).map((s) => s.source_id_native);
  const q = useQuery<Map<string, DocumentRow>, Error>({
    queryKey: documentKeys.rows(shas),
    queryFn: ({ signal }) => fetchDocuments(shas, { signal }),
    enabled: shas.length > 0,
    staleTime: 60_000,
  });
  return q.data ?? NO_DOCUMENTS;
}

/* The PDF's name of a file ad; undefined for any other ad, or before the read answers. */
export const documentName = (
  documents: Map<string, DocumentRow>,
  advert: Pick<PropertySource, 'source' | 'source_id_native'>,
): string | undefined => (isFileAdvert(advert) ? documents.get(advert.source_id_native)?.filename : undefined);

/* GET /documents/{sha}: the PDF's bytes, behind the JWT (any signed-in user). */
export const fetchDocumentBlob = (sha: string, signal?: AbortSignal): Promise<Blob> =>
  apiGetBlob(`/documents/${encodeURIComponent(sha)}`, undefined, signal);

/* POST /documents/{sha}/end (admin): the next walk no longer sees the document, so its ad
 * closes through the ordinary gone step, within a day or two (rule 3). */
export const endDocument = (sha: string): Promise<{ sha256: string; ended_at: string }> =>
  apiPost(`/documents/${encodeURIComponent(sha)}/end`, {});
