# Snapshot contract · v1

The sample export is a point-in-time extract of active lines plus retained terminal lines. This is a count/checksum contract, not proof of completeness upstream. Dates are ISO 8601, timestamps are UTC, and all quantities are whole units. A cutoff represents the end of that UTC date, and due-today is not treated as overdue.

| Field | Meaning and rule |
|---|---|
| `snapshot_date` | Date of observation, equals its manifest; part of the staging key. |
| `order_id, line_id` | Stable, nonempty string IDs; together with snapshot date they identify one line. Leading zeros are meaningful. |
| `site_id, part_id` | Fictional supply location and part key. Manifest site counts must include all raw records, even quarantined ones. |
| `customer_segment` | Fictional grouping, not a customer or personal identifier. |
| `promised_date` | Date committed to the customer, or blank if unknown. |
| `planned_ship_date` | Date as currently scheduled, or blank if unknown. |
| `open_qty` | Nonnegative integer unit count, independently compared between weeks. FULFILLED and CANCELLED require zero open units; contradictory rows are quarantined. |
| `status` | OPEN, ON_HOLD, FULFILLED, CANCELLED; normalized before staging. |
| `last_update_utc, source_row_id` | Source revision timestamp and raw lineage. Latest eligible timestamp wins; exact duplicate ties reduce to the lowest lineage ID. |
| `po_id, po_line_id` | Both blank or both present; optional trace to fictional purchase-order line. |

Each payload `orders_YYYY-MM-DD.csv` has a sibling JSON with cutoff date, completeness boolean, extraction scope, allowed sites, actual row counts per site, total raw row count, and SHA-256 of exact CSV bytes. A zero-row partition may be expressly recorded; an omitted partition is invalid. The fixture CSVs retain LF endings so hashes survive Windows checkout. For real deployments, source manifests must be generated and independently attested by the export job; keep archived, versioned originals. Revised CSV with a new hash requires a matching manifest and its hash appears in the run audit.

## Model rules and exclusions

- The typed stage stores one accepted row per snapshot date and line. Older revisions are counted as superseded, excess identical latest rows as duplicates. If the latest timestamp ties but business attributes differ, quarantine all latest conflicting rows rather than choose. Blank required identifiers, invalid statuses/dates/quantities and post-cutoff timestamps are quarantined. Empty optional dates are valid unknowns, not rejections. An identifiable rejected line has transition UNKNOWN, even if a different snapshot supplies a valid row; a rejection without a usable line key appears only in quarantine. A line with no valid staged row in either snapshot also appears only in quarantine.
- The DuckDB fact is keyed by `order_id,line_id` within the selected weekly pair. Transition precedence: identifiable quarantine → unknown; prior-only → unobserved; explicit current terminal state → fulfilled/cancelled; current-only nonterminal → new; terminal to nonterminal → reopened; incomplete comparable plans → unknown; otherwise compare planned ship dates. A retained terminal status does not establish that the event happened during the current week.
- Signed shift = current planned date minus previous planned date in calendar days; absolute shift is available separately. The primary current-evidence metric (`overdue_open_qty_current_evidence`) sums open/held positive units with a valid promised date before the current cutoff and no identifiable rejection for that key in the current snapshot. A missing planned date, or a rejected prior-week row, may make the movement UNKNOWN without hiding reliable current overdue evidence. `current_has_rejection` identifies where the current evidence must be verified; the row-level flags show the staged evidence, not proof it is usable. The legacy `overdue_open_qty_excluding_unknown` remains in the JSON for existing consumers and additionally excludes all UNKNOWN transitions. Promise-at-risk flags plans later than promise for open/held positive units. Unknown dates are flagged separately; an unavailable date is not a negative result. Exception sort: current promise ascending with missing last, then current quantity descending, then line key.
- Featured example: `SO-017` line 1 links `SITE-A / PART-017` to `PO-017` line 1. This is a documentation link across independently runnable fixtures, not a claim that the backlog tracks on-hand or open supplier PO units.

## Deterministic outputs

The fixture generator is deliberately small rather than randomized: each edge case has an observable outcome. Raw files stay read-only during a run. The CSV is hashed and parsed from the same immutable bytes; this detects discrepancies, but is not a guarantee of upstream exporter completeness. Input validation happens before output creation; transformation outputs first write to a temporary directory, then replace individual files. Single-writer use only; do not treat a directory of independently replaced files as an atomic dataset.
