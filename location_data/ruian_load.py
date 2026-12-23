"""Baseline load of the RÚIAN address register into the 01 §3 mirror tables (04 C1.7).

One `registry_version` per LOAD EVENT, composed of both products (00 §12.1): `strukt_ADR`
supplies the pre-joined admin chain, `OB_ADR` the 19 attribute columns incl. PSČ and the
positive-Křovák ordinates. Neither alone is sufficient, and the measured ~8 h 21 m
generation skew between them is handled by COUNTING — a `Kód ADM` present in one and
absent in the other becomes a `registry_load_discrepancies` row, never a silent preference.

Mechanism, in order (04 C1.7):
  1. HEAD-probe the vintage; download both zips and the state SHP boundary pack, hashing as
     they stream. A resume restores them from the R2 archive instead (see below).
  2. Archive all three + a manifest to R2 (04 C1.8) BEFORE staging — an unarchived vintage
     stops being reproducible the moment ČÚZK rotates the directory — then record them.
  3. COPY into per-version UNLOGGED staging relations, no indexes, no constraints.
  4. Index + ANALYZE the staging relations.
  5. Run the blocking assertions AGAINST STAGING (golden point, counts, envelopes).
  6. Merge into the mirror: admin units, streets, address points + change log.
  7. Boundaries for this version (`ruian_boundaries.load_pack`), unchanged units carried.
  8. Rebuild the gazetteer for this version — once, after the pack has named the units.
  9. The completeness assertion: every member stát, okres, obec and KÚ has pip + authoritative.
 10. Publish = flip `is_current` in one short transaction; land the městská část → quarter pairs;
     refresh `rent_map_cells` and `place_facts`.

What is NOT atomic: steps 6-8 write the mirror in place, so a reader keyed on `valid_to IS
NULL` rather than on a pinned registry version sees a staged version's unit, street and
address-point changes before step 10. What is: a registry version becomes current only in
step 10 and only complete — every step is idempotent, so a killed run resumes from its
checkpoint on any later day: it reads the vintage's artifacts back from the R2 archive, never
from ČÚZK (which refreshes the pack in place daily), and refuses if they differ from the
recorded sha256.

CLI:  python -m location_data.ruian_load [--vintage YYYYMMDD] [--dry-run] [--work-dir DIR]
Required: LOCATION_DB_DIRECT_URL or SUPABASE_DB_SESSION_URL, plus the R2_* archive vars.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import logging
import os
import sys
import tempfile
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import psycopg
import requests

from location_data import (
    archive,
    krovak,
    load_assertions,
    loader_db,
    name_index,
    ruian_boundaries,
    ruian_csv,
)
from scraper import db
from location_data.load_assertions import Assertion, PriorLoad, StagingStats

LOG = logging.getLogger("location_data.ruian_load")

# ltree labels are level-prefixed numeric codes, never names — the alphabet is
# [A-Za-z0-9_], so 'Brno-střed' is a syntax error at insert (01 §3.2.1). The prefixes must
# stay stable: closed rows of the retired levels (W7) still carry p, u, s and z.
LABEL_PREFIX: dict[str, str] = {
    "stat": "t",
    "region_soudrznosti": "g",
    "kraj": "k",
    "okres": "o",
    "obec": "b",
    "momc": "m",
    "cast_obce": "c",
    "katastralni_uzemi": "x",
}

# The levels the platform binds, serves or uses as match keys; nothing else is loaded (W7).
# Hierarchy order: parents are upserted before children so parent_id/path always resolve.
LEVEL_ORDER: tuple[str, ...] = (
    "stat", "region_soudrznosti", "kraj", "okres", "obec", "momc", "cast_obce",
    "katastralni_uzemi",
)

MAX_DISCREPANCY_ROWS = 1000
MAX_RETIRE_FRACTION = 0.005

# The pointer swap's statement ceiling. See `publish` for why this phase is the one that
# gets one and the bulk phases do not.
PUBLISH_TIMEOUT_ENV = "LOCATION_REGISTRY_PUBLISH_TIMEOUT_S"
DEFAULT_PUBLISH_TIMEOUT_S = 60

_STAGE_DDL = """
CREATE UNLOGGED TABLE IF NOT EXISTS {adr} (
  kod_adm bigint, obec_kod bigint, obec_nazev text, momc_kod bigint, momc_nazev text,
  cobce_kod bigint, cobce_nazev text, ulice_kod bigint,
  ulice_nazev text, typ_so text, cislo_domovni integer, cislo_orientacni integer,
  znak text, psc text, krovak_y double precision, krovak_x double precision,
  plati_od date, lat double precision, lon double precision);
CREATE UNLOGGED TABLE IF NOT EXISTS {chain} (adm_kod bigint);
CREATE UNLOGGED TABLE IF NOT EXISTS {cobce} (
  cobce_kod bigint, obec_kod bigint, okres_kod bigint, vusc_kod bigint, regsoudr_kod bigint,
  stat_kod bigint);
CREATE UNLOGGED TABLE IF NOT EXISTS {ulice} (ulice_kod bigint, obec_kod bigint);
CREATE UNLOGGED TABLE IF NOT EXISTS {katuz} (katuz_kod bigint, obec_kod bigint);
CREATE UNLOGGED TABLE IF NOT EXISTS {momc} (momc_kod bigint, obec_kod bigint);
CREATE UNLOGGED TABLE IF NOT EXISTS {units} (
  level text, code bigint, name text, name_norm text,
  parent_level text, parent_code bigint, is_placeholder boolean not null default false);
CREATE UNLOGGED TABLE IF NOT EXISTS {streets} (
  code bigint, name text, name_norm text, obec_kod bigint);
