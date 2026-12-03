/* The file portal's document reads (spec #2491, migration 750): one read of the
 * `documents` table by sha256, of the columns `authenticated` may see, and none at
 * all for a property without a file ad. */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement, type ReactNode } from 'react';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import type { PropertySource } from './types';

const h = vi.hoisted(() => ({
  rows: [] as Array<Record<string, unknown>>,
  reads: [] as Array<{ relation: string; select: string; in: Array<[string, unknown[]]> }>,
}));

vi.mock('./supabase', () => {
  const builder = (relation: string) => {
    const call = { relation, select: '', in: [] as Array<[string, unknown[]]> };
    h.reads.push(call);
    const b: Record<string, unknown> = {
      select: (cols: string) => {
        call.select = cols;
        return b;
      },
      in: (col: string, values: unknown[]) => {
        call.in.push([col, values]);
        return b;
      },
      retry: () => b,
      abortSignal: () => b,
      then: (resolve: (r: unknown) => unknown) => resolve({ data: h.rows, error: null, status: 200 }),
    };
    return b;
  };
  return { supabase: { from: (relation: string) => builder(relation) } };
});

import { documentName, fetchDocuments, useFileDocuments } from './documents';

const SHA = '56'.repeat(32);
const ROW = { sha256: SHA, filename: 'nabidka.pdf', byte_size: 1000, uploaded_at: '2026-12-01T09:00:00Z', ended_at: null };

const ad = (over: Partial<PropertySource>): PropertySource => ({
  property_id: 1,
  id: 10,
  source: 'idnes',
  source_url: 'https://reality.idnes.cz/detail/x/',
  source_id_native: 'abc',
  ad_reference: null,
  is_active: true,
  price_czk: 1,
  first_seen_at: '2026-12-01T00:00:00Z',
  last_seen_at: '2026-12-01T00:00:00Z',
  ...over,
});
const FILE_AD = ad({ id: 11, source: 'file', source_url: `https://app.propscout.cz/dokument/${SHA}`, source_id_native: SHA });

const wrapper = ({ children }: { children: ReactNode }) =>
  createElement(QueryClientProvider, { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }, children);

beforeEach(() => {
  h.reads.length = 0;
  h.rows = [ROW];
});

describe('fetchDocuments', () => {
  it('is one read of documents by sha256, never the storage key or the uploader', async () => {
    const out = await fetchDocuments([SHA]);
    expect(h.reads).toEqual([
      { relation: 'documents', select: 'sha256,filename,byte_size,uploaded_at,ended_at', in: [['sha256', [SHA]]] },
    ]);
    expect(out.get(SHA)?.filename).toBe('nabidka.pdf');
  });

  it('reads nothing for no sha', async () => {
    expect((await fetchDocuments([])).size).toBe(0);
    expect(h.reads).toHaveLength(0);
  });
});

describe('useFileDocuments', () => {
  it("reads the documents of a property's file ads, and names each file ad's PDF", async () => {
    const { result } = renderHook(() => useFileDocuments([ad({}), FILE_AD]), { wrapper });
    await waitFor(() => expect(result.current.size).toBe(1));
    expect(h.reads[0].in).toEqual([['sha256', [SHA]]]);
    expect(documentName(result.current, FILE_AD)).toBe('nabidka.pdf');
    expect(documentName(result.current, ad({ source_id_native: SHA }))).toBeUndefined();
  });

  it('reads nothing for a property without a file ad', () => {
    const { result } = renderHook(() => useFileDocuments([ad({})]), { wrapper });
    expect(result.current.size).toBe(0);
    expect(h.reads).toHaveLength(0);
  });
});
