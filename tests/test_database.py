import tempfile
import unittest
from pathlib import Path

from openworld.db import Database


class DatabaseTests(unittest.TestCase):
    def test_case_ingestion_and_export(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "test.sqlite3")
            case = db.create_investigation("Example investigation", "Testing entity and evidence persistence")
            job_id = db.create_job("domain.investigate", "io", {"target": "example.com"}, case["id"])
            result = {
                "primary_entity": {"type": "domain", "value": "example.com"},
                "entities": [
                    {"type": "domain", "value": "example.com", "metadata": {"source": "input"}},
                    {"type": "ip", "value": "192.0.2.1", "metadata": {"source": "test"}},
                ],
                "relationships": [
                    {"source_type": "domain", "source": "example.com", "target_type": "ip", "target": "192.0.2.1", "type": "resolves-to"}
                ],
                "source_urls": ["https://example.com/"],
            }
            db.update_job(job_id, status="completed", result_json="{}")
            db.ingest_job_result(job_id, case["id"], "domain.investigate", result)
            exported = db.export_investigation(case["id"])
            self.assertEqual(len(exported["entities"]), 2)
            self.assertEqual(len(exported["relationships"]), 1)
            self.assertEqual(len(exported["observations"]), 1)
            self.assertEqual(exported["observations"][0]["source_url"], "https://example.com/")


if __name__ == "__main__":
    unittest.main()
