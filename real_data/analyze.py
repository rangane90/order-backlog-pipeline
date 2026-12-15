"""Generate a point-in-time procurement evidence dashboard from BPI 2019 XES."""
import argparse
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import urllib.request
from xml.etree import ElementTree as ET

DOI = "https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1"
GZIP_URL = "https://icpmconference.org/2019/wp-content/uploads/sites/6/2019/01/log_IEEE.xes_.gz"
GZIP_SHA = "43edc7abe7b53c75f53f91b6720ba20878de8a3216b5202ae22a0442b92e9c9a"
XES_MD5 = "4eb909242351193a61e1c15b9c3cc814"
START = date(2018, 1, 1)
END = date(2019, 1, 1)
AS_OF = [date(2018, m, monthrange(2018, m)[1]) for m in range(1, 13)]
CREATE = "Create Purchase Order Item"
RECEIPT = "Record Goods Receipt"
REVERSE = "Cancel Goods Receipt"
DELETE = "Delete Purchase Order Item"
RESTORE = "Reactivate Purchase Order Item"
KEY_EVENTS = {CREATE, RECEIPT, REVERSE, DELETE, RESTORE}
STATE_KEYS = ("unlogged", "evidence", "reversal", "delete_mark")
BUCKET_KEYS = ("lt30", "30to59", "60to89", "90plus")


def digest(path, algorithm="sha256"):
    h = hashlib.new(algorithm)
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_source(path, download=False):
    if not path.exists():
        if not download or path.suffix != ".gz":
            raise ValueError("Supply the original .xes or .xes.gz, or use --download with a .gz destination.")
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            try:
                with urllib.request.urlopen(GZIP_URL, timeout=45) as response:
                    remaining = 20 * 1024 * 1024
                    while chunk := response.read(1024 * 1024):
                        remaining -= len(chunk)
                        if remaining < 0:
                            raise ValueError("Archive exceeds size bound.")
                        out.write(chunk)
                out.close()
                if digest(temporary) != GZIP_SHA:
                    raise ValueError("Unexpected archive checksum.")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
    if path.suffix == ".gz":
        if digest(path) != GZIP_SHA:
            raise ValueError("Archive checksum mismatch: expected the conference-hosted original gzip.")
    elif digest(path, "md5") != XES_MD5:
        raise ValueError("XES checksum mismatch: expected original 4TU release.")


def tag(element):
    return element.tag.rsplit("}", 1)[-1]


def named(element, key):
    for child in element:
        if child.get("key") == key:
            return child.get("value")
    return None


def stamp(value):
    # Parse exact timestamps for ordering within a day; the dashboard cuts at
    # midnight UTC on the following day.
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("Expected timestamp with offset")
    return t.astimezone(timezone.utc)


def traces(source):
    elements = ET.iterparse(source, events=("start", "end"))
    _, root = next(elements)
    if tag(root) != "log":
        raise ValueError("Expected XES log.")
    for phase, elem in elements:
        if phase != "end" or tag(elem) != "trace":
            continue
        required = named(elem, "Goods Receipt")
        if required not in {"true", "false"}:
            raise ValueError("Unexpected Goods Receipt flag")
        significant, activity = [], Counter()
        for seq, event in enumerate(child for child in elem if tag(child) == "event"):
            name = named(event, "concept:name")
            if name is None:
                raise ValueError("Missing activity")
            activity[name] += 1
            if name in KEY_EVENTS:
                significant.append((stamp(named(event, "time:timestamp")), seq, name))
        yield required == "true", sorted(significant), activity
        elem.clear()
        root.remove(elem)


def bucket(age):
    if age < 0:
        raise ValueError("Cannot age a future order.")
    return BUCKET_KEYS[min(age // 30, 3)]


def blank(day):
    return {"date": day.isoformat(), "created": 0, "age": {b: 0 for b in BUCKET_KEYS},
            **dict.fromkeys(STATE_KEYS, 0)}


def summarize_line(required, events, snapshots):
    if not required:
        return "receipt_not_required"
    creates = [(t, seq) for t, seq, label in events if label == CREATE]
    if not creates:
        return "no_creation"
    created, created_seq = min(creates)
    if not START <= created.date() < END:
        return "outside_creation_cohort"
    after_creation = [e for e in events if e[:2] >= (created, created_seq) and e[2] != CREATE]
    receipt, reverse, deleted = False, False, False
    ix = 0
    for cutoff, result in zip(AS_OF, snapshots):
        if created.date() > cutoff:
            continue
        while ix < len(after_creation) and after_creation[ix][0].date() <= cutoff:
            label = after_creation[ix][2]
            receipt |= label == RECEIPT
            reverse |= label == REVERSE
            if label == DELETE:
                deleted = True
            elif label == RESTORE:
                deleted = False
            ix += 1
        state = "delete_mark" if deleted else "reversal" if reverse else "evidence" if receipt else "unlogged"
        result["created"] += 1
        result[state] += 1
        if state == "unlogged":
            result["age"][bucket((cutoff - created.date()).days)] += 1
    return "in_cohort"


def analyze(path):
    counts, activities = Counter(), Counter()
    snapshots = [blank(day) for day in AS_OF]
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as source:
        for required, events, activity in traces(source):
            activities.update(activity)
            counts[summarize_line(required, events, snapshots)] += 1
    if sum(counts.values()) != 251734 or sum(activities.values()) != 1595923:
        raise ValueError("Parsed trace/event counts do not match publisher's release")
    for result in snapshots:
        if sum(result[k] for k in STATE_KEYS) != result["created"]:
            raise ValueError("Nonconserving snapshot")
        if sum(result["age"].values()) != result["unlogged"]:
            raise ValueError("Nonconserving age buckets")
    if len(activities) != 42:
        raise ValueError("Unexpected activity catalogue")
    return {"source": {"doi": DOI, "traces": sum(counts.values()), "events": sum(activities.values()),
                       "archive_sha256": GZIP_SHA, "xes_md5": XES_MD5,
                       "license": "CC BY 4.0", "creation_cohort": dict(sorted(counts.items())),
                       "key_event_counts": {k: activities[k] for k in sorted(KEY_EVENTS)}},
            "snapshots": snapshots}


def write_demo(report, output):
    template = Path(__file__).with_name("template.html").read_text(encoding="utf-8")
    if template.count("__REPORT__") != 1:
        raise ValueError("Missing/duplicate data placeholder.")
    blob = json.dumps(report, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    output.write_text(template.replace("__REPORT__", blob), encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(".bpi-cache/bpi2019.xes.gz"))
    parser.add_argument("--download", action="store_true", help="Download and verify the conference archive if missing.")
    parser.add_argument("--output", type=Path, default=Path("index.html"))
    parser.add_argument("--report", type=Path, help="Optional aggregate JSON output.")
    args = parser.parse_args()
    ensure_source(args.source, args.download)
    report = analyze(args.source)
    write_demo(report, args.output)
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=True, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"source": report["source"], "first": report["snapshots"][0], "last": report["snapshots"][-1]}, indent=2))


if __name__ == "__main__":
    main()