"""

_STAGE_INDEXES = """
CREATE INDEX IF NOT EXISTS {adr}_pk ON {adr} (kod_adm);
CREATE INDEX IF NOT EXISTS {chain}_pk ON {chain} (adm_kod);
CREATE INDEX IF NOT EXISTS {units}_pk ON {units} (level, code);
CREATE INDEX IF NOT EXISTS {streets}_pk ON {streets} (code);
"""

# The mirror columns compared to decide "did this address point change?".
_AP_COLUMNS = (
    "obec_unit_id", "obec_kod", "momc_unit_id", "cast_obce_unit_id", "cast_obce_kod", "street_id",
    "ulice_kod", "typ_so", "cislo_domovni", "cislo_orientacni", "znak_orientacniho", "psc",
    "krovak_y_positive", "krovak_x_positive", "geom", "plati_od",
)


@dataclass(frozen=True, slots=True)
class Staging:
    adr: str
    chain: str
    cobce: str
    ulice: str
    katuz: str
    momc: str
    units: str
    streets: str
    diff: str

    @classmethod
    def for_version(cls, version_id: int) -> Staging:
        s = f"_v{version_id}"
        return cls(
            adr=f"ruian_stage_adr{s}", chain=f"ruian_stage_chain{s}",
            cobce=f"ruian_stage_cobce{s}", ulice=f"ruian_stage_ulice{s}",
            katuz=f"ruian_stage_katuz{s}",
            momc=f"ruian_stage_momc{s}", units=f"ruian_stage_units{s}",
            streets=f"ruian_stage_streets{s}", diff=f"ruian_stage_diff{s}",
        )

    def names(self) -> dict[str, str]:
        return {
            "adr": self.adr, "chain": self.chain, "cobce": self.cobce, "ulice": self.ulice,
            "katuz": self.katuz, "momc": self.momc, "units": self.units,
            "streets": self.streets, "diff": self.diff,
        }


# ---------- version bookkeeping ----------


def version_label(vintage: datetime.date) -> str:
    return f"ruian:{vintage.isoformat()}"


def artifact_mismatches(
    stored_sha: dict[str, str] | None,
    stored_bytes: dict[str, int] | None,
    artifacts: dict[str, ruian_csv.Artifact],
) -> dict[str, dict[str, object]]:
    """Artefacts whose bytes differ from what the vintage's version row recorded — the
    record is never rewritten, or the version would be unreproducible and its assertions
    unauditable."""
    sha, size = dict(stored_sha or {}), dict(stored_bytes or {})
    out: dict[str, dict[str, object]] = {}
    for name, artifact in artifacts.items():
        previous_sha, previous_bytes = sha.get(name), size.get(name)
        if previous_sha and previous_sha != artifact.sha256:
            out[name] = {"stored_sha256": previous_sha, "fetched_sha256": artifact.sha256}
        elif previous_bytes is not None and int(previous_bytes) != artifact.bytes:
            out[name] = {"stored_bytes": int(previous_bytes), "fetched_bytes": artifact.bytes}
    return out


@dataclass(frozen=True, slots=True)
class Recorded:
    """This vintage's `registry_versions` row as a dispatch finds it: the artifact maps are
    what a resume restores and verifies against."""

    id: int
    is_current: bool
    urls: dict[str, str]
    sha256: dict[str, str]
    bytes: dict[str, int]
    etag: dict[str, str | None]
    last_modified: dict[str, str | None]


def recorded_version(conn: psycopg.Connection, label: str) -> Recorded | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, is_current, artifact_urls, artifact_sha256, artifact_bytes, "
            "artifact_etag, artifact_last_modified FROM registry_versions WHERE label = %s",
            (label,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return Recorded(int(row[0]), bool(row[1]), *(dict(m or {}) for m in row[2:]))


def refuse_changed_artifacts(
    conn: psycopg.Connection,
    recorded: Recorded,
    artifacts: dict[str, ruian_csv.Artifact],
    label: str,
) -> None:
    """A resume restores the artifacts from the R2 archive, so they can only differ from
    the recorded sha256 if the archive itself changed. Refuse rather than build the rest
    of the version from other bytes than it was started from."""
    mismatches = artifact_mismatches(recorded.sha256, recorded.bytes, artifacts)
    if mismatches:
        loader_db.abort(
            conn, recorded.id,
            reason="archive_corrupt",
            detail={
                "assertion": "artifact_bytes_are_immutable",
                "label": label,
                "artifacts": mismatches,
                "hint": "the R2 archive no longer holds the bytes this version recorded; "
                        "it stays staged (unpublished)",
            },
        )


def create_version(
    conn: psycopg.Connection,
    vintage: datetime.date,
    artifacts: dict[str, ruian_csv.Artifact],
    proj: dict[str, str],
    *,
    archive_keys: dict[str, str] | None = None,
) -> int:
    """The (not yet current) `registry_versions` row for this load event, recording its
    artifacts and their archive keys. Only a first dispatch creates it; a resume reads it."""
    urls: dict[str, str] = {name: a.url for name, a in artifacts.items()}
    urls.update(archive_keys or {})
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO registry_versions
                   (label, kind, source, source_date, artifact_urls, artifact_bytes,
                    artifact_sha256, artifact_etag, artifact_last_modified,
                    proj_version, proj_pipeline, is_current)
            VALUES (%s, 'baseline', 'vdp', %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb,
                    %s::jsonb, %s, %s, false)
            RETURNING id
            """,
            (
                version_label(vintage), vintage, json.dumps(urls),
                json.dumps({name: a.bytes for name, a in artifacts.items()}),
                json.dumps({name: a.sha256 for name, a in artifacts.items()}),
                json.dumps({name: a.etag for name, a in artifacts.items()}),
                json.dumps({name: a.last_modified for name, a in artifacts.items()}),
                proj["proj_version"], proj["proj_pipeline"],
            ),
        )
        return int(cur.fetchone()[0])


def prior_load(
    conn: psycopg.Connection, *, exclude_version_id: int | None = None,
) -> PriorLoad | None:
    """Statistics of the last successfully published baseline — every growth-sensitive
    assertion is anchored to it, never to a 2026 constant (04 §4.5.3).

    `exclude_version_id` keeps a version from anchoring its own assertions to its own
    counts."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT row_counts, proj_pipeline
              FROM registry_versions
             WHERE is_current AND kind = 'baseline'
               AND (%(exclude)s::bigint IS NULL OR id <> %(exclude)s::bigint)
             LIMIT 1
            """,
            {"exclude": exclude_version_id},
        )
        row = cur.fetchone()
    if row is None:
        return None
    counts, pipeline = dict(row[0] or {}), row[1]
    if "address_points" not in counts:
        return None
    return PriorLoad(
        row_count=int(counts["address_points"]),
        missing_psc=int(counts.get("missing_psc", 0)),
        missing_coords=int(counts.get("missing_coords", 0)),
        krovak_y_min=float(counts.get("krovak_y_min", krovak.MEASURED_Y_ENVELOPE[0])),
        krovak_y_max=float(counts.get("krovak_y_max", krovak.MEASURED_Y_ENVELOPE[1])),
        krovak_x_min=float(counts.get("krovak_x_min", krovak.MEASURED_X_ENVELOPE[0])),
        krovak_x_max=float(counts.get("krovak_x_max", krovak.MEASURED_X_ENVELOPE[1])),
        discrepancies=int(counts.get("product_skew", 0)),
        proj_pipeline=pipeline,
    )


# ---------- staging ----------


def create_staging(conn: psycopg.Connection, stage: Staging) -> None:
    with conn.cursor() as cur:
        cur.execute(_STAGE_DDL.format(**stage.names()))


def truncate_staging(conn: psycopg.Connection, stage: Staging) -> None:
    with conn.cursor() as cur:
        for table in (stage.adr, stage.chain, stage.cobce, stage.ulice, stage.katuz,
                      stage.momc, stage.units, stage.streets):
            cur.execute(f"TRUNCATE {table}")


def drop_staging(conn: psycopg.Connection, stage: Staging) -> None:
    with conn.cursor() as cur:
        for table in stage.names().values():
            cur.execute(f"DROP TABLE IF EXISTS {table}")


def copy_address_points(
    conn: psycopg.Connection,
    stage: Staging,
    zip_path: Path,
    *,
    limit: int | None = None,
) -> dict[str, int]:
    """COPY the OB_ADR product into staging, converting Křovák -> WGS84 in Python via the
    ONE audited function (krovak.krovak_positive_to_wgs84). The 4326 column is then built
    with the immutable ST_SetSRID(ST_MakePoint(lon,lat),4326), never ST_Transform — whose
    pipeline choice is implicit and can move every coordinate by ~1 m on a PROJ upgrade."""
    bad: list[tuple[int, str, str]] = []
    rows = 0
    with conn.cursor() as cur:
        with cur.copy(
            f"COPY {stage.adr} (kod_adm, obec_kod, obec_nazev, momc_kod, momc_nazev, "
            "cobce_kod, cobce_nazev, ulice_kod, ulice_nazev, typ_so, "
            "cislo_domovni, cislo_orientacni, znak, psc, krovak_y, krovak_x, plati_od, "
            "lat, lon) FROM STDIN"
        ) as copy:
            for row in ruian_csv.iter_address_points(
                zip_path, on_bad_coordinate=lambda k, y, x: bad.append((k, y, x))
            ):
                lat = lon = None
                if row.krovak is not None:
                    try:
                        point = krovak.krovak_positive_to_wgs84(row.krovak)
                        lat, lon = point.lat, point.lon
                    except krovak.KrovakSignError:
                        # Counted, not raised: one poisoned row must not kill a 3 M-row
                        # COPY, and the missing-coordinate assertion is the real control.
                        bad.append((row.kod_adm, str(row.krovak.y), str(row.krovak.x)))
                copy.write_row((
                    row.kod_adm, row.obec_kod, row.obec_nazev, row.momc_kod, row.momc_nazev,
                    row.cast_obce_kod, row.cast_obce_nazev,
                    row.ulice_kod, row.ulice_nazev, row.typ_so, row.cislo_domovni,
                    row.cislo_orientacni, row.znak_orientacniho, row.psc,
                    row.krovak.y if row.krovak else None,
                    row.krovak.x if row.krovak else None,
                    row.plati_od, lat, lon,
                ))
                rows += 1
                if limit is not None and rows >= limit:
                    break
    if bad:
        LOG.warning("RUIAN %d rows carried out-of-envelope ordinates, e.g. %s", len(bad), bad[:3])
    return {"staged_address_points": rows, "bad_ordinates": len(bad)}


def _copy_strukt_member(
    conn: psycopg.Connection, table: str, read: tuple[str, ...], zip_path: Path, key: str,
) -> int:
    """COPY the named CSV columns, staged under their lower-cased header: the member's whole
    header is still checked (`iter_strukt`), staging keeps only what the load reads."""
    _, header = ruian_csv.STRUKT_MEMBERS[key]
    picks = [header.index(name) for name in read]
    columns = ", ".join(name.lower() for name in read)
    rows = 0
    with conn.cursor() as cur:
        with cur.copy(f"COPY {table} ({columns}) FROM STDIN") as copy:
            for row in ruian_csv.iter_strukt(zip_path, key):
                copy.write_row(tuple(int(row[i]) if row[i] else None for i in picks))
                rows += 1
    return rows


