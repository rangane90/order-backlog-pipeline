"""Generate reproducible synthetic records and checksum manifests."""
from collections import Counter
import csv
from hashlib import sha256
import json

from src.pipeline import FIELDS, ROOT

OUT = ROOT / "data/fixtures"


def generate():
    OUT.mkdir(parents=True, exist_ok=True)
    for day in ("2027-01-01", "2027-01-08"):
        later = day.endswith("08")
        rows = []

        def add(order, *, site="SITE-A", part="PART-044", promise="2027-01-12", plan="2027-01-12",
                qty=4, status="OPEN", hour="08", po="", stamp=None):
            id_ = f"ROW-{len(rows)+1:03}"
            rows.append((day, order, "1", site, part, "Industrial", promise, plan, qty, status,
                         stamp or f"{day}T{hour}:00:00Z", id_, po, "1" if po else ""))

        add("SO-017", part="PART-017", promise="2027-01-08", plan="2027-01-22" if later else "2027-01-08", qty=12, po="PO-017")
        add("SO-021", site="SITE-B", plan="2027-01-10" if later else "2027-01-14", qty=8)
        add("SO-023", qty=5 if later else 4)
        add("SO-025", site="SITE-B", qty=0 if later else 4, status="FULFILLED" if later else "OPEN")
        add("SO-026", site="SITE-B", qty=0 if later else 4, status="CANCELLED" if later else "OPEN")
        add("SO-027", promise="2027-01-07", plan="2027-01-08" if later else "2027-01-07", qty=6)
        add("SO-031", qty=3 if later else 0, status="OPEN" if later else "CANCELLED")
        if later:
            add("SO-028", site="SITE-B")
            add("SO-029", site="SITE-B", plan="")
            add("SO-023", qty=5)  # Exact business duplicate, distinct raw lineage.
            add("SO-023", qty=4, hour="07")  # Superseded.
            add("SO-030", plan="2027-01-15")
            add("SO-030", plan="2027-01-16")  # Same timestamp, conflicting content.
            add("", site="SITE-B")
        else:
            add("SO-024", site="SITE-B")  # Unobserved next week, not a cancellation.
            add("SO-029", site="SITE-B")
            add("SO-030")
        src = OUT / f"orders_{day}.csv"
        with src.open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(FIELDS)
            writer.writerows(rows)
        meta = {
            "snapshot_date": day,
            "complete": True,
            "scope": "Rheinwerk Industrial / active and retained terminal order lines",
            "expected_sites": ["SITE-A", "SITE-B"],
            "row_count": len(rows),
            "site_row_counts": dict(Counter(row[3] for row in rows)),
            "sha256": sha256(src.read_bytes()).hexdigest(),
        }
        src.with_suffix(".json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    generate()
