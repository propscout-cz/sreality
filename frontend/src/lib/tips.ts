/* A tip (migration 783, #2722): the account's private note of a property coming
 * to market before any ad exists. The server writes the tip, births its property
 * and adds the card at the entry stage in one transaction (api/tips.py), so the
 * SPA sends one request and re-reads the board. Lazy on purpose: only the
 * "Nová nemovitost" dialog imports this module, so none of it ships in the first
 * visit (scripts/bundle-budget.mjs).
 *
 * Every write goes through the one write policy (lib/useOptimisticWrite) under
 * the board the dialog acts for (lib/acting). Nothing is painted ahead: a new
 * card's place on the board is the server's to say. */

import { actingKey, useActAs } from '@/lib/acting';
import { apiRequest } from '@/lib/api';
import { tableReads } from '@/lib/curationSync';
import type { PlaceLevel } from '@/lib/places';
import { useOptimisticWrite } from '@/lib/useOptimisticWrite';

export type TipDeal = 'prodej' | 'pronajem';

/* What the form sends. Empty optional fields are null. */
export interface TipFields {
  category_main: string;
  category_type: TipDeal | null;
  price_czk: number | null;
  broker_id: number | null;
  broker_name: string | null;
  place_text: string | null;
  place_level: PlaceLevel | null;
  place_code: number | null;
  note: string | null;
}

export interface Tip extends TipFields {
  id: number;
  property_id: number;
}

export interface CreatedTip extends Tip {
  card: { property_id: number; stage_label?: string | null; added: boolean };
}

export const createTip = (fields: TipFields, actAs: string | null): Promise<{ data: CreatedTip }> =>
  apiRequest('/pipeline/tips', { method: 'POST', json: fields, actAs });

export const fetchTip = (id: number, actAs: string | null): Promise<{ data: Tip }> =>
  apiRequest(`/pipeline/tips/${id}`, { actAs });

export const updateTip = (id: number, fields: TipFields, actAs: string | null): Promise<{ data: Tip }> =>
  apiRequest(`/pipeline/tips/${id}`, { method: 'PATCH', json: fields, actAs });

export const deleteTip = (id: number, actAs: string | null): Promise<{ deleted: boolean }> =>
  apiRequest(`/pipeline/tips/${id}`, { method: 'DELETE', actAs });

/* A tip's write re-reads the tip and the card it sits on. */
const TIP_TABLES = ['property_tips', 'property_pipeline'] as const;

/* The three writes, each under the board the surrounding <ActingAs> names. */
export function useTipWrites({ onError }: { onError?: (error: Error) => void } = {}) {
  const actAs = useActAs();
  const revalidate = () => tableReads(TIP_TABLES, actAs);
  const create = useOptimisticWrite({
    mutationKey: actingKey(actAs, ['write', 'tips', 'create']),
    mutationFn: (fields: TipFields) => createTip(fields, actAs),
    onError,
    revalidate,
  });
  const update = useOptimisticWrite({
    mutationKey: actingKey(actAs, ['write', 'tips', 'update']),
    mutationFn: ({ id, fields }: { id: number; fields: TipFields }) => updateTip(id, fields, actAs),
    onError,
    revalidate,
  });
  const remove = useOptimisticWrite({
    mutationKey: actingKey(actAs, ['write', 'tips', 'delete']),
    mutationFn: (id: number) => deleteTip(id, actAs),
    onError,
    revalidate,
  });
  return { create, update, remove };
}