def copy_strukt(conn: psycopg.Connection, stage: Staging, zip_path: Path) -> dict[str, int]:
    counts = {
        "staged_chain": _copy_strukt_member(conn, stage.chain, ("ADM_KOD",), zip_path, "chain"),
        "staged_cast_obce": _copy_strukt_member(
            conn, stage.cobce,
            ("COBCE_KOD", "OBEC_KOD", "OKRES_KOD", "VUSC_KOD", "REGSOUDR_KOD", "STAT_KOD"),
            zip_path, "cast_obce"),
        "staged_ulice": _copy_strukt_member(
            conn, stage.ulice, ("ULICE_KOD", "OBEC_KOD"), zip_path, "ulice"),
        "staged_katastr": _copy_strukt_member(
            conn, stage.katuz, ("KATUZ_KOD", "OBEC_KOD"), zip_path, "katastr"),
    }
    momc = ("MOMC_KOD", "OBEC_KOD")
    counts["staged_momc"] = (
        _copy_strukt_member(conn, stage.momc, momc, zip_path, "momc_statutarni")
        + _copy_strukt_member(conn, stage.momc, momc, zip_path, "momc_praha")
    )
    return counts


def index_staging(conn: psycopg.Connection, stage: Staging) -> None:
    with conn.cursor() as cur:
        cur.execute(_STAGE_INDEXES.format(**stage.names()))
        for table in (stage.adr, stage.chain, stage.cobce, stage.ulice, stage.katuz,
                      stage.momc):
            cur.execute(f"ANALYZE {table}")


# ---------- assertions ----------


def gather_stats(conn: psycopg.Connection, stage: Staging) -> StagingStats:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT count(*), count(*) FILTER (WHERE psc IS NULL OR psc = ''),
                   count(*) FILTER (WHERE lat IS NULL OR lon IS NULL),
                   min(krovak_y), max(krovak_y), min(krovak_x), max(krovak_x),
                   min(lat), max(lat), min(lon), max(lon)
              FROM {stage.adr}
            """
        )
        (rows, missing_psc, missing_coords, y_min, y_max, x_min, x_max,
         lat_min, lat_max, lon_min, lon_max) = cur.fetchone()
        cur.execute(f"SELECT lat, lon FROM {stage.adr} WHERE kod_adm = %s",
                    (krovak.GOLDEN_KOD_ADM,))
        golden = cur.fetchone()
        cur.execute(
            f"""
            SELECT count(*) FILTER (WHERE c.adm_kod IS NULL),
                   (SELECT count(*) FROM {stage.chain} c2
                     WHERE NOT EXISTS (SELECT 1 FROM {stage.adr} a2 WHERE a2.kod_adm = c2.adm_kod))
              FROM {stage.adr} a LEFT JOIN {stage.chain} c ON c.adm_kod = a.kod_adm
            """
        )
        only_in_adr, only_in_chain = cur.fetchone()
    distance = None
    if golden is not None and golden[0] is not None:
        distance = krovak.golden_point_error_m(float(golden[0]), float(golden[1]))
    return StagingStats(
        row_count=int(rows), missing_psc=int(missing_psc), missing_coords=int(missing_coords),
        golden_distance_m=distance,
        krovak_y_min=y_min, krovak_y_max=y_max, krovak_x_min=x_min, krovak_x_max=x_max,
        lat_min=lat_min, lat_max=lat_max, lon_min=lon_min, lon_max=lon_max,
        only_in_adr=int(only_in_adr), only_in_chain=int(only_in_chain),
    )


def stats_to_counts(stats: StagingStats) -> dict[str, object]:
    return {
        "address_points": stats.row_count,
        "missing_psc": stats.missing_psc,
        "missing_coords": stats.missing_coords,
        "krovak_y_min": stats.krovak_y_min,
        "krovak_y_max": stats.krovak_y_max,
        "krovak_x_min": stats.krovak_x_min,
        "krovak_x_max": stats.krovak_x_max,
        "product_skew": stats.only_in_adr + stats.only_in_chain,
        "golden_point_error_m": stats.golden_distance_m,
    }


def report(assertions: list[Assertion]) -> None:
    for item in assertions:
        LOG.log(
            logging.INFO if item.ok else logging.ERROR,
            "ASSERT %s %s expected=%s actual=%s",
            item.name, "ok" if item.ok else f"FAILED[{item.route}]", item.expected, item.actual,
        )


def record_product_skew(conn: psycopg.Connection, version_id: int, stage: Staging) -> None:
    """A `Kód ADM` in one product and not the other is expected in small numbers because
    of the ~8 h 21 m generation skew — counted, never resolved by preferring a product."""
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO registry_load_discrepancies
                   (registry_version_id, entity_kind, entity_code, discrepancy, detail)
            SELECT %s, 'adresni_misto'::ruian_level, a.kod_adm,
                   'present_in_ob_adr_absent_in_strukt', '{{}}'::jsonb
              FROM {stage.adr} a
             WHERE NOT EXISTS (SELECT 1 FROM {stage.chain} c WHERE c.adm_kod = a.kod_adm)
             LIMIT %s
            ON CONFLICT DO NOTHING
            """,
            (version_id, MAX_DISCREPANCY_ROWS),
        )
        cur.execute(
            f"""
            INSERT INTO registry_load_discrepancies
                   (registry_version_id, entity_kind, entity_code, discrepancy, detail)
            SELECT %s, 'adresni_misto'::ruian_level, c.adm_kod,
                   'present_in_strukt_absent_in_ob_adr', '{{}}'::jsonb
              FROM {stage.chain} c
             WHERE NOT EXISTS (SELECT 1 FROM {stage.adr} a WHERE a.kod_adm = c.adm_kod)
             LIMIT %s
            ON CONFLICT DO NOTHING
            """,
            (version_id, MAX_DISCREPANCY_ROWS),
        )


# ---------- admin units ----------


def _fetch(conn: psycopg.Connection, sql: str) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


def staged_obec_okres(conn: psycopg.Connection, stage: Staging) -> dict[int, int | None]:
    """Every staged obec with the CSV chain's okres (NULL for Praha since RÚIAN 3.4.1)."""
    return dict(_fetch(conn, f"SELECT DISTINCT obec_kod, okres_kod FROM {stage.cobce} "
                             "WHERE obec_kod IS NOT NULL"))


def build_unit_rows(conn: psycopg.Connection, stage: Staging, obec_okres: Mapping[int, int]) -> int:
    """Derive one row per admin unit from staging and COPY it into the unit staging table.

    Names are normalized in Python (unaccent is STABLE — 01 §0.4) so `name_norm` has ONE
    definition shared with the gazetteer rebuild. Levels the CSV family carries no name
    for (stát, region soudržnosti, kraj, okres, katastrální území) get the code as a
    placeholder name; the boundary pack (C4) fills them from its DBF, and the gazetteer skips
    any unit still named after its code.

    An obec's okres is the pack's (`ruian_boundaries.pack_okres`), never the CSV chain's, so okres
    is a full partition, Praha's 9999 included; `okres_partition` has already refused any gap.
    """
    names: dict[str, dict[int, str]] = defaultdict(dict)
    for level, column, code_column in (
        ("obec", "obec_nazev", "obec_kod"),
        ("momc", "momc_nazev", "momc_kod"),
        ("cast_obce", "cobce_nazev", "cobce_kod"),
    ):
        for code, name in _fetch(
            conn,
            f"SELECT DISTINCT {code_column}, {column} FROM {stage.adr} "
            f"WHERE {code_column} IS NOT NULL AND {column} IS NOT NULL",
        ):
            names[level].setdefault(int(code), name)

    rows: dict[tuple[str, int], tuple[str, int | None]] = {}

    def add(level: str, code: int | None, parent_level: str | None, parent_code: int | None) -> None:
        if code is None:
            return
        key = (level, int(code))
        if key in rows and rows[key][1] is not None:
            return
        rows[key] = (parent_level or "", parent_code)

    for cobce, obec, vusc, region, stat in _fetch(
        conn,
        f"SELECT DISTINCT cobce_kod, obec_kod, vusc_kod, regsoudr_kod, stat_kod "
        f"FROM {stage.cobce} WHERE obec_kod IS NOT NULL",
    ):
        okres = obec_okres[int(obec)]
        add("stat", stat, None, None)
        add("region_soudrznosti", region, "stat", stat)
        add("kraj", vusc, "region_soudrznosti", region)
        add("okres", okres, "kraj", vusc)
        add("obec", obec, "okres", okres)
        add("cast_obce", cobce, "obec", obec)

    for momc, obec in _fetch(conn, f"SELECT DISTINCT momc_kod, obec_kod FROM {stage.momc}"):
        add("momc", momc, "obec", obec)

    for katuz, obec in _fetch(conn, f"SELECT DISTINCT katuz_kod, obec_kod FROM {stage.katuz}"):
        add("katastralni_uzemi", katuz, "obec", obec)

    with conn.cursor() as cur:
        cur.execute(f"TRUNCATE {stage.units}")
        with cur.copy(
            f"COPY {stage.units} (level, code, name, name_norm, parent_level, parent_code, "
            "is_placeholder) FROM STDIN"
        ) as copy:
            for (level, code), (parent_level, parent_code) in rows.items():
                real_name = names.get(level, {}).get(code)
                name = real_name or str(code)
                copy.write_row((
                    level, code, name, name_index.normalize_name(name),
                    parent_level or None, parent_code, real_name is None,
                ))
    return len(rows)


