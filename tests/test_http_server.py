import http.server
import threading
import unittest
from functools import partial

from tests.support import spawn, tool_names


class _Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - stdlib naming
        if self.path == "/hello":
            body = b"hello from the local test server"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/hello")
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


class HTTPServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.client = spawn("servers.http_server", "--allow-domain", "127.0.0.1")

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def test_tool_surface(self):
        self.assertEqual(tool_names(self.client), ["fetch_url", "list_allowed_domains"])

    def test_allowed_domains(self):
        self.assertEqual(self.client.call_json("list_allowed_domains", {})["domains"], ["127.0.0.1"])

    def test_fetch_ok(self):
        payload = self.client.call_json("fetch_url", {"url": self.url("/hello")})
        self.assertEqual(payload["status"], 200)
        self.assertIn("hello from the local test server", payload["body"])

    def test_follows_redirect(self):
        payload = self.client.call_json("fetch_url", {"url": self.url("/redirect")})
        self.assertEqual(payload["status"], 200)
        self.assertTrue(payload["final_url"].endswith("/hello"))

    def test_blocked_domain(self):
        result = self.client.call_tool("fetch_url", {"url": "https://example.com/"})
        self.assertTrue(result["isError"])
        self.assertIn("domain not allowed", result["content"][0]["text"])

    def test_non_http_scheme_refused(self):
        result = self.client.call_tool("fetch_url", {"url": "file:///etc/passwd"})
        self.assertTrue(result["isError"])

    def test_http_error_is_reported(self):
        result = self.client.call_tool("fetch_url", {"url": self.url("/missing")})
        self.assertTrue(result["isError"])
        self.assertIn("404", result["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
