import { useState } from 'react';
import { ApiError, apiGet, apiPost } from './api';
import { districtChipsToCsvParams, type DistrictChip, type ListingStatus } from './filters';
import { categoryMainLabelPlural, categoryTypeLabel } from './enums';
import { fmtCount, fmtPct } from './format';
import { STATS_REGISTRY } from './statsRegistry.generated';

// 420731404040 -> +420 731 404 040 (display only; storage stays digit-normalized).
export function prettyPhone(p: string): string {
  if (p.startsWith('420') && p.length === 12) {
    const n = p.slice(3);
    return `+420 ${n.slice(0, 3)} ${n.slice(3, 6)} ${n.slice(6)}`;
  }
  return p;
}

/* The dialable form of a stored number: `+420…` (E.164) for the 12-digit Czech form the
 * store normalises to, the raw digits otherwise. The call link and the saved contact
 * both dial this. */
export function dialable(p: string): string {
  return p.startsWith('420') && p.length === 12 ? `+${p}` : p;
}

export function telHref(p: string): string {
  return `tel:${dialable(p)}`;
}

/* Broker intelligence read layer — every read goes through the FastAPI service
 * (`/brokers/*`) on the caller's real Supabase session JWT, never PostgREST.
 *
 * WHY not supabase-js, as this module did until 2026-08-12: migration 299's
 * Amendment A6 revoked every broker view/RPC from `authenticated`, so the direct
 * reads had been silently dark since 2026-07-12 — each one degraded to "no
 * broker" instead of failing. The API's service-role path is now the only one
 * that answers, on the session JWT every request carries.
 *
 * Contact PII is masked server-side per caller (toolkit.brokers.apply_pii_policy):
 * a non-admin's rows carry `has_email` / `has_phone` flags INSTEAD of the value
 * columns — the keys themselves differ — and the dossier's raw `contacts` array is
 * dropped whole. Render that through `contactState` so a hidden contact never
 * looks like an absent one.
 */

/* The masked pair. `primary_*` is present only for an admin session; a non-admin
 * gets `has_*` in its place. Both are optional because which one arrives is a
 * property of the CALLER, not of the row. */
export interface BrokerContactFields {
  primary_email?: string | null;
  primary_phone?: string | null;
  has_email?: boolean;
  has_phone?: boolean;
}

/* One row of GET /brokers/firm-options — a company, not a broker. display_name
 * is NULL for every franchise domain (mmreality.cz, re-max.cz, ...) and any
 * domain under the resolver's 60% modal-label share, so canonical_domain is the
 * only field guaranteed present; render/search display_name ?? canonical_domain,
 * same fallback the board row uses for firm_name ?? firm_domain. */
export interface BrokerFirmOption {
  firm_id: number;
  // NULL on the `firms` table means "independent / free-provider broker"
  // (migration 185) — not reachable via the resolver's current writer (it
  // only creates a firm row from a non-free email domain), but the schema
  // allows it, so display_name and canonical_domain can in principle both
  // be absent.
  canonical_domain: string | null;
  display_name: string | null;
  is_franchise: boolean;
  broker_count: number;
}

/* A broker's numbers, in Browse's vocabulary (operator ruling 4, toolkit.brokers
 * BROKER_COUNTS_SQL): the published, served properties with an ad of theirs, and
 * those live with a live ad of theirs — the board's count. */
export interface BrokerCounts {
  properties: number;
  active_properties: number;
}

export interface BrokerPublic extends BrokerContactFields, BrokerCounts {
  broker_id: number;
  display_name: string | null;
  firm_id: number | null;
  firm_domain: string | null;
  firm_name: string | null;
  firm_is_franchise: boolean | null;
  source_count: number;
  distinct_source_count: number;
  first_seen_at: string | null;
  last_seen_at: string | null;
}

export interface BrokerMembership {
  broker_id: number;
  firm_id: number;
  firm_domain: string | null;
  firm_name: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  is_current: boolean;
}

/* One row of a broker's inventory: a property of their book (toolkit.brokers
 * broker_properties), with the broker's OWN spell on it beside the property's
 * label, type and area. */
