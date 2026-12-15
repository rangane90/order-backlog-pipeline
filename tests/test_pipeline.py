import csv
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import duckdb
import pytest

from src.pipeline import ROOT, InputError, run

A, B = date(2027, 1, 1), date(2027, 1, 8)
FIXTURES = ROOT / "data/fixtures"


def rows(path):
    with path.open(newline="", encoding="utf-8") as file:
        return {row["order_id"]: row for row in csv.DictReader(file)}


def test_transitions_and_trace(tmp_path):
    summary = run(FIXTURES, A, B, tmp_path)
    assert summary["transitions"] == {
        "DELAYED": 2, "ACCELERATED": 1, "UNCHANGED": 1, "FULFILLED": 1, "CANCELLED": 1,
        "NEW": 1, "UNOBSERVED": 1, "UNKNOWN": 2, "REOPENED": 1,
    }
    assert summary["overdue_open_qty_excluding_unknown"] == 6
    data = rows(tmp_path / "weekly_changes.csv")
    assert [data["SO-017"][field] for field in ("site_id", "part_id", "po_id", "po_line_id",
                                                "previous_plan", "current_plan", "delta_days", "current_qty")] == [
        "SITE-A", "PART-017", "PO-017", "1", "2027-01-08", "2027-01-22", "14", "12"
    ]
    assert data["SO-024"]["transition"] == "UNOBSERVED"
    assert data["SO-029"]["missing_date"] == "True"
    assert data["SO-030"]["transition"] == "UNKNOWN"
    assert data["SO-023"]["quantity_changed"] == "True"
    assert data["SO-021"]["absolute_shift_days"] == "4"
    assert next(iter(rows(tmp_path / "planner_exceptions.csv"))) == "SO-027"


def test_reconciliation_and_sql_key(tmp_path):
    summary = run(FIXTURES, A, B, tmp_path)
    counts = summary["snapshots"][str(B)]
    assert [counts[key] for key in ["ingested", "staged", "superseded", "identical_duplicates", "quarantined"]] == [
        14, 9, 1, 1, 3,
    ]
    assert summary["invalid_key_rows"] == 1
    with duckdb.connect(str(tmp_path / "backlog.duckdb"), read_only=True) as db:
        assert db.sql("SELECT count(*), count(DISTINCT (order_id,line_id)) FROM fct_order_week_change").fetchone() == (11, 11)
        assert db.sql("SELECT count(*) FROM stg_order_snapshot").fetchone() == (19,)


def test_identical_rerun(tmp_path):
    first = run(FIXTURES, A, B, tmp_path)
    files = {path.name: path.read_bytes() for path in tmp_path.iterdir() if path.suffix in {".csv", ".json"}}
    assert run(FIXTURES, A, B, tmp_path) == first
    assert {name: (tmp_path / name).read_bytes() for name in files} == files


@pytest.mark.parametrize("problem", ["missing", "partial", "tampered", "interval", "partition", "scope"])
def test_blocks_invalid_snapshot_pair(tmp_path, problem):
    inputs = shutil.copytree(FIXTURES, tmp_path / "fixtures")
    target = inputs / f"orders_{B}.json"
    expected_messages = {
        "missing": "missing", "partial": "not marked complete", "tampered": "hash mismatch",
        "interval": "exactly seven days", "partition": "partition count", "scope": "scopes",
    }
    if problem == "missing":
        target.unlink()
    elif problem == "tampered":
        csv_path = target.with_suffix(".csv")
        csv_path.write_bytes(csv_path.read_bytes() + b"\n")
    elif problem == "interval":
        current = date(2027, 1, 15)
    else:
        manifest = json.loads(target.read_text())
        if problem == "partial":
            manifest["complete"] = False
        elif problem == "partition":
            manifest["site_row_counts"]["SITE-A"] -= 1
        else:
            manifest["scope"] = "One-off extraction"
        target.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(InputError, match=expected_messages[problem]):
        run(inputs, A, current if problem == "interval" else B, tmp_path / "blocked")
    assert not (tmp_path / "blocked").exists()


