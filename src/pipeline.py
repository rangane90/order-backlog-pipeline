"""Reconcile two verified weekly snapshots. See README for the command."""
from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import tempfile

import duckdb

ROOT = Path(__file__).resolve().parents[1]
FIELDS = (
    "snapshot_date order_id line_id site_id part_id customer_segment promised_date "
    "planned_ship_date open_qty status last_update_utc source_row_id po_id po_line_id"
).split()
STATES = {"OPEN", "ON_HOLD", "FULFILLED", "CANCELLED"}


class InputError(ValueError):
    """Stop processing when snapshot evidence is not comparable."""


def parse_day(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("use YYYY-MM-DD")
    return parsed


def load_day(fixtures: Path, day: date):
    """Read immutable raw input and attest its declared completeness before comparing."""
    stem = f"orders_{day}"
    source = fixtures / f"{stem}.csv"
    try:
        meta = json.loads((fixtures / f"{stem}.json").read_text(encoding="utf-8"))
        payload = source.read_bytes()
        digest = sha256(payload).hexdigest()
    except (OSError, ValueError) as exc:
        raise InputError(f"{day}: missing or invalid source/manifest") from exc
    if not isinstance(meta, dict):
        raise InputError(f"{day}: invalid manifest")
    if meta.get("snapshot_date") != str(day) or meta.get("sha256") != digest:
        raise InputError(f"{day}: manifest date/hash mismatch")
    if meta.get("complete") is not True:
        raise InputError(f"{day}: snapshot is not marked complete")
    expected = meta.get("expected_sites")
    counts = meta.get("site_row_counts")
    if (
        not isinstance(expected, list) or not expected
        or not all(isinstance(s, str) and s for s in expected)
        or len(expected) != len(set(expected))
        or not isinstance(counts, dict) or set(expected) != set(counts)
        or any(type(n) is not int or n < 0 for n in counts.values())
        or not isinstance(meta.get("scope"), str) or not meta["scope"]
    ):
        raise InputError(f"{day}: incomplete partition manifest")
    try:
        with StringIO(payload.decode("utf-8-sig"), newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if reader.fieldnames != FIELDS:
                raise InputError(f"{day}: unexpected CSV header")
            rows = list(reader)
    except (csv.Error, UnicodeError) as exc:
        raise InputError(f"{day}: malformed CSV") from exc
    if any(None in row or None in row.values() for row in rows):
        raise InputError(f"{day}: uneven CSV row width")
    observed = Counter(row["site_id"].strip() for row in rows)
    declared_nonzero = {site: count for site, count in counts.items() if count}
    if type(meta.get("row_count")) is not int or meta["row_count"] != len(rows) or dict(observed) != declared_nonzero:
        raise InputError(f"{day}: row/partition count does not reconcile")
    return meta, rows


def stage(day, rows):
    groups, quarantine, disposition = defaultdict(list), [], Counter()

    def reject(row, reason):
        quarantine.append((day, *[row[name] for name in ("order_id", "line_id", "source_row_id")], reason, json.dumps(row, sort_keys=True)))
        disposition["quarantined"] += 1

    for raw in rows:
        row = {key: value.strip() for key, value in raw.items()}
        try:
            if not all(row[key] for key in ("order_id", "line_id", "site_id", "part_id", "source_row_id")):
                raise ValueError("missing key or lineage")
            if parse_day(row["snapshot_date"]) != day:
                raise ValueError("row snapshot week does not match manifest")
            row["status"] = row["status"].upper()
            if row["status"] not in STATES:
                raise ValueError("invalid status")
            if bool(row["po_id"]) != bool(row["po_line_id"]):
                raise ValueError("PO reference requires PO ID and line")
            stamp = datetime.fromisoformat(row["last_update_utc"])
            if stamp.utcoffset() != timedelta(0) or stamp.date() > day:
                raise ValueError("timestamp must be UTC and no later than cutoff")
            row["last_update_utc"] = stamp.astimezone(timezone.utc)
            for field in ("promised_date", "planned_ship_date"):
                row[field] = parse_day(row[field]) if row[field] else None
            row["open_qty"] = int(row["open_qty"])
            if not 0 <= row["open_qty"] <= 2_147_483_647:
                raise ValueError("quantity outside valid range")
            if row["status"] in {"FULFILLED", "CANCELLED"} and row["open_qty"] != 0:
                raise ValueError("terminal status requires zero open quantity")
        except (ValueError, OverflowError) as exc:
            reject(raw | {key: raw[key].strip() for key in ("order_id", "line_id", "source_row_id")}, str(exc))
            continue
        groups[(row["order_id"], row["line_id"])].append((row, raw))

    accepted = []
    for key, items in sorted(groups.items()):
        latest = max(row["last_update_utc"] for row, _ in items)
        winners = [(row, raw) for row, raw in items if row["last_update_utc"] == latest]
        business_fields = [field for field in FIELDS if field not in {"last_update_utc", "source_row_id"}]
        business_values = {tuple(row[field] for field in business_fields) for row, _ in winners}
        disposition["superseded"] += len(items) - len(winners)
        if len(business_values) > 1:
            for _, raw in winners:
                reject(raw | {"order_id": key[0], "line_id": key[1]}, "conflicting latest versions")
        else:
            winner, _ = min(winners, key=lambda pair: pair[0]["source_row_id"])
            disposition["identical_duplicates"] += len(winners) - 1
            accepted.append(tuple(winner[field] for field in FIELDS))
            disposition["staged"] += 1
    counts = {name: disposition[name] for name in ("staged", "superseded", "identical_duplicates", "quarantined")}
    assert sum(counts.values()) == len(rows)
    return accepted, quarantine, counts


def write_csv(path, result):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow([col[0] for col in result.description])
        writer.writerows(result.fetchall())


def run(fixtures: Path, prior: date, current: date, out: Path):
    if (current - prior).days != 7:
        raise InputError("snapshot dates must be exactly seven days apart")
    if fixtures.resolve() == out.resolve():
        raise InputError("output must not overwrite raw exports")
    first = load_day(fixtures, prior)
    second = load_day(fixtures, current)
    if (first[0]["scope"], sorted(first[0]["expected_sites"])) != (second[0]["scope"], sorted(second[0]["expected_sites"])):
        raise InputError("snapshot scopes or expected sites differ")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as folder:
        temp = Path(folder)
        db = temp / "backlog.duckdb"
        snapshot_audit = {}
        with duckdb.connect(str(db), config={"threads": 1}) as con:
            con.execute("SET TimeZone = 'UTC'")
            con.execute("""
            CREATE TABLE stg_order_snapshot (
              snapshot_date DATE NOT NULL, order_id TEXT NOT NULL, line_id TEXT NOT NULL,
              site_id TEXT NOT NULL, part_id TEXT NOT NULL, customer_segment TEXT NOT NULL,
              promised_date DATE, planned_ship_date DATE, open_qty INTEGER NOT NULL,
              status TEXT NOT NULL, last_update_utc TIMESTAMPTZ NOT NULL, source_row_id TEXT NOT NULL,
              po_id TEXT NOT NULL, po_line_id TEXT NOT NULL,
              PRIMARY KEY(snapshot_date,order_id,line_id)
            );
            CREATE TABLE qa_quarantine (
              snapshot_date DATE, order_id TEXT, line_id TEXT, source_row_id TEXT, reason TEXT, raw_json TEXT
            )
            """)
            for day, (meta, raw) in zip((prior, current), (first, second)):
                rows, rejected, counts = stage(day, raw)
                if rows:
                    binds = ",".join("?" for _ in FIELDS)
                    con.executemany(f"INSERT INTO stg_order_snapshot VALUES ({binds})", rows)
                if rejected:
                    con.executemany("INSERT INTO qa_quarantine VALUES (?,?,?,?,?,?)", rejected)
                snapshot_audit[str(day)] = {
                    "source_sha256": meta["sha256"], "ingested": len(raw), "site_rows": meta["site_row_counts"],
                    **counts,
                    "staged_open_qty": sum(row[FIELDS.index("open_qty")] for row in rows),
                }
            con.execute(
                "CREATE TABLE fct_order_week_change AS " + (ROOT / "sql/changes.sql").read_text(),
                {"prior": prior, "current": current},
            )
            con.execute("ALTER TABLE fct_order_week_change ADD PRIMARY KEY(order_id,line_id)")
            write_csv(temp / "weekly_changes.csv", con.execute("SELECT * FROM fct_order_week_change ORDER BY order_id,line_id"))
            write_csv(temp / "planner_exceptions.csv", con.execute("""
                SELECT *, CASE WHEN transition='UNKNOWN' OR missing_date THEN 'Verify source data'
                    WHEN transition='UNOBSERVED' THEN 'Confirm line with owning team'
                    WHEN promise_at_risk OR overdue THEN 'Review expedite or replan'
                    ELSE 'Monitor revised plan' END AS next_action
                FROM fct_order_week_change
                WHERE transition IN ('DELAYED','UNOBSERVED','UNKNOWN','REOPENED')
                   OR promise_at_risk OR overdue OR missing_date
                ORDER BY current_promise NULLS LAST, current_qty DESC NULLS LAST, order_id,line_id
            """))
            write_csv(temp / "quarantine.csv", con.execute("SELECT * FROM qa_quarantine ORDER BY ALL"))
            statuses = dict(con.execute("SELECT transition,count(*) FROM fct_order_week_change GROUP BY 1").fetchall())
            overdue = con.execute("SELECT coalesce(sum(current_qty),0) FROM fct_order_week_change WHERE overdue AND transition <> 'UNKNOWN'").fetchone()[0]
            reliable_overdue = con.execute(
                "SELECT coalesce(sum(current_qty),0) FROM fct_order_week_change WHERE overdue AND NOT current_has_rejection"
            ).fetchone()[0]
            reporting = {
                "prior": str(prior), "current": str(current), "scope": first[0]["scope"],
                "snapshots": snapshot_audit, "transitions": statuses,
                "invalid_key_rows": con.execute("SELECT count(*) FROM qa_quarantine WHERE order_id='' OR line_id=''").fetchone()[0],
                "delayed_lines": statuses.get("DELAYED", 0), "overdue_open_qty_excluding_unknown": overdue,
                "overdue_open_qty_current_evidence": reliable_overdue,
            }
            (temp / "qa_report.json").write_text(json.dumps(reporting, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        for path in sorted(temp.iterdir()):
            path.replace(out / path.name)
    return reporting


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=ROOT / "data/fixtures")
    parser.add_argument("--prior", type=parse_day, default=date(2027, 1, 1))
    parser.add_argument("--current", type=parse_day, default=date(2027, 1, 8))
    parser.add_argument("--out", type=Path, default=Path("out"))
    args = parser.parse_args()
    try:
        summary = run(args.fixtures, args.prior, args.current, args.out)
    except InputError as exc:
        parser.exit(2, f"Comparison blocked: {exc}\n")
    print(f"{summary['prior']} to {summary['current']}: {summary['delayed_lines']} delayed line(s); outputs in {args.out}")


if __name__ == "__main__":
    main()