export interface BrokerProperty {
  property_id: number;
  /* One server-composed label (migration 503) -- see types.ListingPublic. */
  display_label: string | null;
  category_main: string | null;
  category_type: string | null;
  disposition: string | null;
  subtype: string | null;
  area_m2: number | null;
  /* An ad of the broker still runs on the property. */
  is_active: boolean;
  /* The portals the broker advertises it on, and those with an ad still running. */
  all_sources: string[];
  active_sources: string[];
  /* The broker's own last price there and the change from their first (the book's
   * pair, the one the price figures count): no change without a price step. */
  price_czk: number | null;
  price_change_pct: number | null;
  price_change_count: number | null;
  /* When the broker's last ad there ended; the property's last sighting while one runs. */
  last_seen_at: string | null;
}

/* How much a broker changes prices, over the properties of their book (the
 * dossier) or of the cohort (the board), one server definition
 * (toolkit.brokers.price_figures_sql): `priced` carry a first and a last price of
 * the broker's own, `repriced` saw the broker change it at least once (a price
 * cut and restored included, operator ruling 2026-11-24). The share repriced and
 * the plain average change over the priced (an unchanged one counts 0) and over
 * the repriced (operator ruling 2026-11-30) are the server's, each from one
 * property up and NULL only with none (operator ruling 2026-11-30: a small
 * sample is shown with its count, never hidden). */
export interface BrokerPriceFigures {
  priced: number;
  repriced: number;
  repriced_pct: number | null;
  mean_pct: number | null;
  mean_repriced_pct: number | null;
}

/* One figure in words: its value, the count it stands on, and whether that count
 * is under the statistics minimum (shown muted; the board ranks it last). */
export interface BrokerPriceStat {
  value: string;
  n: string;
  small: boolean;
}

/* The three figures, for the dossier's tile and card and the board's cells. */
export function brokerPriceStats(f: BrokerPriceFigures): {
  share: BrokerPriceStat;
  mean: BrokerPriceStat;
  meanRepriced: BrokerPriceStat;
} {
  const small = (n: number) => n > 0 && n < STATS_REGISTRY.min_n;
  return {
    share: {
      value: f.repriced_pct == null ? '—' : fmtPct(f.repriced_pct, { digits: 0 }),
      n: f.priced === 0 ? 'žádná cena k porovnání' : `přeceněno ${fmtCount(f.repriced)} z ${fmtCount(f.priced)}`,
      small: small(f.priced),
    },
    mean: { value: fmtPct(f.mean_pct, { signed: true }), n: `n = ${fmtCount(f.priced)}`, small: small(f.priced) },
    meanRepriced: {
      value: fmtPct(f.mean_repriced_pct, { signed: true }),
      n: `n = ${fmtCount(f.repriced)}`,
      small: small(f.repriced),
    },
  };
}

/* The title a small figure carries, naming why it is muted. */
export const SMALL_SAMPLE_TITLE = `Méně než ${STATS_REGISTRY.min_n} nemovitostí: malý vzorek, v řazení za ostatními.`;

/* The slices the dossier carries, by the status the Nemovitosti figure counts:
 * a property is active while an ad of the broker runs on it. */
export type BrokerPriceScope = 'all' | 'active' | 'inactive';
export const BROKER_PRICE_SCOPES: ReadonlyArray<{ value: BrokerPriceScope; label: string }> = [
  { value: 'all', label: 'Vše' },
  { value: 'active', label: 'Aktivní' },
  { value: 'inactive', label: 'Neaktivní' },
];

/* Both shells' price figures, one slice at a time, starting on Vše (operator
 * ruling 2026-11-23). */
export function useBrokerPriceSlice(figures: Record<BrokerPriceScope, BrokerPriceFigures>) {
  const [scope, setScope] = useState<BrokerPriceScope>('all');
  return { scope, setScope, ...brokerPriceStats(figures[scope]) };
}

export interface BrokerRegionShare extends BrokerCounts {
  geo_id: number;
  name: string | null;
}

export interface BrokerCategoryShare extends BrokerCounts {
  category_main: string | null;
  category_type: string | null;
}

/* One distinct (kind, value) contact across a broker's identities. Admin-only —
 * the dossier omits the whole array for everyone else. */
export interface BrokerContact {
  kind: string;
  value: string;
  sources: string[];
  last_seen_at: string | null;
}

