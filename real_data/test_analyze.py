import gzip
from io import BytesIO
from pathlib import Path
import tempfile
import unittest

import analyze as a


def records(*events):
    return sorted((a.stamp(when + "Z"), i, task) for i, (when, task) in enumerate(events))


class ReceiptEvidenceTests(unittest.TestCase):
    def fixture(self):
        return [a.blank(day) for day in a.AS_OF]

    def test_future_receipt_does_not_change_previous_month(self):
        s = self.fixture()
        a.summarize_line(True, records(("2018-01-01T10:00:00", a.CREATE),
                                       ("2018-03-01T00:00:00", a.RECEIPT)), s)
        self.assertEqual((s[0]["unlogged"], s[1]["unlogged"], s[2]["evidence"]), (1, 1, 1))
        self.assertEqual(s[0]["age"]["30to59"], 1)

    def test_same_month_end_timestamp_is_included(self):
        s = self.fixture()
        a.summarize_line(True, records(("2018-01-01T10:00:00", a.CREATE),
                                       ("2018-01-31T23:59:59", a.RECEIPT)), s)
        self.assertEqual(s[0]["evidence"], 1)

    def test_precreation_event_does_not_supply_evidence(self):
        s = self.fixture()
        a.summarize_line(True, records(("2018-01-01T10:00:00", a.RECEIPT),
                                       ("2018-03-01T00:00:00", a.CREATE)), s)
        self.assertEqual(s[0]["created"], 0)
        self.assertEqual(s[2]["unlogged"], 1)

    def test_known_reversal_requires_review_even_after_new_receipt(self):
        s = self.fixture()
        a.summarize_line(True, records(("2018-01-01T10:00:00", a.CREATE),
                                       ("2018-01-03T11:00:00", a.RECEIPT),
                                       ("2018-02-01T15:00:00", a.REVERSE),
                                       ("2018-03-01T15:00:00", a.RECEIPT)), s)
        self.assertEqual(s[0]["evidence"], 1)
        self.assertEqual((s[1]["reversal"], s[2]["reversal"]), (1, 1))

    def test_delete_mark_not_receipt_if_both_logged(self):
        s = self.fixture()
        a.summarize_line(True, records(("2018-01-01T10:00:00", a.CREATE),
                                       ("2018-01-02T10:00:00", a.RECEIPT),
                                       ("2018-02-01T10:00:00", a.DELETE),
                                       ("2018-03-01T10:00:00", a.RESTORE)), s)
        self.assertEqual((s[0]["evidence"], s[1]["delete_mark"], s[2]["evidence"]), (1, 1, 1))
        self.assertEqual(sum(s[1][k] for k in a.STATE_KEYS), s[1]["created"])

    def test_no_future_population(self):
        s = self.fixture()
        for flag, events, reason in [
            (False, records(("2018-01-01T10:00:00", a.CREATE)), "receipt_not_required"),
            (True, records(("2017-12-01T10:00:00", a.CREATE)), "outside_creation_cohort"),
            (True, records(("2018-01-01T10:00:00", a.RECEIPT)), "no_creation"),
        ]:
            self.assertEqual(a.summarize_line(flag, events, s), reason)
        self.assertTrue(all(x["created"] == 0 for x in s))

    def test_age_buckets_boundaries_and_negative_guard(self):
        self.assertEqual([a.bucket(i) for i in [0,29,30,59,60,89,90,900]],
                         ["lt30","lt30","30to59","30to59","60to89","60to89","90plus","90plus"])
        with self.assertRaises(ValueError):
            a.bucket(-1)

    def test_parser_keeps_source_order_on_time_tie_and_drops_identifiers(self):
        xml = f"""<log xmlns="https://xes.test/"><trace>
        <string key="concept:name" value="sensitive-order-id"/>
        <boolean key="Goods Receipt" value="true"/>
        <string key="Vendor" value="sensitive-vendor-id"/>
        <event><string key="concept:name" value="{a.REVERSE}"/><date key="time:timestamp" value="2018-01-01T04:00:00-03:00"/></event>
        <event><string key="concept:name" value="{a.RECEIPT}"/><date key="time:timestamp" value="2018-01-01T07:00:00Z"/></event>
        </trace></log>"""
        parsed = list(a.traces(BytesIO(xml.encode())))
        self.assertEqual([x[-1] for x in parsed[0][1]], [a.REVERSE, a.RECEIPT])
        self.assertNotIn("sensitive-", repr(parsed))

    def test_hash_rejects_modified_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "fake.xes.gz"
            p.write_bytes(gzip.compress(b"<log/>"))
            with self.assertRaisesRegex(ValueError, "checksum"):
                a.ensure_source(p)


if __name__ == "__main__":
    unittest.main()