def test_revised_export_changes_audit_hash(tmp_path):
    inputs = shutil.copytree(FIXTURES, tmp_path / "fixtures")
    out = tmp_path / "out"
    first = run(inputs, A, B, out)
    csv_path = inputs / f"orders_{B}.csv"
    csv_path.write_bytes(csv_path.read_bytes().replace(b"2027-01-22", b"2027-01-25"))
    manifest_path = csv_path.with_suffix(".json")
    manifest = json.loads(manifest_path.read_text())
    manifest["sha256"] = sha256(csv_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    second = run(inputs, A, B, out)
    assert first["snapshots"][str(B)]["source_sha256"] != second["snapshots"][str(B)]["source_sha256"]
    assert rows(out / "weekly_changes.csv")["SO-017"]["delta_days"] == "17"


def test_cli_from_checkout_and_examples(tmp_path):
    result = subprocess.run([sys.executable, "-m", "src.pipeline", "--out", str(tmp_path)],
                            cwd=ROOT, capture_output=True, check=True, text=True,
                            env={**os.environ, "PYTHONIOENCODING": "cp1252"})
    assert "2 delayed line(s)" in result.stdout
    for filename in ("qa_report.json", "planner_exceptions.csv", "weekly_changes.csv", "quarantine.csv"):
        assert (tmp_path / filename).read_bytes() == (ROOT / "reports" / filename).read_bytes()


def revised_input(inputs, day, transform):
    path = inputs / f"orders_{day}.csv"
    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        fields, records = reader.fieldnames, list(reader)
    transform(records)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    manifest_path = path.with_suffix(".json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["sha256"] = sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


@pytest.mark.parametrize("reject_week, expected", [(None, 6), (A, 6), (B, 0)])
def test_overdue_uses_current_evidence_even_without_a_comparable_plan(tmp_path, reject_week, expected):
    inputs = shutil.copytree(FIXTURES, tmp_path / "fixtures")
    def missing_plan(records):
        for row in records:
            if row["order_id"] == "SO-027":
                row["planned_ship_date"] = ""
    revised_input(inputs, B, missing_plan)
    if reject_week:
        def add_invalid_sibling(records):
            original = next(row for row in records if row["order_id"] == "SO-027")
            # Substitute a comparable partition row with an invalid revision of SO-027.
            replaced = next(row for row in records if row["site_id"] == original["site_id"]
                            and row["order_id"] != "SO-027" and row["order_id"])
            replaced.update(order_id="SO-027", line_id=original["line_id"], status="INVALID")
        revised_input(inputs, reject_week, add_invalid_sibling)
    out = tmp_path / "out"
    result = run(inputs, A, B, out)
    assert result["overdue_open_qty_excluding_unknown"] == 0
    assert result["overdue_open_qty_current_evidence"] == expected
    order = rows(out / "weekly_changes.csv")["SO-027"]
    assert order["transition"] == "UNKNOWN"
    assert order["current_has_rejection"] == str(reject_week == B)


@pytest.mark.parametrize("status", ["FULFILLED", "CANCELLED"])
def test_terminal_positive_open_quantity_is_quarantined(tmp_path, status):
    inputs = shutil.copytree(FIXTURES, tmp_path / "fixtures")
    def invalid_open_balance(records):
        line = next(row for row in records if row["status"] == status)
        line["open_qty"] = "100"
    revised_input(inputs, B, invalid_open_balance)
    out = tmp_path / "out"
    result = run(inputs, A, B, out)
    assert result["snapshots"][str(B)]["staged_open_qty"] == 42
    quarantine = (out / "quarantine.csv").read_text(encoding="utf-8")
    assert "terminal status requires zero open quantity" in quarantine


def test_manifest_digest_attests_the_bytes_that_are_parsed(tmp_path, monkeypatch):
    inputs = shutil.copytree(FIXTURES, tmp_path / "fixtures")
    watched = inputs / f"orders_{B}.csv"
    real_read = Path.read_bytes
    def read_then_replace(path):
        data = real_read(path)
        if path == watched:
            path.write_bytes(data.replace(b"2027-01-22", b"2027-01-25"))
        return data
    monkeypatch.setattr(Path, "read_bytes", read_then_replace)
    out = tmp_path / "out"
    run(inputs, A, B, out)
    assert rows(out / "weekly_changes.csv")["SO-017"]["delta_days"] == "14"