/* GET /brokers/{id} returns identity + memberships + the footprint by region and
 * by category, busiest first (+ the full contact set for an admin) in ONE call;
 * `region_shares[].name` is joined server-side. */
export interface BrokerDossier {
  broker: BrokerPublic;
  memberships: BrokerMembership[];
  region_shares: BrokerRegionShare[];
  categories: BrokerCategoryShare[];
  price_change: Record<BrokerPriceScope, BrokerPriceFigures>;
  contacts?: BrokerContact[];
  pii_masked: boolean;
}

/* The attributed broker for one listing, contact included (migration 419).
 *
 * The contact pair arrives on THIS row now, not from a chained /brokers?ids=
 * lookup: listing_broker_public already joined the same `brokers` row the second
 * call re-read, so the identity and the contact were always one tuple apart.
 * Unlike every other /brokers read, this one is never masked: every signed-in
 * caller gets the values (operator ruling 2026-10-18), NULL = no such channel. */
export interface ListingBroker {
  primary_email: string | null;
  primary_phone: string | null;
  // NULL for a post-Gate-2 (non-sreality) listing. listing_id (migration 343)
  // is the surrogate that's always present — key lookups on it, not this.
  sreality_id: number | null;
  listing_id: number;
  broker_id: number;
  broker_display_name: string | null;
  broker_firm_label: string | null;
}

/* Three distinguishable states for one contact field. Collapsing `masked` into
 * `none` would render "this broker has no phone" for a viewer who simply isn't
 * allowed to see it. */
export type ContactState =
  | { state: 'value'; value: string }
  | { state: 'masked' }
  | { state: 'none' };

export function contactState(
  value: string | null | undefined,
  has: boolean | undefined,
): ContactState {
  if (value) return { state: 'value', value };
  return has ? { state: 'masked' } : { state: 'none' };
}

/* The standard toolkit envelope. `pii_masked` is stamped on every /brokers
 * response, masked or not. `capped` is stamped only by broker_property_ids. */
interface Envelope<T> {
  data: T;
  metadata?: { pii_masked?: boolean; capped?: boolean };
}

/* The `detail` string the /brokers routes send when 404 is an ANSWER ("no such
 * broker"), from api/routes/brokers.py. Status alone is
 * not enough: Railway's edge answers an unrouted domain with 404, a stale
 * VITE_API_BASE_URL 404s every path, and FastAPI 404s a renamed route with a
 * generic "Not Found" — swallowing any of those would put the whole corpus back
 * in the silent "Makléř nenalezen." dark state this module was repointed to end.
 * An unrecognised 404 therefore propagates and the page shows a real error. */
const ANSWERED_404 = /broker not found/;

const isAnsweredNotFound = (err: unknown): boolean =>
  err instanceof ApiError && err.status === 404 && ANSWERED_404.test(err.message);

/* The batch route bounds its input at toolkit.brokers.MAX_BATCH (1000) and
 * answers a 422 rather than a truncated 200 beyond it, so one oversized call
 * would lose EVERY row instead of the overflow. Chunk below the cap. (The GET
 * twin's smaller 200-id slice went with fetchBrokersByIds in W6 — a URL-length
 * bound only a repeated `ids=` querystring ever needed.) */
const POST_ID_BATCH = 1000;

function chunk<T>(xs: ReadonlyArray<T>, size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < xs.length; i += size) out.push(xs.slice(i, i + size));
  return out;
}

export async function searchBrokersByName(
  q: string,
  limit = 12,
): Promise<BrokerPublic[]> {
  const term = q.trim();
  // The route requires a non-empty q; below 2 chars the result is noise anyway.
  if (term.length < 2) return [];
  const r = await apiGet<Envelope<BrokerPublic[]>>(
    '/brokers/search',
    { q: term, limit },
  );
  return r.data ?? [];
}

// Unlike searchBrokersByName, an empty/short query is a valid request here —
// the picker browses the top companies by broker headcount before the operator
// types anything, so no client-side minimum-length short-circuit.
export async function searchBrokerFirms(
  q: string,
  limit = 20,
): Promise<BrokerFirmOption[]> {
  const r = await apiGet<Envelope<BrokerFirmOption[]>>(
    '/brokers/firm-options',
    { q: q.trim() || undefined, limit },
  );
  return r.data ?? [];
}

