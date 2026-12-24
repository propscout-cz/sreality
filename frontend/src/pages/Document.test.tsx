/* `/dokument/:sha` (spec #2491): a `file` ad's page. It fetches the PDF with the
 * user's JWT (lib/documents → lib/api), shows it in the browser's viewer and offers
 * "Stáhnout" under the file's own name; a document we do not have says so in one
 * sentence; and a signed-out visit lands on the login, like every app page. */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useRoutes } from 'react-router-dom';

import { ApiError } from '@/lib/api';
import * as auth from '@/lib/auth';
import * as documents from '@/lib/documents';
import { ROUTES } from '@/lib/routes';
import { routes } from '@/routes';

import DocumentPage from './Document';

vi.mock('@/lib/documents', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/documents')>()),
  fetchDocumentBlob: vi.fn(),
  fetchDocuments: vi.fn(),
}));
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: vi.fn(),
}));
vi.mock('@/lib/supabase', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/supabase')>()),
  isSupabaseConfigured: () => true,
}));

const SHA = 'ef'.repeat(32);
const ROW: documents.DocumentRow = {
  sha256: SHA,
  filename: 'Nabídka Vinohrady.pdf',
  byte_size: 1_258_291,
  uploaded_at: '2026-12-01T09:00:00Z',
  ended_at: null,
};

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

function renderPage(sha = SHA) {
  return render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={[ROUTES.document.build({ sha })]}>
        <Routes>
          <Route path={ROUTES.document.pattern} element={<DocumentPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.mocked(documents.fetchDocumentBlob).mockReset();
  vi.mocked(documents.fetchDocuments).mockReset().mockResolvedValue(new Map([[SHA, ROW]]));
  URL.createObjectURL = vi.fn(() => 'blob:pdf-1');
  URL.revokeObjectURL = vi.fn();
});

describe('<DocumentPage>', () => {
  it('fetches the PDF, shows it and offers it under its own name', async () => {
    vi.mocked(documents.fetchDocumentBlob).mockResolvedValue(new Blob(['%PDF-1.7'], { type: 'application/pdf' }));
    const { unmount } = renderPage();
    expect(screen.getByRole('status')).toHaveTextContent('Načítám dokument…');
    expect(documents.fetchDocumentBlob).toHaveBeenCalledWith(SHA, expect.any(AbortSignal));

    await waitFor(() => expect(document.querySelector('iframe')).not.toBeNull());
    const viewer = document.querySelector('iframe')!;
    expect(viewer).toHaveAttribute('src', 'blob:pdf-1');
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Nabídka Vinohrady.pdf');
    expect(viewer).toHaveAttribute('title', 'Nabídka Vinohrady.pdf');
    const save = screen.getByRole('link', { name: 'Stáhnout' });
    expect(save).toHaveAttribute('href', 'blob:pdf-1');
    expect(save).toHaveAttribute('download', 'Nabídka Vinohrady.pdf');
    expect(documents.fetchDocuments).toHaveBeenCalledWith([SHA], expect.anything());

    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:pdf-1');
  });

  it('says when the offer was ended', async () => {
    vi.mocked(documents.fetchDocuments).mockResolvedValue(new Map([[SHA, { ...ROW, ended_at: '2026-12-02T10:00:00Z' }]]));
    vi.mocked(documents.fetchDocumentBlob).mockResolvedValue(new Blob(['%PDF-1.7'], { type: 'application/pdf' }));
    renderPage();
    expect(await screen.findByText(/inzerát skončil/)).toBeInTheDocument();
  });

  it('says in one sentence that a document we do not have is not here', async () => {
    vi.mocked(documents.fetchDocumentBlob).mockRejectedValue(new ApiError('no such document', 404, null));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('Takový dokument nemáme.');
    expect(screen.queryByRole('link', { name: 'Stáhnout' })).toBeNull();
  });

  it('asks nothing for an address that is no sha256', () => {
    renderPage('nabidka');
    expect(screen.getByRole('alert')).toHaveTextContent('Takový dokument nemáme.');
    expect(documents.fetchDocumentBlob).not.toHaveBeenCalled();
    expect(documents.fetchDocuments).not.toHaveBeenCalled();
  });

  it('shows any other failure as one', async () => {
    vi.mocked(documents.fetchDocumentBlob).mockRejectedValue(new ApiError('boom', 500, null));
    renderPage();
    expect(await screen.findByText('Dokument se nepodařilo načíst.')).toBeInTheDocument();
  });
});

function App() {
  return useRoutes(routes);
}

describe('/dokument/:sha in the app', () => {
  it('sends a signed-out visit to the login first', async () => {
    vi.mocked(auth.useAuth).mockReturnValue({
      session: null,
      loading: false,
      isAdmin: false,
      signInWithPassword: vi.fn(),
      signUpWithPassword: vi.fn(),
      signInWithGoogle: vi.fn(),
    } as unknown as ReturnType<typeof auth.useAuth>);
    render(
      <QueryClientProvider client={client()}>
        <MemoryRouter initialEntries={[ROUTES.document.build({ sha: SHA })]}>
          <App />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(documents.fetchDocumentBlob).not.toHaveBeenCalled();
  });
});