# The SCD-2 close predicate, stated once and mirrored by `unit_needs_new_version` (which is
# what the regression test exercises — CI has no Postgres).
#
# `is_placeholder` is the whole point: the CSV family carries no name for stát, region
# soudržnosti, kraj, okres or katastrální území, so those rows stage as their own code and the boundary pack (C4) upgrades them to the real name afterwards. Comparing a
# staged PLACEHOLDER against the upgraded mirror name would close and re-open every one of
# those units on every monthly baseline, rewriting the tree and reverting the name.
_UNIT_CHANGED = (
    "((NOT s.is_placeholder AND u.name IS DISTINCT FROM s.name) "
    "OR u.parent_id IS DISTINCT FROM p.id)"
)

# The name a staged row must land with: a placeholder never overwrites a name the mirror
# already knows, so a parent-driven close+reopen carries the upgraded name forward.
_UNIT_NAME = "CASE WHEN s.is_placeholder THEN coalesce(prev.name, s.name) ELSE s.name END"
_UNIT_NAME_NORM = (
    "CASE WHEN s.is_placeholder THEN coalesce(prev.name_norm, s.name_norm) "
    "ELSE s.name_norm END"
)


def unit_needs_new_version(
    *,
    mirror_name: str,
    mirror_parent_id: int | None,
    staged_name: str,
    staged_is_placeholder: bool,
    staged_parent_id: int | None,
) -> bool:
    """Python mirror of `_UNIT_CHANGED` — same rule, testable without a database."""
    if mirror_parent_id != staged_parent_id:
        return True
    return not staged_is_placeholder and mirror_name != staged_name


def resolve_unit_name(
    *, staged_name: str, staged_is_placeholder: bool, previous_name: str | None,
) -> str:
    """Python mirror of `_UNIT_NAME`."""
    if staged_is_placeholder and previous_name:
        return previous_name
    return staged_name


# An open unit the staged CSVs no longer list: ČÚZK abolished it (#2772). Left open it stays in
# the gazetteer and in every count of a town's open units for ever. The units phase only COUNTS
# them (`refuse_mass_unit_retire`); `close_units_gone` closes them after the pointer swap, so no
# reader loses a code while the previous version is still the served one.
_UNIT_GONE = (
    "u.valid_to IS NULL AND u.valid_from < %(d)s AND NOT EXISTS ("
    "SELECT 1 FROM {units} s WHERE s.level = u.level::text AND s.code = u.code)"
)

# A real month abolishes a handful of units; a cut or partial CSV loses a level's worth. The floor
# keeps one abolished městská část or okres (0.5 % of 142 or of 77 is under one) from stopping
# every later load until a code change.
MAX_UNIT_RETIRE_FLOOR = 3


# The dedup engine reads each block of its scope through that unit's OPEN row and stops every pass
# on a block the registry cannot place (`RT_SCOPE_PARENT_OBEC_SQL`). So a dropped unit that a
# live scope still names stops THIS load before the mirror moves: the scope is corrected first,
# and the next load closes the unit. Both scope rows spell a block as level and code.
_GONE_UNITS_IN_SCOPE_SQL = """
WITH scoped AS (
  SELECT CASE split_part(b, ':', 1) WHEN 'town' THEN 'obec' WHEN 'quarter' THEN 'cast_obce'
                                    ELSE 'okres' END AS level,
         split_part(b, ':', 2)::bigint AS code
    FROM app_settings a, jsonb_array_elements_text(a.value -> 'blocks') b
   WHERE a.key = 'autodedup_apply_scope' AND jsonb_typeof(a.value -> 'blocks') = 'array'
     AND b ~ '^(town|quarter|district):[0-9]+$'
  UNION
  SELECT e ->> 'grain', (e ->> 'code')::bigint
    FROM autodedup.settings r, jsonb_array_elements(r.value) e
   WHERE r.key LIKE 'rt\_scope:%%' AND jsonb_typeof(r.value) = 'array'
     AND e ->> 'code' ~ '^[0-9]+$'
)
SELECT u.level::text, u.code
  FROM ruian_admin_units u
  JOIN scoped c ON c.level = u.level::text AND c.code = u.code
 WHERE u.level::text = ANY(%(levels)s) AND {gone}
 ORDER BY 1, 2
"""


def refuse_mass_unit_retire(conn: psycopg.Connection, stage: Staging, version_id: int,
                            source_date: datetime.date) -> None:
    """Abort before the mirror moves when a level would lose more of its open units than
    `MAX_UNIT_RETIRE_FLOOR` and `MAX_RETIRE_FRACTION` both allow, or when a unit the CSVs
    dropped is still a block of a dedup scope."""
    gone = _UNIT_GONE.format(units=stage.units)
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT u.level::text, count(*) FILTER (WHERE {gone}),
                   count(*) FILTER (WHERE u.valid_to IS NULL)
              FROM ruian_admin_units u
             WHERE u.level::text = ANY(%(levels)s)
             GROUP BY 1 ORDER BY 1
            """,
            {"d": source_date, "levels": list(LEVEL_ORDER)},
        )
        counts = cur.fetchall() or []
    over = {level: {"gone": int(lost), "live": int(live)} for level, lost, live in counts
            if lost > max(MAX_UNIT_RETIRE_FLOOR, live * MAX_RETIRE_FRACTION)}
    if over:
        loader_db.abort(
            conn, version_id,
            reason="unit_retire_fraction",
            detail={
                "assertion": "units_absent_from_baseline",
                "expected": f"<= {MAX_UNIT_RETIRE_FLOOR} or {MAX_RETIRE_FRACTION:.3%} "
                            "of a level's open units",
                "actual": over,
                "staging": stage.units,
            },
        )
    with conn.cursor() as cur:
        cur.execute(_GONE_UNITS_IN_SCOPE_SQL.format(gone=gone),
                    {"d": source_date, "levels": list(LEVEL_ORDER)})
        scoped = [f"{level}:{code}" for level, code in cur.fetchall() or []]
    if scoped:
        loader_db.abort(
            conn, version_id,
            reason="unit_in_dedup_scope",
            detail={
                "assertion": "dropped_units_outside_dedup_scope",
                "expected": "no unit the CSVs dropped is a block of autodedup_apply_scope or rt_scope",
                "actual": scoped,
                "staging": stage.units,
            },
        )


# Every unit the version's CSVs list carries `last_version_id` = the version (`upsert_units`), so an
# open row of a loaded level left behind it is one the CSVs dropped. `last_version_id` stays the
# last version that held it.
_CLOSE_GONE_UNITS_SQL = """
UPDATE ruian_admin_units u
   SET valid_to = v.source_date
  FROM registry_versions v
 WHERE v.id = %(v)s AND u.level::text = ANY(%(levels)s)
   AND u.valid_to IS NULL AND u.last_version_id < v.id AND u.valid_from < v.source_date