// The ONE per-ad broker read: every ad of a property page, every ad of every
// card on the pipeline board, each in one round trip, no N+1. Keyed on the
// surrogate `listing_id` (migration 343), NOT sreality_id: a non-sreality ad has a
// NULL sreality_id and a sreality-keyed lookup would silently find nothing. Since
// W6 (migration 419) the row carries the contact pair too. An unattributed ad is
// simply absent from the map.
export async function fetchListingBrokersByIds(
  listingIds: ReadonlyArray<number>,
): Promise<Map<number, ListingBroker>> {
  const out = new Map<number, ListingBroker>();
  for (const slice of chunk(listingIds, POST_ID_BATCH)) {
    const r = await apiPost<Envelope<ListingBroker[]>>(
      '/brokers/by-listings',
      { listing_ids: slice },
    );
    // Inherited from the deleted fetchBrokersByIds twin, and now load-bearing here
    // instead: a 200 with no envelope is an SPA-fallback HTML page or a proxy page,
    // not an empty result. `r.data ?? []` would turn that outage into "not one card
    // on this board has a broker" — the exact silent dark state this module was
    // repointed to end. A genuine `data: []` is a different case and still returns
    // an empty map.
    if (!r?.data) throw new ApiError('malformed /brokers response', 0, r);
    for (const row of r.data) out.set(row.listing_id, row);
  }
  return out;
}

/* MS7: a property's brokers are a list, and nothing stores it. The brokers of
 * its active ads, one entry per person carrying the ads that person advertises
 * (the canonical ad's first, then the ads in the order given); with no active
 * ad, the brokers of all its ads, marked `fromInactive`. An unattributed ad adds
 * nothing. The property page (both shells) and the pipeline board read a
 * property's brokers through this, and nothing else; the card quotes each ad's
 * reference off the ad rows kept here, so no second read exists. */
export type BrokerAd = { id: number; is_active: boolean };
export type BrokerWithAds<A extends BrokerAd = BrokerAd> = ListingBroker & { ads: A[] };
export interface PropertyBrokers<A extends BrokerAd = BrokerAd> {
  brokers: BrokerWithAds<A>[];
  fromInactive: boolean;
}

export function propertyBrokers<A extends BrokerAd>(
  ads: ReadonlyArray<A>,
  byListing: ReadonlyMap<number, ListingBroker>,
  canonicalId: number | null,
): PropertyBrokers<A> {
  const active = ads.filter((a) => a.is_active);
  const fromInactive = active.length === 0;
  const pool = fromInactive ? ads : active;
  const ordered = [
    ...pool.filter((a) => a.id === canonicalId),
    ...pool.filter((a) => a.id !== canonicalId),
  ];
  const seen = new Map<number, BrokerWithAds<A>>();
  const brokers: BrokerWithAds<A>[] = [];
  for (const ad of ordered) {
    const b = byListing.get(ad.id);
    if (b == null) continue;
    const row = seen.get(b.broker_id);
    if (row) {
      row.ads.push(ad);
      continue;
    }
    const fresh = { ...b, ads: [ad] };
    seen.set(b.broker_id, fresh);
    brokers.push(fresh);
  }
  return { brokers, fromInactive };
}

/* `fetchBrokersByIds` (GET /brokers?ids=) is DELETED — W6, migration 419.
 *
 * It existed for exactly one job: chase the broker_ids that fetchListingBrokersByIds
 * had just returned and fetch their contact pair. Now listing_broker_public carries
 * primary_email / primary_phone itself, so both former callers — the pipeline board
 * and the property page — read the contact off the row they already have. Re-adding
 * a by-broker_id contact fetcher would recreate the
 * serialized second round trip this wave removed; the route itself is deleted
 * too (#2063: no reader, no traffic). */

