/* The tip (#2722): the third way into "Nová nemovitost". Only the type is
 * required; a tip with nothing else is one POST with every other field null, the
 * dialog closes and the link flow's toast says the card is on the board. A picked
 * place sends its register unit and a picked broker its id; typed text sends the
 * text alone. Opened off the board, the dialog lands on the board. Opened on a
 * tip, the form reads it, saves it whole and deletes it only after a confirm.
 * Opened from a shared board, every write acts through that share. An admin
 * sees all three ways in; anyone else gets the tip form alone, and adds and
 * edits tips the same way. An account at its lifetime limit reads the server's sentence. */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';

import * as api from '@/lib/api';
import * as auth from '@/lib/auth';
import * as brokers from '@/lib/brokers';
import { createMutationCache } from '@/lib/mutationCache';
import * as places from '@/lib/places';
import * as toast from '@/lib/toast';
import type { PipelineShare } from '@/lib/types';

import NewPropertyDialog from './NewPropertyDialog';
import type { NewPropertyPrefill } from './NewPropertyProvider';

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  apiRequest: vi.fn(),
}));
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: vi.fn(),
}));
vi.mock('@/lib/brokers', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/brokers')>()),
  searchBrokersByName: vi.fn(),
}));
vi.mock('@/lib/places', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/places')>()),
  fetchPlaces: vi.fn(),
}));
vi.mock('@/lib/toast', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/toast')>()),
  pushToast: vi.fn(() => 7),
}));

const NOTHING_ELSE = {
  category_type: null,
  price_czk: null,
  broker_id: null,
  broker_name: null,
  place_text: null,
  place_level: null,
  place_code: null,
  note: null,
};

const STORED = {
  id: 9,
  property_id: 501,
  category_main: 'dum',
  category_type: 'prodej',
  price_czk: 12_500_000,
  broker_id: null,
  broker_name: 'Jana Tipová',
  place_text: 'Řevnice',
  place_level: 'obec',
  place_code: 539694,
  note: 'Volal v pondělí',
  created_at: '2026-12-02T10:00:00Z',
  updated_at: '2026-12-02T10:00:00Z',
};

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>;
}

