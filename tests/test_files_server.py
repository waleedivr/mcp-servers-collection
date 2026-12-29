import json
import tempfile
import unittest
from pathlib import Path

from tests.support import spawn, tool_names


class FilesServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        (cls.root / "notes").mkdir()
        (cls.root / "notes" / "todo.txt").write_text("buy milk\ncall the bank\n", encoding="utf-8")
        (cls.root / "app.py").write_text("import os\n\ndef main():\n    return os.getcwd()\n", encoding="utf-8")
        (cls.root / "big.txt").write_text("x" * 5000, encoding="utf-8")
        cls.client = spawn("servers.files_server", "--root", str(cls.root))

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.tmp.cleanup()

    def test_tool_surface(self):
        self.assertEqual(tool_names(self.client), ["file_info", "list_directory", "read_file", "search_text"])

    def test_list_directory(self):
        listing = self.client.call_json("list_directory", {})
        names = {entry["path"] for entry in listing["entries"]}
        self.assertEqual(names, {"app.py", "big.txt", "notes"})

    def test_list_directory_recursive(self):
        listing = self.client.call_json("list_directory", {"path": "notes", "recursive": True})
        self.assertIn("notes/todo.txt", {entry["path"] for entry in listing["entries"]})

    def test_read_file(self):
        payload = self.client.call_json("read_file", {"path": "notes/todo.txt"})
        self.assertIn("buy milk", payload["content"])
        self.assertFalse(payload["truncated"])

    def test_read_file_truncates(self):
        payload = self.client.call_json("read_file", {"path": "big.txt", "max_bytes": 100})
        self.assertTrue(payload["truncated"])
        self.assertEqual(len(payload["content"]), 100)

    def test_search_text(self):
        payload = self.client.call_json("search_text", {"pattern": "BANK", "glob": "*.txt"})
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["matches"][0]["path"], "notes/todo.txt")

    def test_file_info_counts_lines(self):
        payload = self.client.call_json("file_info", {"path": "app.py"})
        self.assertEqual(payload["type"], "file")
        self.assertEqual(payload["lines"], 4)

    def test_sandbox_escape_is_refused(self):
        for path in ("../secret.txt", "/etc/passwd"):
            result = self.client.call_tool("read_file", {"path": path})
            self.assertTrue(result["isError"], path)
            self.assertIn("root", result["content"][0]["text"].lower())

    def test_missing_file_is_an_error_not_a_crash(self):
        result = self.client.call_tool("read_file", {"path": "nope.txt"})
        self.assertTrue(result["isError"])
        self.assertIn("no such file", result["content"][0]["text"])

    def test_bad_regex_is_reported(self):
        result = self.client.call_tool("search_text", {"pattern": "["})
        self.assertTrue(result["isError"])


if __name__ == "__main__":
    unittest.main()
