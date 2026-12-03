/* "Inzerát skončil" (spec #2491): only an admin sees it, only while the property's
 * main ad is a live file ad. One press calls the end route once and says, in one
 * sentence, that the ad closes within a day or two. */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import { ApiError } from '@/lib/api';
import * as auth from '@/lib/auth';
import * as documents from '@/lib/documents';
import { createMutationCache } from '@/lib/mutationCache';
import * as toast from '@/lib/toast';
import type { PropertySource } from '@/lib/types';

import { CLOSES_SOON, EndFileAdvert } from './FileAdvert';

vi.mock('@/lib/documents', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/documents')>()),
  endDocument: vi.fn(),
}));
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: vi.fn(),
}));
vi.mock('@/lib/toast', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/toast')>()),
  pushToast: vi.fn(),
}));

const SHA = '12'.repeat(32);
const FILE_AD: PropertySource = {
  property_id: 456,
  id: 123,
  source: 'file',
  source_url: `https://app.propscout.cz/dokument/${SHA}`,
  source_id_native: SHA,
  ad_reference: null,
  is_active: true,
  price_czk: 8_950_000,
  first_seen_at: '2026-12-01T09:00:00Z',
  last_seen_at: '2026-12-02T09:00:00Z',
};
const DOC: documents.DocumentRow = {
  sha256: SHA,
  filename: 'nabidka.pdf',
  byte_size: 1000,
  uploaded_at: '2026-12-01T09:00:00Z',
  ended_at: null,
};

const asAdmin = (isAdmin: boolean) =>
  vi.mocked(auth.useAuth).mockReturnValue({ isAdmin } as ReturnType<typeof auth.useAuth>);

function renderEnd(canonical: PropertySource | null = FILE_AD, doc: documents.DocumentRow = DOC) {
  const client = new QueryClient({
    mutationCache: createMutationCache(),
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <EndFileAdvert canonical={canonical} documents={new Map([[SHA, doc]])} />
    </QueryClientProvider>,
  );
}

const button = () => screen.queryByRole('button', { name: 'Inzerát skončil' });

beforeEach(() => {
  asAdmin(true);
  vi.mocked(documents.endDocument).mockReset();
  vi.mocked(toast.pushToast).mockReset();
});

describe('<EndFileAdvert>', () => {
  it('ends the document once and says the ad closes within a day or two', async () => {
    let answer!: (v: { sha256: string; ended_at: string }) => void;
    vi.mocked(documents.endDocument).mockReturnValue(new Promise((r) => (answer = r)));
    renderEnd();
    expect(screen.getByText(CLOSES_SOON)).toBeInTheDocument();

    /* A double click sends once. */
    fireEvent.click(button()!);
    fireEvent.click(button()!);
    await waitFor(() => expect(button()).toBeDisabled());
    fireEvent.click(button()!);
    expect(documents.endDocument).toHaveBeenCalledTimes(1);
    expect(documents.endDocument).toHaveBeenCalledWith(SHA);

    await act(async () => answer({ sha256: SHA, ended_at: '2026-12-02T10:00:00Z' }));
    await waitFor(() => expect(button()).toBeNull());
    expect(screen.getByRole('status')).toHaveTextContent('Inzerát skončil 2. 12.');
    expect(screen.getByRole('status')).toHaveTextContent(CLOSES_SOON);
  });

  it('is not there for anyone but an admin', () => {
    asAdmin(false);
    const { container } = renderEnd();
    expect(button()).toBeNull();
    expect(container).toBeEmptyDOMElement();
  });

  it('is not there when the main ad is another portal’s, or no longer active', () => {
    const { container, unmount } = renderEnd({ ...FILE_AD, source: 'sreality', source_url: 'https://www.sreality.cz/detail/x/1' });
    expect(container).toBeEmptyDOMElement();
    unmount();
    expect(renderEnd({ ...FILE_AD, is_active: false }).container).toBeEmptyDOMElement();
  });

  it('says so, with no button, when the document was already ended', () => {
    renderEnd(FILE_AD, { ...DOC, ended_at: '2026-12-01T18:00:00Z' });
    expect(button()).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent(CLOSES_SOON);
  });

  it('says a failure beside the button, never as the global toast', async () => {
    vi.mocked(documents.endDocument).mockRejectedValue(new ApiError('admin only', 403, null));
    renderEnd();
    fireEvent.click(button()!);
    expect(await screen.findByRole('alert')).toHaveTextContent('Nepodařilo se to uložit: admin only');
    expect(toast.pushToast).not.toHaveBeenCalled();
    expect(button()).not.toBeDisabled();
  });
});