function renderDialog(prefill: NewPropertyPrefill = {}) {
  const onClose = vi.fn();
  const qc = new QueryClient({
    mutationCache: createMutationCache(),
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/here']}>
        <Routes>
          <Route path="/here" element={<NewPropertyDialog prefill={prefill} onClose={onClose} />} />
          <Route path="/pipeline" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onClose };
}

const openTip = () => fireEvent.click(screen.getByRole('button', { name: 'Inzerát ještě není? Přidat tip' }));
const chooseType = (value: string) => fireEvent.change(screen.getByLabelText('Typ nemovitosti'), { target: { value } });
const submit = () => fireEvent.click(screen.getByRole('button', { name: 'Přidat tip' }));
const lastCall = () => vi.mocked(api.apiRequest).mock.calls.at(-1);

const signInAs = (isAdmin: boolean) =>
  vi.mocked(auth.useAuth).mockReturnValue({ isAdmin } as ReturnType<typeof auth.useAuth>);

beforeEach(() => {
  signInAs(true);
  vi.mocked(api.apiRequest).mockReset();
  vi.mocked(toast.pushToast).mockClear();
  vi.mocked(places.fetchPlaces).mockReset();
  vi.mocked(brokers.searchBrokersByName).mockReset();
  vi.mocked(api.apiRequest).mockImplementation(async (_path: string, opts: { method?: string } = {}) => {
    if (opts.method === 'POST') return { data: { ...STORED, card: { property_id: 501, added: true } } };
    if (opts.method === 'DELETE') return { deleted: true, property_id: 501 };
    return { data: STORED };
  });
});

describe('<NewPropertyDialog> a tip', () => {
  it('needs only the type: one POST with every other field null, then the link flow toast, on the board', async () => {
    const { onClose } = renderDialog({ stay: true });
    openTip();
    expect(screen.getByRole('dialog')).toHaveAccessibleName('Nová nemovitost · tip');
    expect(screen.getByRole('button', { name: 'Přidat tip' })).toBeDisabled();

    chooseType('byt');
    submit();

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(lastCall()).toEqual([
      '/pipeline/tips',
      { method: 'POST', json: { category_main: 'byt', ...NOTHING_ELSE }, actAs: null },
    ]);
    expect(toast.pushToast).toHaveBeenCalledWith('ok', 'Přidáno do pipeline');
    expect(screen.queryByTestId('where')).toBeNull();
  });

  it('sends a picked place with its register unit and a picked broker with its id', async () => {
    vi.mocked(places.fetchPlaces).mockResolvedValue([
      { level: 'cast_obce', id: 490067, name: 'Smíchov', context: 'Praha', point: null },
    ]);
    vi.mocked(brokers.searchBrokersByName).mockResolvedValue([
      { broker_id: 77, display_name: 'Jana Tipová', firm_name: 'RE/MAX' } as brokers.BrokerPublic,
    ]);
    renderDialog({ stay: true });
    openTip();
    chooseType('dum');
    fireEvent.change(screen.getByLabelText('Prodej / pronájem'), { target: { value: 'pronajem' } });
    fireEvent.change(screen.getByLabelText('Cena (Kč měsíčně)'), { target: { value: '25 000' } });

    fireEvent.change(screen.getByLabelText('Místo'), { target: { value: 'Smích' } });
    fireEvent.click(await screen.findByRole('button', { name: /Smíchov/ }));
    fireEvent.change(screen.getByLabelText('Makléř'), { target: { value: 'Jana' } });
    fireEvent.click(await screen.findByRole('button', { name: /Jana Tipová/ }));
    fireEvent.change(screen.getByLabelText('Poznámka'), { target: { value: 'Volal v pondělí' } });
    submit();

    await waitFor(() => expect(api.apiRequest).toHaveBeenCalled());
    expect(lastCall()?.[1]).toMatchObject({
      json: {
        category_main: 'dum',
        category_type: 'pronajem',
        price_czk: 25_000,
        broker_id: 77,
        broker_name: 'Jana Tipová',
        place_text: 'Smíchov, Praha',
        place_level: 'cast_obce',
        place_code: 490067,
        note: 'Volal v pondělí',
      },
    });
  });

  it('sends typed text alone: editing a picked place drops its register unit', async () => {
    vi.mocked(places.fetchPlaces).mockResolvedValue([
      { level: 'obec', id: 539694, name: 'Řevnice', context: null, point: null },
    ]);
    vi.mocked(brokers.searchBrokersByName).mockResolvedValue([]);
    renderDialog({ stay: true });
    openTip();
    chooseType('pozemek');
    fireEvent.change(screen.getByLabelText('Místo'), { target: { value: 'Řevn' } });
    fireEvent.click(await screen.findByRole('button', { name: /Řevnice/ }));
    fireEvent.change(screen.getByLabelText('Místo'), { target: { value: 'Řevnice, u nádraží' } });
    fireEvent.change(screen.getByLabelText('Makléř'), { target: { value: 'pan Novák' } });
    submit();

    await waitFor(() => expect(api.apiRequest).toHaveBeenCalled());
    expect(lastCall()?.[1]).toMatchObject({
      json: {
        place_text: 'Řevnice, u nádraží',
        place_level: null,
        place_code: null,
        broker_id: null,
        broker_name: 'pan Novák',
      },
    });
  });

  it('opened off the board, lands on the board', async () => {
    renderDialog({});
    openTip();
    chooseType('byt');
    submit();
    expect(await screen.findByTestId('where')).toHaveTextContent('/pipeline');
  });

  it('acts through the share of the board it was opened from', async () => {
    const share = { account_id: 'owner-acc', mode: 'edit' } as PipelineShare;
    renderDialog({ stay: true, acting: share });
    openTip();
    chooseType('byt');
    submit();
    await waitFor(() => expect(api.apiRequest).toHaveBeenCalled());
    expect(lastCall()?.[1]).toMatchObject({ method: 'POST', actAs: 'owner-acc' });
  });

  it('goes back to the link and the PDF', () => {
    renderDialog({ stay: true });
    openTip();
    fireEvent.click(screen.getByRole('button', { name: 'Zpět na odkaz nebo PDF' }));
    expect(screen.getByLabelText('Odkaz na inzerát')).toBeInTheDocument();
  });
});

describe('<NewPropertyDialog> editing a tip', () => {
  it('reads the tip, and saves it whole', async () => {
    const { onClose } = renderDialog({ stay: true, tip: 9 });
    expect(screen.getByRole('dialog')).toHaveAccessibleName('Tip');
    expect(await screen.findByDisplayValue('Volal v pondělí')).toBeInTheDocument();
    expect(api.apiRequest).toHaveBeenCalledWith('/pipeline/tips/9', { actAs: null });

    fireEvent.change(screen.getByLabelText('Cena (Kč)'), { target: { value: '11 900 000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Uložit' }));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(lastCall()).toEqual([
      '/pipeline/tips/9',
      {
        method: 'PATCH',
        json: {
          category_main: 'dum',
          category_type: 'prodej',
          price_czk: 11_900_000,
          broker_id: null,
          broker_name: 'Jana Tipová',
          place_text: 'Řevnice',
          place_level: 'obec',
          place_code: 539694,
          note: 'Volal v pondělí',
        },
        actAs: null,
      },
    ]);
    expect(toast.pushToast).toHaveBeenCalledWith('ok', 'Tip uložen');
  });

  it('deletes the tip only after a confirm, and says the card stays', async () => {
    const { onClose } = renderDialog({ stay: true, tip: 9 });
    fireEvent.click(await screen.findByRole('button', { name: 'Smazat tip' }));
    expect(screen.getByText('Smazat tip? Karta v pipeline zůstane.')).toBeInTheDocument();
    expect(api.apiRequest).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Smazat' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(lastCall()).toEqual(['/pipeline/tips/9', { method: 'DELETE', actAs: null }]);
    expect(toast.pushToast).toHaveBeenCalledWith('ok', 'Tip smazán, karta zůstala v pipeline');
  });

  it('shows a failed save in the dialog and keeps it open', async () => {
    const { onClose } = renderDialog({ stay: true, tip: 9 });
    await screen.findByDisplayValue('Volal v pondělí');
    vi.mocked(api.apiRequest).mockRejectedValueOnce(new api.ApiError('broker not found', 422, null));
    fireEvent.click(screen.getByRole('button', { name: 'Uložit' }));
    expect(await screen.findByText('broker not found')).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe('<NewPropertyDialog> who may use which way in', () => {
  const FULL = 'Tento účet už založil 2000 tipů, což je limit. Další tip založit nejde, ani po smazání starších.';

  it('shows an admin all three ways in: the link, the PDF and the tip', () => {
    renderDialog({ stay: true });
    expect(screen.getByRole('dialog')).toHaveAccessibleName('Nová nemovitost');
    expect(screen.getByLabelText('Odkaz na inzerát')).toBeInTheDocument();
    expect(screen.getByTestId('pdf-drop-zone')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Inzerát ještě není? Přidat tip' })).toBeInTheDocument();
  });

  it('opens on the tip form alone for anyone else, with no way to the link or the PDF, and adds a tip', async () => {
    signInAs(false);
    const { onClose } = renderDialog({ stay: true });
    expect(screen.getByRole('dialog')).toHaveAccessibleName('Nová nemovitost · tip');
    expect(screen.queryByLabelText('Odkaz na inzerát')).toBeNull();
    expect(screen.queryByTestId('pdf-drop-zone')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Zpět na odkaz nebo PDF' })).toBeNull();

    chooseType('byt');
    submit();

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(lastCall()).toEqual([
      '/pipeline/tips',
      { method: 'POST', json: { category_main: 'byt', ...NOTHING_ELSE }, actAs: null },
    ]);
  });

  it('lets anyone else edit their tip too', async () => {
    signInAs(false);
    const { onClose } = renderDialog({ stay: true, tip: 9 });
    expect(screen.getByRole('dialog')).toHaveAccessibleName('Tip');
    fireEvent.change(await screen.findByDisplayValue('Volal v pondělí'), { target: { value: 'Volala v úterý' } });
    fireEvent.click(screen.getByRole('button', { name: 'Uložit' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(lastCall()?.[1]).toMatchObject({ method: 'PATCH', json: { note: 'Volala v úterý' } });
  });

  it('shows the server sentence when the account has created its limit of tips, and stays open', async () => {
    signInAs(false);
    vi.mocked(api.apiRequest).mockRejectedValueOnce(new api.ApiError(FULL, 409, { detail: FULL }));
    const { onClose } = renderDialog({ stay: true });
    chooseType('byt');
    submit();
    expect(await screen.findByText(FULL)).toBeInTheDocument();
    expect(screen.getByText('Tip se nepodařilo uložit.')).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });
});
