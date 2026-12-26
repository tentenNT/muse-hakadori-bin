import json
import sys
import tempfile
import types
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from probe import EditionConflict, check_gemini, record_run, register_edition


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

    def test_register_edition_concurrent_same_content(self):
        barrier = threading.Barrier(8)

        def register():
            barrier.wait()
            return register_edition(
                self.db, "2026-12-27-morning", "hash-a"
            )["status"]

        with ThreadPoolExecutor(max_workers=8) as executor:
            statuses = list(executor.map(lambda _: register(), range(8)))

        self.assertEqual(statuses.count("created"), 1)
        self.assertEqual(statuses.count("existing"), 7)

    def test_check_gemini_minimizes_credential_error(self):
        fake = types.ModuleType("dynamic_credentials")

        def fail(*args, **kwargs):
            raise RuntimeError("secret-like-value")

        fake.add_surrogate_to_request = fail
        fake.read_json_response = lambda response: {}
        original = sys.modules.get("dynamic_credentials")
        sys.modules["dynamic_credentials"] = fake
        try:
            result = check_gemini("example-model")
        finally:
            if original is None:
                del sys.modules["dynamic_credentials"]
            else:
                sys.modules["dynamic_credentials"] = original

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_category"], "RuntimeError")
        self.assertNotIn("secret-like-value", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
