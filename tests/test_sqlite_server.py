import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.support import spawn, tool_names


class SQLiteServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = Path(cls.tmp.name) / "shop.db"
        conn = sqlite3.connect(cls.db)
        conn.executescript(
            """
            CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT);
            CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, total REAL);
            INSERT INTO customers (name, city) VALUES ('Waleed', 'Cairo'), ('Mona', 'Alexandria'), ('Omar', 'Giza');
            INSERT INTO orders (customer_id, total) VALUES (1, 250.5), (1, 99.0), (2, 410.0);
            """
        )
        conn.commit()
        conn.close()
        cls.client = spawn("servers.sqlite_server", "--db", str(cls.db))

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.tmp.cleanup()

    def test_tool_surface(self):
        self.assertEqual(tool_names(self.client), ["describe_table", "list_tables", "query"])

    def test_list_tables_counts_rows(self):
        payload = self.client.call_json("list_tables", {})
        counts = {table["name"]: table["rows"] for table in payload["tables"]}
        self.assertEqual(counts, {"customers": 3, "orders": 3})

    def test_describe_table(self):
        payload = self.client.call_json("describe_table", {"table": "customers"})
        columns = {column["name"]: column for column in payload["columns"]}
        self.assertTrue(columns["id"]["primary_key"])
        self.assertFalse(columns["name"]["not_null"] is False)

    def test_select_query_with_join(self):
        payload = self.client.call_json(
            "query",
            {
                "sql": "SELECT c.name, SUM(o.total) AS spent FROM customers c "
                "JOIN orders o ON o.customer_id = c.id GROUP BY c.name ORDER BY spent DESC"
            },
        )
        self.assertEqual(payload["columns"], ["name", "spent"])
        self.assertEqual([row["name"] for row in payload["rows"]], ["Mona", "Waleed"])
        self.assertAlmostEqual(payload["rows"][1]["spent"], 349.5)
        self.assertAlmostEqual(payload["rows"][0]["spent"], 410.0)

    def test_row_limit_is_applied(self):
        payload = self.client.call_json("query", {"sql": "SELECT * FROM customers", "limit": 2})
        self.assertEqual(payload["row_count"], 2)
        self.assertTrue(payload["truncated"])

    def test_writes_are_refused(self):
        for sql in (
            "INSERT INTO customers (name) VALUES ('X')",
            "UPDATE customers SET name = 'X'",
            "DELETE FROM customers",
            "DROP TABLE customers",
            "SELECT 1; DROP TABLE customers",
        ):
            result = self.client.call_tool("query", {"sql": sql})
            self.assertTrue(result["isError"], sql)

    def test_database_is_untouched_after_refused_write(self):
        self.client.call_tool("query", {"sql": "DELETE FROM customers"})
        payload = self.client.call_json("query", {"sql": "SELECT COUNT(*) AS n FROM customers"})
        self.assertEqual(payload["rows"][0]["n"], 3)


if __name__ == "__main__":
    unittest.main()