RETURNING u.level::text, u.code
"""


def close_units_gone(conn: psycopg.Connection, version_id: int) -> list[tuple[str, int]]:
    with conn.cursor() as cur:
        cur.execute(_CLOSE_GONE_UNITS_SQL, {"v": version_id, "levels": list(LEVEL_ORDER)})
        closed = sorted((str(level), int(code)) for level, code in cur.fetchall() or [])
    for level, code in closed:
        LOG.warning("RUIAN %s %s left the CSVs and is closed", level, code)
    return closed


def upsert_units(conn: psycopg.Connection, stage: Staging, version_id: int,
                 source_date: datetime.date) -> None:
    """SCD-2 per level: close a row whose real name or parent changed, open the replacement,
    and touch `last_version_id` on everything still present."""
    refuse_mass_unit_retire(conn, stage, version_id, source_date)
    params = {"v": version_id, "d": source_date}
    for level in LEVEL_ORDER:
        prefix = LABEL_PREFIX[level]
        with conn.cursor() as cur, conn.transaction():
            cur.execute(
                f"""
                UPDATE ruian_admin_units u
                   SET valid_to = %(d)s, last_version_id = %(v)s
                  FROM {stage.units} s
             LEFT JOIN ruian_admin_units p
                    ON p.valid_to IS NULL AND p.level::text = s.parent_level
                   AND p.code = s.parent_code
                 WHERE s.level = %(lvl)s AND u.level::text = %(lvl)s AND u.code = s.code
                   AND u.valid_to IS NULL AND u.valid_from < %(d)s
                   AND {_UNIT_CHANGED}
                """,
                {**params, "lvl": level},
            )
            cur.execute(
                f"""
                INSERT INTO ruian_admin_units
                       (level, code, name, name_norm, parent_id, path,
                        valid_from, first_version_id, last_version_id)
                SELECT %(lvl)s::ruian_level, s.code, {_UNIT_NAME}, {_UNIT_NAME_NORM}, p.id,
                       (coalesce(p.path::text || '.', '')
                        || %(prefix)s::text || s.code::text)::ltree,
                       %(d)s, %(v)s, %(v)s
                  FROM {stage.units} s
             LEFT JOIN ruian_admin_units p
                    ON p.valid_to IS NULL AND p.level::text = s.parent_level
                   AND p.code = s.parent_code
        LEFT JOIN LATERAL (
                     SELECT c.name, c.name_norm FROM ruian_admin_units c
                      WHERE c.level::text = %(lvl)s AND c.code = s.code
                        AND c.name <> c.code::text
                      ORDER BY c.valid_from DESC, c.id DESC
                      LIMIT 1) prev ON true
                 WHERE s.level = %(lvl)s
                   AND NOT EXISTS (
                         SELECT 1 FROM ruian_admin_units u
                          WHERE u.level::text = %(lvl)s AND u.code = s.code
                            AND u.valid_to IS NULL)
                ON CONFLICT (level, code, valid_from) DO NOTHING
                """,
                {**params, "lvl": level, "prefix": prefix},
            )
            cur.execute(
                f"""
                UPDATE ruian_admin_units u SET last_version_id = %(v)s
                  FROM {stage.units} s
                 WHERE s.level = %(lvl)s AND u.level::text = %(lvl)s AND u.code = s.code
                   AND u.valid_to IS NULL AND u.last_version_id <> %(v)s
                """,
                {**params, "lvl": level},
            )


def upsert_relations(conn: psycopg.Connection, stage: Staging, version_id: int) -> None:
    """The one non-tree edge (01 §3.2): a katastrální území can straddle obec boundaries, so it
    is stored explicitly."""
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO ruian_admin_unit_relations
                   (from_id, to_id, relation_type, registry_version_id)
            SELECT DISTINCT k.id, o.id, 'katastr_in_obec', %s
              FROM {stage.katuz} t
              JOIN ruian_admin_units k ON k.valid_to IS NULL AND k.level='katastralni_uzemi'
                                      AND k.code=t.katuz_kod
              JOIN ruian_admin_units o ON o.valid_to IS NULL AND o.level='obec'
                                      AND o.code=t.obec_kod
            ON CONFLICT DO NOTHING
            """,
            (version_id,),
        )


# A městská část's quarters are the části its open doors stand in (#2380: no polygon, no share). A load re-points doors
# in place while it closes and reopens units, so a door may hold either row of one: both ends go door -> row -> stable
# CODE -> the row that is a MEMBER of this version (ruian_boundaries' predicate), the row its name index names, even
# while a later version sits staged (the doors themselves are unversioned: as the last load left them). The type
# reads `<from>_<to>`, not `katastr_in_obec`'s `<from>_in_<to>`: a quarter can straddle two městské části, so neither
# contains the other (#2461's zsj pairs follow it).
_MOMC_QUARTERS_SQL = """
INSERT INTO ruian_admin_unit_relations (from_id, to_id, relation_type, registry_version_id)
SELECT DISTINCT m.id, q.id, 'momc_cast_obce', %(v)s::bigint
  FROM (SELECT DISTINCT momc_unit_id, cast_obce_unit_id FROM ruian_address_points WHERE valid_to IS NULL) d
  JOIN ruian_admin_units dm ON dm.id = d.momc_unit_id
  JOIN ruian_admin_units dq ON dq.id = d.cast_obce_unit_id
  JOIN ruian_admin_units m ON m.level = 'momc' AND m.code = dm.code
   AND m.first_version_id <= %(v)s::bigint AND m.last_version_id >= %(v)s::bigint
   AND (m.valid_to IS NULL OR m.last_version_id > %(v)s::bigint)
  JOIN ruian_admin_units q ON q.level = 'cast_obce' AND q.code = dq.code
   AND q.first_version_id <= %(v)s::bigint AND q.last_version_id >= %(v)s::bigint
   AND (q.valid_to IS NULL OR q.last_version_id > %(v)s::bigint)
ON CONFLICT DO NOTHING
"""


def write_momc_quarters(conn: psycopg.Connection, version_id: int) -> int:
    """Own place search's shortcut rows (#2450): each městská část's quarters at this version, from its open doors."""
    with conn.cursor() as cur:
        cur.execute(_MOMC_QUARTERS_SQL, {"v": version_id})
        landed = cur.rowcount
    LOG.info("RUIAN momc quarter pairs version=%s new=%d", version_id, landed)
    return landed


def upsert_streets(conn: psycopg.Connection, stage: Staging, version_id: int,
                   source_date: datetime.date) -> int:
    """Streets, SCD-2 like units. Names normalized in Python with the street-word rule."""
    rows = _fetch(
        conn,
        f"""
        SELECT a.ulice_kod, min(a.ulice_nazev), min(coalesce(u.obec_kod, a.obec_kod))
          FROM {stage.adr} a
     LEFT JOIN {stage.ulice} u ON u.ulice_kod = a.ulice_kod
         WHERE a.ulice_kod IS NOT NULL AND a.ulice_nazev IS NOT NULL
      GROUP BY a.ulice_kod
        """,
    )
    with conn.cursor() as cur:
        cur.execute(f"TRUNCATE {stage.streets}")
        with cur.copy(
            f"COPY {stage.streets} (code, name, name_norm, obec_kod) FROM STDIN"
        ) as copy:
            for code, name, obec_kod in rows:
                copy.write_row(
                    (code, name, name_index.normalize_street_name(name), obec_kod)
                )
    params = {"v": version_id, "d": source_date}
    with conn.cursor() as cur, conn.transaction():
        cur.execute(f"ANALYZE {stage.streets}")
        cur.execute(
            f"""
            UPDATE ruian_streets t SET valid_to = %(d)s, last_version_id = %(v)s
              FROM {stage.streets} s
         LEFT JOIN ruian_admin_units o
                ON o.valid_to IS NULL AND o.level = 'obec' AND o.code = s.obec_kod
             WHERE t.code = s.code AND t.valid_to IS NULL AND t.valid_from < %(d)s
               AND (t.name IS DISTINCT FROM s.name OR t.obec_unit_id IS DISTINCT FROM o.id)
            """,
            params,
        )
        cur.execute(
            f"""
            INSERT INTO ruian_streets
                   (code, name, name_norm, obec_unit_id, valid_from,
                    first_version_id, last_version_id)
            SELECT s.code, s.name, s.name_norm, o.id, %(d)s, %(v)s, %(v)s
              FROM {stage.streets} s
              JOIN ruian_admin_units o
                ON o.valid_to IS NULL AND o.level = 'obec' AND o.code = s.obec_kod
             WHERE NOT EXISTS (
                     SELECT 1 FROM ruian_streets t
                      WHERE t.code = s.code AND t.valid_to IS NULL)
            ON CONFLICT (code, valid_from) DO NOTHING
            """,
            params,
        )
        cur.execute(
            f"""
            UPDATE ruian_streets t SET last_version_id = %(v)s
              FROM {stage.streets} s
             WHERE t.code = s.code AND t.valid_to IS NULL AND t.last_version_id <> %(v)s
            """,
            params,
        )
    return len(rows)


