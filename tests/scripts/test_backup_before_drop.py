"""The backup lane dumps exactly what a destructive migration names, and nothing else."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import backup_before_drop as bbd
from scripts.backup_before_drop import Target, _copy_rows, column_copy_sql, parse_targets


def test_a_target_is_a_table_or_a_key_plus_columns() -> None:
    assert parse_targets(["property_tags", "listings:id,mf_gross_yield_pct"]) == [
        Target("property_tags", ()),
        Target("listings", ("id", "mf_gross_yield_pct")),
    ]
    assert Target("property_tags", ()).filename == "property_tags.sql.gz"
    assert Target("listings", ("id", "x")).filename == "listings.csv.gz"


@pytest.mark.parametrize("spec", [
    "listings:id",                 # a key with nothing to back up
    "listings:id,mf; drop table",  # anything outside the identifier charset
    "Listings:id,x",
    "listings:",
    "a.b.c",                       # a schema, a table, nothing more
    ".t",
    "s.",
    "Dedup_sim.t",
    "dedup_sim.T",
    "s.t:",
    "t:id,a.b",                    # a column is never qualified
])
def test_a_malformed_target_is_refused(spec: str) -> None:
    with pytest.raises(ValueError):
        parse_targets([spec])


def test_a_table_named_twice_is_refused() -> None:
    with pytest.raises(ValueError, match="twice"):
        parse_targets(["listings:id,a", "listings:id,b"])
    with pytest.raises(ValueError, match="twice"):
        parse_targets(["listings", "public.listings:id,a"])


def test_a_target_may_name_its_schema() -> None:
    """A bare name is a table in public, so `public.t` is the same target as `t`."""
    assert parse_targets(["dedup_sim.candidate_pairs", "autodedup.rt_lease:id,a", "public.listings"]) == [
        Target("candidate_pairs", (), "dedup_sim"),
        Target("rt_lease", ("id", "a"), "autodedup"),
        Target("listings", ()),
    ]
    assert parse_targets(["dedup_sim.listings", "listings"]) == [
        Target("listings", (), "dedup_sim"), Target("listings", ()),
    ]


def test_a_schema_r2_key_cannot_collide_with_a_bare_table() -> None:
    # A bare name has no dot, so `schema.table.*` never equals a bare key; bare keys are unchanged.
    assert Target("candidate_pairs", (), "dedup_sim").filename == "dedup_sim.candidate_pairs.sql.gz"
    assert Target("rt_lease", ("id", "a"), "autodedup").filename == "autodedup.rt_lease.csv.gz"
    assert Target("candidate_pairs", ()).filename == "candidate_pairs.sql.gz"
    assert parse_targets(["public.listings"])[0].filename == "listings.sql.gz"


def test_the_dumps_name_the_qualified_relation(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **_: object) -> object:
        calls.append(args)
        return type("Proc", (), {"returncode": 0, "stdout": b"", "stderr": b""})()

    monkeypatch.setattr(bbd.subprocess, "run", fake_run)
    bbd._dump_table("db", Target("candidate_pairs", (), "dedup_sim"))
    bbd._dump_table("db", Target("listings", ()))
    assert [a[a.index("--table") + 1] for a in calls] == ["dedup_sim.candidate_pairs", "public.listings"]
    assert column_copy_sql(Target("rt_lease", ("id", "a"), "autodedup")).as_string(None) == (
        'COPY (SELECT "id", "a" FROM "autodedup"."rt_lease" WHERE "a" IS NOT NULL'
        ' ORDER BY "id") TO STDOUT WITH (FORMAT csv, HEADER)'
    )


def test_the_column_dump_keeps_only_rows_that_hold_a_value() -> None:
    """An absent row restores as NULL, which is what it was, so only set rows are kept."""
    target = parse_targets(["properties:id,mf_reference_rent_czk,mf_reference_rent"])[0]
    assert column_copy_sql(target).as_string(None) == (
        'COPY (SELECT "id", "mf_reference_rent_czk", "mf_reference_rent" FROM "public"."properties"'
        ' WHERE "mf_reference_rent_czk" IS NOT NULL OR "mf_reference_rent" IS NOT NULL'
        ' ORDER BY "id") TO STDOUT WITH (FORMAT csv, HEADER)'
    )


def test_the_table_dump_row_count_is_read_out_of_the_dump() -> None:
    dump = b"SET x;\nCOPY public.t (a) FROM stdin;\n1\n2\n\\.\nCOPY public.u (b) FROM stdin;\n3\n\\.\n"
    assert _copy_rows(dump) == 3


class _R2:
    def __init__(self, size_back: int | None = None) -> None:
        self.files: dict[str, str] = {}
        self._size_back = size_back

    def upload_file(self, key: str, path: str, content_type: str = "application/zip") -> None:
        self.files[key] = path
        self.types = {**getattr(self, "types", {}), key: content_type}

    def upload_bytes(self, key: str, data: bytes, content_type: str = "application/gzip") -> None:
        self.blobs = {**getattr(self, "blobs", {}), key: data}

    def object_size(self, key: str) -> int | None:
        if key in getattr(self, "blobs", {}):
            return len(self.blobs[key])
        return self._size_back if self._size_back is not None else Path(self.files[key]).stat().st_size


def test_a_made_file_is_streamed_to_r2_under_its_label_and_read_back(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # The retired-claims backup is a multi-GB CSV made by psql: streamed from disk, never held in memory.
    backup = tmp_path / "retired_claims_42.csv.gz"
    backup.write_bytes(b"\x1f\x8b" + b"x" * 100)
    r2 = _R2()
    monkeypatch.setattr(bbd.R2Client, "from_env", classmethod(lambda cls: r2))
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    monkeypatch.delenv("SUPABASE_DB_SESSION_URL", raising=False)
    assert bbd.main(["retired-claims", "--file", str(backup)]) == 0
    ((key, path),) = r2.files.items()
    assert key.startswith("backups/retired-claims/") and key.endswith("/retired_claims_42.csv.gz")
    assert path == str(backup)


def test_a_file_that_does_not_read_back_whole_fails_the_run(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    backup = tmp_path / "retired_claims_42.csv.gz"
    backup.write_bytes(b"\x1f\x8b" + b"x" * 100)
    monkeypatch.setattr(bbd.R2Client, "from_env", classmethod(lambda cls: _R2(size_back=7)))
    assert bbd.main(["retired-claims", "--file", str(backup)]) == 1


def test_neither_a_target_nor_a_file_is_refused() -> None:
    with pytest.raises(SystemExit):
        bbd.main(["retired-claims"])


def test_an_archived_artifact_zip_keeps_its_zip_type(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # An Actions artifact is archived as the zip GitHub serves, structure and all.
    artifact = tmp_path / "autodedup-judge_123_456.zip"
    artifact.write_bytes(b"PK" + b"x" * 50)
    r2 = _R2()
    monkeypatch.setattr(bbd.R2Client, "from_env", classmethod(lambda cls: r2))
    assert bbd.main(["actions-artifacts", "--file", str(artifact)]) == 0
    ((key, kind),) = r2.types.items()
    assert key.endswith("/autodedup-judge_123_456.zip") and kind == "application/zip"


def test_a_schema_target_lands_under_its_qualified_key(monkeypatch: pytest.MonkeyPatch) -> None:
    r2 = _R2()
    monkeypatch.setattr(bbd.R2Client, "from_env", classmethod(lambda cls: r2))
    monkeypatch.setenv("SUPABASE_DB_SESSION_URL", "postgresql://unused")
    monkeypatch.setattr(bbd, "_dump_table", lambda db_url, target: (b"dump", 1))
    assert bbd.main(["retired-leases", "autodedup.rt_lease", "property_maintenance_lease"]) == 0
    assert sorted(k.rsplit("/", 1)[1] for k in r2.blobs) == [
        "autodedup.rt_lease.sql.gz", "property_maintenance_lease.sql.gz",
    ]
