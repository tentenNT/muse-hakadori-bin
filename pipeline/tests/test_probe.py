import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from probe import EditionConflict, record_run, register_edition


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "probe.sqlite3"

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_run_persists_across_connections(self):
        self.assertEqual(record_run(self.db)["run_count"], 1)
        self.assertEqual(record_run(self.db)["run_count"], 2)

    def test_register_edition_is_idempotent(self):
        first = register_edition(self.db, "2026-12-27-morning", "hash-a")
        second = register_edition(self.db, "2026-12-27-morning", "hash-a")
        self.assertEqual(first["status"], "created")
        self.assertEqual(second["status"], "existing")

    def test_register_edition_rejects_different_content(self):
        register_edition(self.db, "2026-12-27-morning", "hash-a")
        with self.assertRaises(EditionConflict):
            register_edition(self.db, "2026-12-27-morning", "hash-b")


if __name__ == "__main__":
    unittest.main()
