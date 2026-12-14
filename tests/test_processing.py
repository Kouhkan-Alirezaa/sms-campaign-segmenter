from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from sms_segmenter.constants import FileKind, ProcessMode
from sms_segmenter.models import ProcessingRequest
from sms_segmenter.processing import ProcessingEngine
from sms_segmenter.errors import ProcessingCancelled

from .helpers import make_repository, write_csv


def read_output_mobiles(version: dict) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for item in version["files"]:
        with Path(item["stored_path"]).open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            next(reader)
            result.setdefault(item["campaign_code"], []).extend(row[0] for row in reader if row)
    return result


class ProcessingTests(unittest.TestCase):
    def test_full_processing_dedup_previous_overlap_and_chunks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repository, user_id = make_repository(root / "data")
            plan_id = repository.create_plan("روز آزمون", "14050610", ProcessMode.FULL, True, user_id)
            campaign_a = repository.add_campaign(plan_id, "A", "کمپین الف", "P1", 2, user_id)
            campaign_b = repository.add_campaign(plan_id, "B", "کمپین ب", "P2", 2, user_id)
            a_file = write_csv(
                root / "a.csv",
                ["09120000001", "+989120000002", "09120000002", "bad", "09120000003"],
            )
            b_file = write_csv(root / "b.csv", ["09120000002", "۰۹۱۲۰۰۰۰۰۰۴"])
            previous = write_csv(root / "previous.csv", ["09120000003"])
            repository.add_file(plan_id, a_file, user_id, campaign_id=campaign_a, kind=FileKind.CAMPAIGN_INPUT)
            repository.add_file(plan_id, b_file, user_id, campaign_id=campaign_b, kind=FileKind.CAMPAIGN_INPUT)
            repository.add_file(plan_id, previous, user_id, campaign_id=None, kind=FileKind.PREVIOUS_SEND)

            engine = ProcessingEngine(repository)
            result = engine.run(ProcessingRequest(plan_id, user_id, ProcessMode.FULL))
            version = repository.get_output_version(result.output_version_id)
            mobiles = read_output_mobiles(version)
            self.assertEqual(mobiles["A"], ["09120000001", "09120000002"])
            self.assertEqual(mobiles["B"], ["09120000004"])
            run = repository.get_run(result.run_id)
            a_stats = next(item for item in run["campaign_results"] if item["campaign_code"] == "A")
            b_stats = next(item for item in run["campaign_results"] if item["campaign_code"] == "B")
            self.assertEqual(a_stats["duplicate_count"], 1)
            self.assertEqual(a_stats["invalid_count"], 1)
            self.assertEqual(a_stats["previous_send_count"], 1)
            self.assertEqual(b_stats["overlap_lost_count"], 1)
            self.assertTrue(all(item["passed"] for item in run["quality_checks"]))
            self.assertTrue(result.manifest_path.is_file())

    def test_incremental_reserves_base_and_keeps_lineage(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repository, user_id = make_repository(root / "data")
            plan_id = repository.create_plan("افزایشی", "14050611", ProcessMode.FULL, False, user_id)
            campaign_a = repository.add_campaign(plan_id, "A", "کمپین الف", "P1", 100, user_id)
            a_file = write_csv(root / "a.csv", ["09120000001", "09120000002"])
            repository.add_file(plan_id, a_file, user_id, campaign_id=campaign_a, kind=FileKind.CAMPAIGN_INPUT)
            engine = ProcessingEngine(repository)
            first = engine.run(ProcessingRequest(plan_id, user_id, ProcessMode.FULL))

            campaign_b = repository.add_campaign(plan_id, "B", "کمپین ب", "P2", 100, user_id)
            b_file = write_csv(root / "b.csv", ["09120000002", "09120000003"])
            repository.add_file(plan_id, b_file, user_id, campaign_id=campaign_b, kind=FileKind.CAMPAIGN_INPUT)
            current = repository.get_plan(plan_id)
            repository.update_plan(plan_id, current["revision"], user_id, process_mode=ProcessMode.INCREMENTAL)

            second = engine.run(
                ProcessingRequest(plan_id, user_id, ProcessMode.INCREMENTAL, base_output_version_id=first.output_version_id)
            )
            version = repository.get_output_version(second.output_version_id)
            mobiles = read_output_mobiles(version)
            self.assertEqual(mobiles["A"], ["09120000001", "09120000002"])
            self.assertEqual(mobiles["B"], ["09120000003"])
            self.assertEqual(version["base_output_version_id"], first.output_version_id)
            self.assertTrue(any(item["inherited_from_output_file_id"] for item in version["files"] if item["campaign_code"] == "A"))

    def test_registered_send_is_automatic_history_for_same_day(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repository, user_id = make_repository(root / "data")
            engine = ProcessingEngine(repository)
            first_plan = repository.create_plan("اول", "14050612", ProcessMode.FULL, False, user_id)
            first_campaign = repository.add_campaign(first_plan, "A", "کمپین اول", "P1", 100, user_id)
            first_file = write_csv(root / "first.csv", ["09120000001"])
            repository.add_file(first_plan, first_file, user_id, campaign_id=first_campaign, kind=FileKind.CAMPAIGN_INPUT)
            first = engine.run(ProcessingRequest(first_plan, user_id, ProcessMode.FULL))
            repository.mark_output_sent(first.output_version_id, user_id, "2026-09-01 10:00:00")

            second_plan = repository.create_plan("دوم", "14050612", ProcessMode.FULL, False, user_id)
            second_campaign = repository.add_campaign(second_plan, "B", "کمپین دوم", "P2", 100, user_id)
            second_file = write_csv(root / "second.csv", ["09120000001", "09120000005"])
            repository.add_file(second_plan, second_file, user_id, campaign_id=second_campaign, kind=FileKind.CAMPAIGN_INPUT)
            second = engine.run(ProcessingRequest(second_plan, user_id, ProcessMode.FULL))
            version = repository.get_output_version(second.output_version_id)
            self.assertEqual(read_output_mobiles(version)["B"], ["09120000005"])
            run = repository.get_run(second.run_id)
            self.assertEqual(run["campaign_results"][0]["previous_send_count"], 1)

    def test_cancel_and_retry_reuses_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repository, user_id = make_repository(root / "data")
            plan_id = repository.create_plan("Retry", "14050613", ProcessMode.FULL, False, user_id)
            campaign = repository.add_campaign(plan_id, "A", "کمپین", "P", 100, user_id)
            source = write_csv(root / "input.csv", ["09120000001", "09120000002"])
            repository.add_file(plan_id, source, user_id, campaign_id=campaign, kind=FileKind.CAMPAIGN_INPUT)
            engine = ProcessingEngine(repository)
            with self.assertRaises(ProcessingCancelled):
                engine.run(
                    ProcessingRequest(plan_id, user_id, ProcessMode.FULL),
                    cancel_check=lambda: True,
                )
            cancelled = repository.list_runs(limit=1)[0]
            self.assertEqual(cancelled["status"], "CANCELLED")
            retry = engine.run(
                ProcessingRequest(
                    plan_id,
                    user_id,
                    ProcessMode.FULL,
                    retry_of_run_id=cancelled["id"],
                )
            )
            retry_row = repository.get_run(retry.run_id)
            self.assertEqual(retry_row["retry_of_run_id"], cancelled["id"])
            self.assertEqual(retry_row["snapshot_id"], cancelled["snapshot_id"])


if __name__ == "__main__":
    unittest.main()