# ---------- address points ----------


def _resolved_source(stage: Staging) -> str:
    return f"""
        SELECT a.kod_adm,
               ob.id AS obec_unit_id, a.obec_kod, mo.id AS momc_unit_id,
               co.id AS cast_obce_unit_id, a.cobce_kod AS cast_obce_kod,
               st.id AS street_id, a.ulice_kod,
               a.typ_so, a.cislo_domovni, a.cislo_orientacni,
               a.znak AS znak_orientacniho, a.psc::char(5) AS psc,
               a.krovak_y AS krovak_y_positive, a.krovak_x AS krovak_x_positive,
               CASE WHEN a.lat IS NOT NULL AND a.lon IS NOT NULL
                    THEN ST_SetSRID(ST_MakePoint(a.lon, a.lat), 4326) END AS geom,
               a.plati_od
          FROM {stage.adr} a
          JOIN ruian_admin_units ob
            ON ob.valid_to IS NULL AND ob.level = 'obec' AND ob.code = a.obec_kod
     LEFT JOIN ruian_admin_units mo
            ON mo.valid_to IS NULL AND mo.level = 'momc' AND mo.code = a.momc_kod
     LEFT JOIN ruian_admin_units co
            ON co.valid_to IS NULL AND co.level = 'cast_obce' AND co.code = a.cobce_kod
     LEFT JOIN ruian_streets st
            ON st.valid_to IS NULL AND st.code = a.ulice_kod
         WHERE a.psc IS NOT NULL AND a.plati_od IS NOT NULL
    """


def load_address_points(conn: psycopg.Connection, stage: Staging, version_id: int,
                        source_date: datetime.date) -> dict[str, int]:
    """Upsert the mirror and append one change-log row per CHANGED address point.

    `before_row` is captured into a diff relation BEFORE the upsert because Postgres 17's
    `ON CONFLICT ... RETURNING` cannot expose the pre-update row.
    """
    src = _resolved_source(stage)
    compare = ", ".join(f"t.{c}" for c in _AP_COLUMNS)
    compare_src = ", ".join(f"s.{c}" for c in _AP_COLUMNS)
    columns = ", ".join(_AP_COLUMNS)
    with conn.cursor() as cur:
        cur.execute(f"DROP TABLE IF EXISTS {stage.diff}")
        cur.execute(
            f"""
            CREATE UNLOGGED TABLE {stage.diff} AS
            SELECT s.kod_adm,
                   CASE WHEN t.kod_adm IS NULL THEN 'insert'
                        WHEN t.valid_to IS NOT NULL THEN 'reinstate'
                        ELSE 'update' END AS change_kind,
                   -- to_jsonb() of an unmatched LEFT JOIN row is an all-null OBJECT, not
                   -- SQL NULL, so an insert would carry a fake before_row without this.
                   CASE WHEN t.kod_adm IS NULL THEN NULL ELSE to_jsonb(t) END AS before_row
              FROM ({src}) s
         LEFT JOIN ruian_address_points t ON t.kod_adm = s.kod_adm
             WHERE t.kod_adm IS NULL OR t.valid_to IS NOT NULL
                OR ({compare}) IS DISTINCT FROM ({compare_src})
            """
        )
        cur.execute(f"CREATE INDEX ON {stage.diff} (kod_adm)")
        cur.execute(f"ANALYZE {stage.diff}")
        changed = loader_db.scalar(conn, f"SELECT count(*) FROM {stage.diff}")

        cur.execute(
            f"""
            INSERT INTO ruian_address_points
                   (kod_adm, {columns}, valid_to, first_version_id, last_version_id)
            SELECT s.kod_adm, {compare_src}, NULL, %(v)s, %(v)s
              FROM ({src}) s
              JOIN {stage.diff} d ON d.kod_adm = s.kod_adm
            ON CONFLICT (kod_adm) DO UPDATE SET
                   {", ".join(f"{c} = EXCLUDED.{c}" for c in _AP_COLUMNS)},
                   valid_to = NULL,
                   last_version_id = EXCLUDED.last_version_id
            """,
            {"v": version_id},
        )
        cur.execute(
            f"""
            INSERT INTO ruian_address_point_changes
                   (kod_adm, registry_version_id, change_kind, changed_fields,
                    before_row, after_row)
            SELECT d.kod_adm, %(v)s, d.change_kind,
                   CASE WHEN d.before_row IS NULL THEN '{{}}'::text[]
                        ELSE ARRAY(SELECT key FROM jsonb_each(to_jsonb(t))
                                    WHERE to_jsonb(t) -> key IS DISTINCT FROM d.before_row -> key)
                   END,
                   d.before_row, to_jsonb(t)
              FROM {stage.diff} d
              JOIN ruian_address_points t ON t.kod_adm = d.kod_adm
            ON CONFLICT (kod_adm, registry_version_id) DO NOTHING
            """,
            {"v": version_id},
        )

    live = loader_db.scalar(
        conn, "SELECT count(*) FROM ruian_address_points WHERE valid_to IS NULL"
    )
    gone = loader_db.scalar(
        conn,
        f"""
        SELECT count(*) FROM ruian_address_points t
         WHERE t.valid_to IS NULL
           AND NOT EXISTS (SELECT 1 FROM {stage.adr} a WHERE a.kod_adm = t.kod_adm)
        """,
    )
    if live and gone and gone > live * MAX_RETIRE_FRACTION:
        loader_db.abort(
            conn, version_id,
            reason="retire_fraction",
            detail={
                "assertion": "absent_from_baseline",
                "expected": f"<= {MAX_RETIRE_FRACTION:.3%} of {live}",
                "actual": gone,
                "staging": stage.adr,
            },
        )
    with conn.cursor() as cur, conn.transaction():
        cur.execute(
            f"""
            INSERT INTO ruian_address_point_changes
                   (kod_adm, registry_version_id, change_kind, changed_fields,
                    before_row, after_row)
            SELECT t.kod_adm, %(v)s, 'retire', '{{}}'::text[], to_jsonb(t), NULL
              FROM ruian_address_points t
             WHERE t.valid_to IS NULL
               AND NOT EXISTS (SELECT 1 FROM {stage.adr} a WHERE a.kod_adm = t.kod_adm)
            ON CONFLICT (kod_adm, registry_version_id) DO NOTHING
            """,
            {"v": version_id},
        )
        cur.execute(
            f"""
            UPDATE ruian_address_points t
               SET valid_to = %(d)s, last_version_id = %(v)s
             WHERE t.valid_to IS NULL
               AND NOT EXISTS (SELECT 1 FROM {stage.adr} a WHERE a.kod_adm = t.kod_adm)
            """,
            {"v": version_id, "d": source_date},
        )
    with conn.cursor() as cur:
        cur.execute("ANALYZE ruian_address_points")
    return {"changed_address_points": int(changed or 0), "retired_address_points": int(gone or 0)}


def unloadable_rows(conn: psycopg.Connection, stage: Staging) -> int:
    """Staged address points the mirror cannot accept: no obec unit, or a NULL in one of
    the mirror's NOT NULL columns. Counted and reported, never silently dropped."""
    return int(loader_db.scalar(
        conn,
        f"""
        SELECT count(*) FROM {stage.adr} a
         WHERE a.psc IS NULL OR a.plati_od IS NULL
            OR NOT EXISTS (
                 SELECT 1 FROM ruian_admin_units o
                  WHERE o.valid_to IS NULL AND o.level = 'obec' AND o.code = a.obec_kod)
        """,
    ) or 0)


