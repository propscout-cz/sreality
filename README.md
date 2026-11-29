# Sreality rental tracker

Daily scraper for Czech rental listings from [sreality.cz](https://www.sreality.cz),
storing full history in Supabase Postgres (PostGIS) for downstream
rental-yield analysis. A read-only browser UI sits over the same database
for QA and ad-hoc research.

The scraper runs as a scheduled GitHub Action; the API, the realtime worker
and the UI run as three Railway services, each its own project, with their
settings in `.railway/railway.ts`, applied with `scripts/railway_iac_wizard.sh`.
There is no local development requirement. See
[`CLAUDE.md`](./CLAUDE.md) for architectural rules and operational notes.

## Layout

```
migrations/         numbered SQL migrations (applied via Supabase MCP after approval; tracked in this folder as the source of truth)
scraper/            Python package: HTTP client, parser, DB writer, entrypoint
toolkit/            pure-function analytical tools over the schema
api/                FastAPI service exposing the toolkit (deployed to Railway)
frontend/           Vite + React + TS database-browser UI (deployed to Railway as its own project; see frontend/README.md)
tests/              pytest suite
.railway/           Railway settings for the three projects (TypeScript IaC, operator-applied; Node only for the pinned CLI/SDK, never in an image)
.github/workflows/  test.yml (per-push), the walks still on Actions (`*_index_walk.yml`, `scrape_remax.yml`, `scrape_mmreality.yml`; the job runner runs the rest), frontend-build.yml (typecheck + bundle-size guardrail)
```

## Scope

- Apartments, rentals, all of Czech Republic.
- Two-phase scrape: index pages, then per-listing detail.
- Upsert into `listings`; append a row to `listing_snapshots` only when the
  content hash changes; mark unseen listings `is_active=false`.
- Image bytes mirrored to Cloudflare R2 (originally deferred; live since v1.5)
  so listings retain their photos after sreality's CDN expires them.
- Analytical toolkit (`find_comparables`, `verify_listing_freshness`,
  `compare_snapshots`, …) exposed as a FastAPI service, gated by the
  caller's Supabase JWT (one credential; `API_AUTH_OPTIONAL=1` for local dev only).
- Browser UI (`frontend/`) reads directly from the `*_public` views with
  the Supabase anon key. Four pages: Browse (filters + map / stats),
  Listing detail (with snapshot timeline), Region (own RÚIAN-based
  location search at multiple scales — from kraj to street address — with
  per-disposition price-per-m² box plots), Health (scraper-health
  dashboard).

## Status

- [x] Schema applied (migrations 001–014)
- [x] Scraper code (index walk, detail fetch, parse, upsert, snapshot-on-change)
- [x] CI workflows (`test.yml` per push, the sreality walk, hourly on the job runner, drained by the realtime worker, frontend build)
- [x] Image mirroring to Cloudflare R2 with parallel uploads
- [x] Failure tracking (`listing_fetch_failures`) with priority retry and give-up threshold
- [x] Conservative/aggressive run modes
- [x] Locality IDs promoted to typed columns
- [x] Toolkit + FastAPI service deployed to Railway
- [x] Freshness layer (`verify_listing_freshness`, `compare_snapshots`,
      `listing_freshness_checks` audit table)
- [x] API auth (Supabase JWT; the static `API_TOKEN` gate was deleted 2026-10-13)
- [x] `describe_neighborhood` (dispositional/price/condition profile with trend)
- [x] `find_distribution_outliers` (outlier detection with cross-referenced reasons)
- [x] `compute_market_velocity` (TOM stats and trend for a filtered cohort)
- [x] `compute_listing_velocity` (per-listing TOM percentile and fast/typical/slow/stuck classification)
- [x] Estimation runs persisted to `estimation_runs` table; surfaced via `/estimations` endpoints (POST/GET-by-id/list)
- [x] UI foundation: `*_public` read views with `anon`-role grants
- [x] **U1a database browser**: Browse / Listing / Region / Health pages; migrations 011–014 (`browse_stats`, `region_stats`, `health_summary`); deployed to Railway as a second service
- [x] **browse-2 region search + box plots**: Mapy.cz suggest / resolve proxy (replaced by own place search, #2453), single search box at multiple scales (kraj → street), per-disposition price-per-m² box plots replacing the summary table (migration 021)
- [x] **estimation-4 generic URL parser**: source-kind dispatcher routes any listing URL through either the deterministic sreality flow or LLM-driven per-source parsers (bezrealitky, reality.idnes, remax, best-effort generic). 7-day URL→spec cache, Mapy.cz geocoding (deleted, #2454), per-call cost audit in `llm_calls`, daily soft-warn at $5. New `/estimations/preview` endpoint returns the parsed spec without creating a run; `POST /estimations` populates `source_kind` / `parse_confidence` / `parse_confidence_per_field` / `source_html`. *Retired 2026-10-20 (`docs/design/new-property-from-link.md`): a pasted link becomes an ad through `POST /listings/ingest`, and an estimation is always of an ad we hold.*

See [`ROADMAP.md`](./ROADMAP.md) for the long-term plan.

## Frontend

A read-only web UI over the Supabase database, deployed to Railway alongside
the API as a separate service. Reads exclusively via the `*_public` views
with the `anon` key — no service-role credential ever ships to the browser.

Setup notes for developers in [`frontend/README.md`](./frontend/README.md).
The operator should ask Claude for the deployed URL.
