# Procurement receipt evidence as of month-end

[Open the interactive case](https://rangane90.github.io/rangane90/backlog/real-data/?asof=2018-12-31) · [Open the original fictional PO-017 story](https://rangane90.github.io/rangane90/backlog/)

**Decision:** Which purchase-order lines warrant checking for receipt evidence, based only on what the event log shows by a reporting date? Use an age threshold to prioritize review; do not treat the threshold as a promised date or a service target.

## Result on the published release

At **2018-12-31 UTC**, 250,623 lines in scope had been created. Among them:

| Evidence state by cutoff | PO lines |
|---|---:|
| Neither receipt nor reversal logged, without active delete mark | 13,824 |
| Receipt logged, no reversal or active delete mark | 226,063 |
| Receipt reversal logged, without active delete mark | 2,370 |
| Active delete mark observed | 8,366 |
| **Total** | **250,623** |

Within the 13,824 without evidence, **2,512 were at least 60 calendar days old** (582 aged 60–89 days and 1,930 aged 90+). This is a review queue, not proof of overdue deliveries, stockouts, or unfulfilled balances. All twelve month-end views reconcile to mutually exclusive state totals. Aggregates use the full source; there is no analyst-picked sample.

## Method and source boundaries

- One XES trace is one purchase-document line. The official release contains 251,734 traces and 1,595,923 events. The analysis scope is explicit line creation in calendar 2018 and a final-published case-level `Goods Receipt=true` attribute: 1,044 records were excluded by the flag and 67 more by the creation year. The flag is not an historical snapshot, and may not reflect a line's value at the cutoff.
- Sort selected events by normalized UTC timestamp and original row position on ties. Use the first explicit `Create Purchase Order Item` event as the age anchor, ignore event evidence before it, and consume only event times through each month-end. The data does not provide ingestion timestamps, so this is an event-time reconstruction, not an audit of what was knowable from the reporting system on the day.
- A delete mark overrides the other display buckets but is not called a commercial cancellation. An explicit reactivation clears the mark; the source contains 543 reactivation events in the full log. Any `Cancel Goods Receipt` makes reconciliation necessary, even if other receipts also exist. This is intentionally conservative: events are not paired and no line-level delivered quantity is inferred.
- Carry age is elapsed calendar days since creation. The browser only consumes monthly aggregate counts; it does not load source exports, pick staff, supplier IDs, order identifiers, or values. Do not combine these records with the fictional PO-017 chain. [Inventory](https://rangane90.github.io/rangane90/inventory/real-data/) and [Project Controls](https://rangane90.github.io/rangane90/project-controls/real-data/) use independent datasets.

## Reproduce

From the repository root with Python 3.11+ (standard library only):

```sh
python3 real_data/analyze.py --download --source /tmp/bpi2019.xes.gz --output /tmp/backlog-case.html --report /tmp/backlog-report.json
python3 -m unittest discover -s real_data -p 'test_analyze.py' -v
cmp real_data/index.html /tmp/backlog-case.html
node real_data/test_demo.cjs
```

Omit `--download` for the cached official conference archive or an original 4TU `.xes`. For an independent check, run `gzip -dc /tmp/bpi2019.xes.gz | md5sum`: the decompressed bytes match the 4TU file MD5 `4eb909242351193a61e1c15b9c3cc814` (728,558,522 bytes). The conference archive's pinned SHA-256 is `43edc7abe7b53c75f53f91b6720ba20878de8a3216b5202ae22a0442b92e9c9a`. Do not commit the downloaded data.

**Attribution:** van Dongen, B.F. (2019), [BPI Challenge 2019](https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1), 4TU.ResearchData, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). [Conference release and source definitions](https://icpmconference.org/2019/icpm-2019/contests-challenges/bpi-challenge-2019/). This project derives monthly cohort, status and age counts from the published anonymized event log.