def publish(conn: psycopg.Connection, version_id: int) -> None:
    """The only step that changes what the platform reads. Short, transactional, last.

    BOUNDED, unlike everything above it. The loader's session runs `statement_timeout = 0`
    because a 3 M-row COPY needs it (`loader_db._SESSION_GUC`), and every bulk phase —
    `copy_address_points`, `copy_strukt`, `index_staging`, `build_unit_rows`,
    `load_address_points`, `upsert_streets`'s COPY, and the per-level set operations in
    `upsert_units` / `upsert_relations`, which are whole-level rewrites against staging —
    genuinely needs that. These two one-row UPDATEs do not: they are the pointer swap, and
    hanging here would leave the platform reading a stale registry version with a fully
    loaded new one sitting next to it. Two rows in 60 s or something is wrong.
    """
    seconds = loader_db.env_timeout_s(PUBLISH_TIMEOUT_ENV, DEFAULT_PUBLISH_TIMEOUT_S)
    with loader_db.bounded(conn, seconds) as cur:
        cur.execute(
            "UPDATE registry_versions SET is_current = false WHERE is_current AND id <> %s",
            (version_id,),
        )
        cur.execute(
            "UPDATE registry_versions SET is_current = true WHERE id = %s", (version_id,)
        )


def refresh_rent_map_cells(conn: psycopg.Connection) -> None:
    """MF's rent cells (`mf_reference`'s only input) group KÚ under their obec through the
    mirror's `valid_to IS NULL` units, which step 6 rewrites; rebuilt once the version they
    belong to is live — through the ONE chokepoint (migration 578), so readers never block
    and this rebuild is stamped too (the rent-map ingest stays the registered producer; a
    second producer recording a real rebuild is honest freshness, not a conflict). Not
    guarded: this lands after the migration that creates the matview is applied."""
    db.refresh_matview(conn, "rent_map_cells")


def refresh_place_facts(conn: psycopg.Connection) -> None:
    """Own place search's fly-to points (migration 738) read the current version's polygons and the open doors,
    so they move only once that version is live. This is their only producer."""
    db.refresh_matview(conn, "place_facts")


# ---------- dry run ----------


def dry_run_stats(zip_path: Path, *, limit: int | None = None) -> StagingStats:
    """Everything the blocking assertions need, computed without a database."""
    rows = missing_psc = missing_coords = 0
    y_min = x_min = lat_min = lon_min = None
    y_max = x_max = lat_max = lon_max = None
    golden: float | None = None
    for row in ruian_csv.iter_address_points(zip_path):
        rows += 1
        if not row.psc:
            missing_psc += 1
        point = None
        if row.krovak is not None:
            try:
                point = krovak.krovak_positive_to_wgs84(row.krovak)
            except krovak.KrovakSignError:
                point = None
        if point is None:
            missing_coords += 1
        else:
            y_min = row.krovak.y if y_min is None else min(y_min, row.krovak.y)
            y_max = row.krovak.y if y_max is None else max(y_max, row.krovak.y)
            x_min = row.krovak.x if x_min is None else min(x_min, row.krovak.x)
            x_max = row.krovak.x if x_max is None else max(x_max, row.krovak.x)
            lat_min = point.lat if lat_min is None else min(lat_min, point.lat)
            lat_max = point.lat if lat_max is None else max(lat_max, point.lat)
            lon_min = point.lon if lon_min is None else min(lon_min, point.lon)
            lon_max = point.lon if lon_max is None else max(lon_max, point.lon)
            if row.kod_adm == krovak.GOLDEN_KOD_ADM:
                golden = krovak.golden_point_error_m(point.lat, point.lon)
        if limit is not None and rows >= limit:
            break
    return StagingStats(
        row_count=rows, missing_psc=missing_psc, missing_coords=missing_coords,
        golden_distance_m=golden, krovak_y_min=y_min, krovak_y_max=y_max,
        krovak_x_min=x_min, krovak_x_max=x_max, lat_min=lat_min, lat_max=lat_max,
        lon_min=lon_min, lon_max=lon_max,
    )


# ---------- orchestration ----------


def _sources(vintage: datetime.date) -> dict[str, tuple[str, str]]:
    """name -> (url, filename) of the vintage's three artifacts: both CSV products and the
    state SHP boundary pack, whose URL carries no vintage, so it is saved under its name."""
    stamp = vintage.strftime("%Y%m%d")
    csv = {
        "csv_strukt_adr": ruian_csv.STRUKT_URL.format(vintage=stamp),
        "csv_ob_adr": ruian_csv.OB_ADR_URL.format(vintage=stamp),
    }
    out = {name: (url, url.rsplit("/", 1)[-1]) for name, url in csv.items()}
    out["shp_stat"] = (ruian_boundaries.STATE_PACK_URL, "ruian_shp_stat.zip")
    return out


def _hashed(name: str, url: str, path: Path, etag: str | None = None,
            last_modified: str | None = None) -> ruian_csv.Artifact:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return ruian_csv.Artifact(
        name=name, url=url, path=path, bytes=path.stat().st_size, sha256=digest.hexdigest(),
        etag=etag, last_modified=last_modified,
    )


def fetch_artifacts(
    sess: requests.Session, vintage: datetime.date, work_dir: Path, *, reuse: bool,
) -> dict[str, ruian_csv.Artifact]:
    """A first dispatch's artifacts, from ČÚZK."""
    out: dict[str, ruian_csv.Artifact] = {}
    for name, (url, filename) in _sources(vintage).items():
        dest = work_dir / filename
        if reuse and dest.exists():
            LOG.info("RUIAN reusing cached %s", dest)
            out[name] = _hashed(name, url, dest)
        else:
            out[name] = ruian_csv.download(sess, name, url, dest)
    return out


def restore_artifacts(
    recorded: Recorded, vintage: datetime.date, work_dir: Path,
) -> dict[str, ruian_csv.Artifact]:
    """A resume's artifacts, from the vintage's R2 archive and never from ČÚZK: the pack is
    refreshed in place daily, so a resume a day later would download other bytes than the
    version was started from. Re-hashed here and held to the record by the caller."""
    names = list(_sources(vintage))
    unarchived = [name for name in names if f"{name}_archive" not in recorded.urls]
    if unarchived:
        raise archive.ArchiveError(
            f"{version_label(vintage)} recorded no archive key for {', '.join(unarchived)} "
            "(a version from before the boundary pack was a vintage artifact); "
            "it cannot be resumed"
        )
    paths = archive.restore({name: recorded.urls[f"{name}_archive"] for name in names},
                            work_dir)
    return {
        name: _hashed(name, recorded.urls[name], paths[name], recorded.etag.get(name),
                      recorded.last_modified.get(name))
        for name in names
    }


def finish(conn: psycopg.Connection, version_id: int, *, keep_staging: bool) -> None:
    """The steps after the pointer swap, redone by a re-dispatch of a current vintage:
    drop the staging relations first, so a failing step cannot strand them, close the
    units the vintage's CSVs dropped, land the
    městská část → quarter pairs (own place search answers no shortcut until they do),
    then rebuild MF's rent cells and own place search's fly-to points. A failing step
    skips every one after it; a re-dispatch heals them all."""
    if not keep_staging:
        drop_staging(conn, Staging.for_version(version_id))
    close_units_gone(conn, version_id)
    write_momc_quarters(conn, version_id)
    refresh_rent_map_cells(conn)
    refresh_place_facts(conn)


