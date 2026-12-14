from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sms_segmenter.constants import FileKind, ProcessMode
from sms_segmenter.errors import RevisionConflictError
from sms_segmenter.models import ProcessingRequest
from sms_segmenter.processing import ProcessingEngine

from .helpers import make_repository, write_csv


class RepositoryTests(unittest.TestCase):
    def test_revision_conflict_prevents_silent_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            repository, user_id = make_repository(Path(temp) / "data")
            plan_id = repository.create_plan("Plan", "14050620", ProcessMode.FULL, False, user_id)
            repository.update_plan(plan_id, 1, user_id, title="Updated")
            with self.assertRaises(RevisionConflictError):
                repository.update_plan(plan_id, 1, user_id, title="Stale write")
            self.assertEqual(repository.get_plan(plan_id)["title"], "Updated")

    def test_download_is_audited_but_does_not_mark_sent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repository, user_id = make_repository(root / "data")
            plan_id = repository.create_plan("Plan", "14050621", ProcessMode.FULL, False, user_id)
            campaign = repository.add_campaign(plan_id, "A", "Campaign", "P", 100, user_id)
            source = write_csv(root / "input.csv", ["09120000001"])
            repository.add_file(plan_id, source, user_id, campaign_id=campaign, kind=FileKind.CAMPAIGN_INPUT)
            result = ProcessingEngine(repository).run(ProcessingRequest(plan_id, user_id, ProcessMode.FULL))
            version = repository.get_output_version(result.output_version_id)
            repository.register_download(version["files"][0]["id"], user_id)
            self.assertEqual(repository.get_output_version(result.output_version_id)["status"], "READY")
            self.assertEqual(repository.get_plan(plan_id)["status"], "COMPLETED")


if __name__ == "__main__":
    unittest.main()