export async function fetchBrokerDossier(
  brokerId: number,
): Promise<BrokerDossier | null> {
  try {
    const r = await apiGet<Envelope<Omit<BrokerDossier, 'pii_masked'>>>(
      `/brokers/${brokerId}`,
    );
    // A 200 that carries no envelope is not an empty dossier — it's an HTML
    // SPA-fallback or a proxy page. Spreading it would yield a broker-less object
    // that renders as "Makléř nenalezen." for every id.
    if (!r?.data) throw new ApiError('malformed /brokers response', 0, r);
    // Absent metadata means we can't prove the caller is an admin — assume masked
    // so a missing flag under-promises rather than showing a blank as "no contact".
    return { ...r.data, pii_masked: r.metadata?.pii_masked ?? true };
  } catch (err) {
    if (isAnsweredNotFound(err)) return null;
    throw err;
  }
}

/* The inventory narrowed to one type and one deal (null = every) and Browse's
 * place chips (none = everywhere). */
export interface BrokerInventoryFilter {
  categoryMain: string | null;
  categoryType: string | null;
  districts: ReadonlyArray<DistrictChip>;
}

/* A page of the inventory; the first page also counts the whole selection. */
export interface BrokerPropertiesPage {
  rows: BrokerProperty[];
  nextCursor?: string;
  total: number | null;
}

export const BROKER_PROPERTIES_PAGE = 100;

/* A page of the broker's book, live spells first; `nextCursor` names the next.
 * The place chips travel in Browse's one wire format (districtChipsToCsvParams). */
export async function fetchBrokerProperties(
  brokerId: number,
  { categoryMain, categoryType, districts }: BrokerInventoryFilter,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<BrokerPropertiesPage> {
  const r = await apiGet<Envelope<BrokerProperty[]> & { next_cursor?: string | null }>(
    `/brokers/${brokerId}/properties`,
    {
      category_main: categoryMain ?? undefined,
      category_type: categoryType ?? undefined,
      ...districtChipsToCsvParams(districts),
      cursor: cursor ?? undefined,
    },
    signal,
  );
  if (!r?.data) throw new ApiError('malformed /brokers response', 0, r);
  const total = (r.metadata as { total?: number | null } | undefined)?.total;
  return { rows: r.data, nextCursor: r.next_cursor ?? undefined, total: total ?? null };
}

/* "Byty · prodej": a category row's name on both shells. */
export function categoryShareLabel(c: BrokerCategoryShare): string {
  return [
    c.category_main ? categoryMainLabelPlural(c.category_main) : 'Ostatní',
    c.category_type ? categoryTypeLabel(c.category_type).toLowerCase() : null,
  ].filter(Boolean).join(' · ');
}

/* A broker's properties under the portal rule (MS19): the allowlist behind
 * Browse's brokerId prefilter (lib/queries.ts resolveBrokerPrefilter). The
 * server finds the broker's OWN ads on the portals in the status switch's
 * status (toolkit.brokers.broker_property_ids), so "broker + portal" means one
 * ad satisfies both; the property's own status is applied beside it. Complete up to a large server-side cap, because a truncated
 * allowlist would silently under-plot the map; `capped` is logged, since it
 * essentially never happens.
 *
 * Memoised per (broker, status, portals) for a minute: the list, the count, the
 * map and Stats each resolve the prefilter, and share ONE lookup per view. A
 * failed lookup is dropped from the memo, so the next read retries. */
const BROKER_PROPERTY_IDS_TTL_MS = 60_000;
const brokerPropertyIdsMemo = new Map<string, { at: number; ids: Promise<number[]> }>();

export function fetchBrokerPropertyIds(
  brokerId: number,
  status: ListingStatus,
  portals: readonly string[],
): Promise<number[]> {
  const key = `${brokerId}|${status}|${[...portals].sort().join(',')}`;
  const hit = brokerPropertyIdsMemo.get(key);
  if (hit && Date.now() - hit.at < BROKER_PROPERTY_IDS_TTL_MS) return hit.ids;
  const ids = apiGet<Envelope<number[]>>(
    `/brokers/${brokerId}/property-ids`,
    { status, portal: [...portals] },
  ).then((r) => {
    if (r.metadata?.capped) {
      console.warn(`broker ${brokerId}: property-ids capped — the explore map shows a subset`);
    }
    return r.data ?? [];
  });
  brokerPropertyIdsMemo.set(key, { at: Date.now(), ids });
  ids.catch(() => {
    if (brokerPropertyIdsMemo.get(key)?.ids === ids) brokerPropertyIdsMemo.delete(key);
  });
  return ids;
}