def run(
    *,
    vintage: datetime.date | None,
    work_dir: Path,
    dry_run: bool,
    reuse: bool,
    keep_staging: bool,
    limit: int | None,
) -> int:
    sess = ruian_csv.session()
    if vintage is None:
        vintage = ruian_csv.discover_vintage(sess)
        if vintage is None:
            LOG.error("RUIAN no published vintage found in the last 3 month-ends")
            return 1
    label = version_label(vintage)
    LOG.info("RUIAN vintage=%s", vintage.isoformat())
    proj = krovak.proj_environment()
    LOG.info("RUIAN proj=%s pipeline=%s", proj["proj_version"], proj["proj_pipeline"])

    if dry_run:
        artifacts = fetch_artifacts(sess, vintage, work_dir, reuse=reuse)
        stats = dry_run_stats(artifacts["csv_ob_adr"].path, limit=limit)
        assertions = load_assertions.evaluate(stats, None, proj_pipeline=proj["proj_pipeline"])
        report(assertions)
        ruian_boundaries.dry_run(artifacts["shp_stat"].path)
        return 1 if load_assertions.blocking_failures(assertions) else 0

    # A short-lived probe: the loader's own session opens only after the downloads, which
    # are minutes of silence a session-mode backend gets recycled in.
    probe = loader_db.open_loader_connection()
    try:
        recorded = recorded_version(probe, label)
        # Publish runs only after the completeness assertion, so a current version is
        # complete by construction and a re-dispatch only redoes the steps after it.
        if recorded is not None and recorded.is_current:
            LOG.info("RUIAN %s is already current — finishing only", label)
            finish(probe, recorded.id, keep_staging=keep_staging)
            return 0
    finally:
        probe.close()

    # A first dispatch archives BEFORE any staging (04 §C1.8): a version that is not
    # archived stops being reproducible the moment ČÚZK rotates the CSV directory or
    # refreshes the pack. A resume restores those archived bytes instead of downloading.
    try:
        if recorded is None:
            artifacts = fetch_artifacts(sess, vintage, work_dir, reuse=reuse)
            archive_keys = archive.archive_version(label, artifacts)
        else:
            artifacts = restore_artifacts(recorded, vintage, work_dir)
    except archive.ArchiveError as exc:
        LOG.error("RUIAN %s", exc)
        return 1

    # try/finally, not `with`: the boundaries phase may hand back a DIFFERENT connection than
    # it was given (a reconnect mid-pack), and the handle closed has to be the live one.
    conn = loader_db.open_loader_connection()
    try:
        if recorded is None:
            version_id = create_version(conn, vintage, artifacts, proj,
                                        archive_keys=archive_keys)
        else:
            version_id = recorded.id
            refuse_changed_artifacts(conn, recorded, artifacts, label)

        stage = Staging.for_version(version_id)
        progress = loader_db.read_progress(conn, version_id)
        prior = prior_load(conn, exclude_version_id=version_id)

        create_staging(conn, stage)
        if not loader_db.phase_done(progress, "staged"):
            truncate_staging(conn, stage)
            counts = copy_address_points(conn, stage, artifacts["csv_ob_adr"].path, limit=limit)
            counts.update(copy_strukt(conn, stage, artifacts["csv_strukt_adr"].path))
            index_staging(conn, stage)
            loader_db.write_progress(conn, version_id, phase="staged", counts=counts)
            LOG.info("RUIAN staged %s", counts)

        stats = gather_stats(conn, stage)
        pack = ruian_boundaries.pack_okres(artifacts["shp_stat"].path)
        csv_okres = staged_obec_okres(conn, stage)
        disagreements = load_assertions.okres_csv_disagreements(csv_okres, pack.obec)
        if disagreements:
            LOG.warning("RUIAN the pack and the CSV disagree on the okres of %d obce, e.g. %s",
                        len(disagreements), disagreements[:5])
        assertions = [
            *load_assertions.evaluate(stats, prior, proj_pipeline=proj["proj_pipeline"]),
            load_assertions.okres_partition(csv_okres, pack.obec, pack.okresy),
        ]
        report(assertions)
        loader_db.write_progress(
            conn, version_id, phase="asserted",
            counts={**stats_to_counts(stats), "okres_csv_disagreements": len(disagreements)},
        )
        failures = load_assertions.blocking_failures(assertions)
        if failures:
            loader_db.abort(
                conn, version_id,
                reason="assertion_failed",
                detail={
                    "assertion": failures[0].name,
                    "expected": failures[0].expected,
                    "actual": failures[0].actual,
                    "staging": stage.adr,
                    "all_failed": [f.name for f in failures],
                },
            )
        record_product_skew(conn, version_id, stage)

        if not loader_db.phase_done(progress, "units"):
            units = build_unit_rows(conn, stage, pack.obec)
            with conn.cursor() as cur:
                cur.execute(f"ANALYZE {stage.units}")
            upsert_units(conn, stage, version_id, vintage)
            upsert_relations(conn, stage, version_id)
            loader_db.write_progress(conn, version_id, phase="units",
                                     counts={"admin_units": units})
            LOG.info("RUIAN admin units staged=%d", units)

        if not loader_db.phase_done(progress, "streets"):
            streets = upsert_streets(conn, stage, version_id, vintage)
            loader_db.write_progress(conn, version_id, phase="streets",
                                     counts={"streets": streets})
            LOG.info("RUIAN streets=%d", streets)

        orphans = unloadable_rows(conn, stage)
        if orphans:
            loader_db.record_discrepancy(
                conn, version_id, entity_kind="adresni_misto", entity_code=0,
                discrepancy="address_point_not_loadable", detail={"rows": orphans},
            )
            LOG.warning("RUIAN %d staged address points are not loadable", orphans)

        if not loader_db.phase_done(progress, "points"):
            counts = load_address_points(conn, stage, version_id, vintage)
            loader_db.write_progress(conn, version_id, phase="points", counts=counts)
            LOG.info("RUIAN address points %s", counts)

        # Boundaries and the gazetteer are NOT checkpoint-gated: the pack skips every unit
        # already committed for this version and retries the ones that failed, and the
        # gazetteer is a full recompute that must follow whatever names that retry upgraded.
        # Both run before the pointer swap, so no current version ever lacks either.
        boundaries, conn = ruian_boundaries.load_pack(
            conn, artifacts["shp_stat"].path, version_id,
        )
        loader_db.write_progress(conn, version_id, phase="boundaries",
                                 counts={f"boundary_{k}": v for k, v in boundaries.items()})
        rebuilt = name_index.rebuild(conn, version_id)
        loader_db.write_progress(conn, version_id, phase="gazetteer",
                                 counts={"name_index": rebuilt})
        LOG.info("RUIAN gazetteer rows=%d", rebuilt)

        missing = ruian_boundaries.missing_geometry(conn, version_id)
        if missing:
            for level, code, into in ruian_boundaries.record_absorbed(conn, version_id):
                LOG.warning("RUIAN %s %s is a member the pack no longer draws; its ground is in %s",
                            level, code, into)
            missing = ruian_boundaries.missing_geometry(conn, version_id)
        completeness = load_assertions.boundary_completeness(missing)
        report([completeness])
        if not completeness.ok:
            loader_db.abort(
                conn, version_id,
                reason="assertion_failed",
                detail={
                    "assertion": completeness.name,
                    "expected": completeness.expected,
                    "actual": completeness.actual,
                },
            )

        publish(conn, version_id)
        loader_db.write_progress(conn, version_id, phase="published")
        LOG.info("RUIAN published version=%s label=%s", version_id, label)
        finish(conn, version_id, keep_staging=keep_staging)
    finally:
        conn.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vintage", help="YYYYMMDD (default: HEAD-probe the newest published)")
    parser.add_argument("--work-dir", default=None, help="where the zips are downloaded")
    parser.add_argument("--reuse-downloads", action="store_true",
                        help="reuse already-downloaded zips in --work-dir")
    parser.add_argument("--dry-run", action="store_true",
                        help="download + parse + assert (CSVs and boundary pack), no database")
    parser.add_argument("--keep-staging", action="store_true",
                        help="keep the per-version staging relations after publish")
    parser.add_argument("--limit", type=int, default=None,
                        help="stage only the first N address points (testing)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    if not args.dry_run and not (
        os.environ.get("SUPABASE_DB_SESSION_URL") or os.environ.get("LOCATION_DB_DIRECT_URL")
    ):
        print(
            "ERROR: set LOCATION_DB_DIRECT_URL (a direct 5432 URL) or SUPABASE_DB_SESSION_URL "
            "— a registry load needs a session it owns, not the transaction pooler.",
            file=sys.stderr,
        )
        return 2

    vintage = (
        datetime.datetime.strptime(args.vintage, "%Y%m%d").date() if args.vintage else None
    )
    with tempfile.TemporaryDirectory(prefix="ruian-") as tmp:
        work_dir = Path(args.work_dir) if args.work_dir else Path(tmp)
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            return run(
                vintage=vintage, work_dir=work_dir, dry_run=args.dry_run,
                reuse=args.reuse_downloads, keep_staging=args.keep_staging, limit=args.limit,
            )
        except (loader_db.LoadAborted, ruian_boundaries.BoundarySchemaError) as exc:
            LOG.error("RUIAN load aborted: %s", exc)
            return 1


if __name__ == "__main__":
    sys.exit(main())
