"""Security & API tests for the local server (no files are deleted)."""

import http.client
import json
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opensweep import server  # noqa: E402


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def req(self, method, path, body=None, token=True, host="127.0.0.1"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Host": f"{host}:{self.port}", "Content-Type": "application/json"}
        if token:
            headers["X-Token"] = server.TOKEN
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        r = c.getresponse()
        data = r.read()
        return r.status, data, dict(r.getheaders())

    def test_index_served_with_token_and_csp(self):
        st, data, h = self.req("GET", "/", token=False)
        self.assertEqual(st, 200)
        self.assertIn(server.TOKEN.encode(), data)
        self.assertNotIn(b"__TOKEN__", data)
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])

    def test_nav_round_trip_and_validation(self):
        st, _, _ = self.req("POST", "/api/nav", {"page": "junk!run"})
        self.assertEqual(st, 200)
        st, data, _ = self.req("GET", "/api/nav")
        self.assertEqual(json.loads(data)["page"], "junk!run")
        st, data, _ = self.req("GET", "/api/nav")
        self.assertIsNone(json.loads(data)["page"])  # consumed once
        st, _, _ = self.req("POST", "/api/nav", {"page": "javascript:alert(1)"})
        self.assertEqual(st, 400)
        st, _, _ = self.req("POST", "/api/nav", {"page": "junk"}, token=False)
        self.assertEqual(st, 401)

    def test_open_url_only_project_pages(self):
        from unittest import mock
        with mock.patch.object(server.webbrowser, "open") as op:
            st, _, _ = self.req("POST", "/api/open_url", {"url": "https://github.com/xtuae/opensweep/releases"})
            self.assertEqual(st, 200)
            for bad in ["https://evil.example.com/", "http://github.com/xtuae/opensweep", "https://github.com/xtuae/opensweep.evil.com",
                        "file:///etc/passwd", "https://github.com/someone/else"]:
                st, _, _ = self.req("POST", "/api/open_url", {"url": bad})
                self.assertEqual(st, 400, bad)
        op.assert_called_once_with("https://github.com/xtuae/opensweep/releases")

    def test_app_window_endpoints(self):
        from unittest import mock
        st, data, _ = self.req("GET", "/api/app")
        self.assertEqual(json.loads(data), {"window": False})
        st, _, _ = self.req("POST", "/api/app/minimize", {})
        self.assertEqual(st, 409)  # no native window in tests / browser mode
        st, _, _ = self.req("POST", "/api/app/show", {})
        self.assertEqual(st, 409)
        win = mock.Mock()
        with mock.patch.object(server, "_window", win):
            st, _, _ = self.req("POST", "/api/app/show", {})
        self.assertEqual(st, 200)
        win.restore.assert_called_once()
        win.show.assert_called_once()
        with mock.patch.object(server, "_quit") as q:
            st, _, _ = self.req("POST", "/api/app/quit", {})
            self.assertEqual(st, 200)
            import time as _t
            _t.sleep(0.2)
        q.assert_called_once()
        st, _, _ = self.req("POST", "/api/app/quit", {}, token=False)
        self.assertEqual(st, 401)

    def test_api_requires_token(self):
        for method, path in [("GET", "/api/system"), ("POST", "/api/clean/junk"), ("POST", "/api/trash")]:
            st, _, _ = self.req(method, path, body={} if method == "POST" else None, token=False)
            self.assertEqual(st, 401, path)

    def test_wrong_token_rejected(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/api/system", headers={"X-Token": "nope", "Host": "127.0.0.1"})
        self.assertEqual(c.getresponse().status, 401)

    def test_dns_rebinding_blocked(self):
        st, _, _ = self.req("GET", "/api/system", host="evil.example.com")
        self.assertEqual(st, 403)
        st, _, _ = self.req("GET", "/", host="evil.example.com", token=False)
        self.assertEqual(st, 403)

    def test_system_endpoint(self):
        st, data, _ = self.req("GET", "/api/system")
        self.assertEqual(st, 200)
        self.assertIn("disk", json.loads(data))

    def test_junk_scan_job_lifecycle(self):
        st, data, _ = self.req("POST", "/api/scan/junk", body={})
        self.assertEqual(st, 200)
        job = json.loads(data)["job"]
        for _ in range(240):
            st, data, _ = self.req("GET", f"/api/job/{job}")
            j = json.loads(data)
            if j["status"] != "running":
                break
            time.sleep(0.25)
        self.assertEqual(j["status"], "done", j.get("error"))
        self.assertIsInstance(j["result"], list)
        self.assertNotIn("cancel", j)

    def test_trash_endpoint_refuses_system_paths(self):
        target = "C:\\Windows\\System32" if sys.platform.startswith("win") else "/etc/hosts"
        st, data, _ = self.req("POST", "/api/trash", body={"paths": [target]})
        job = json.loads(data)["job"]
        for _ in range(40):
            j = json.loads(self.req("GET", f"/api/job/{job}")[1])
            if j["status"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(j["result"]["moved"], 0)
        self.assertTrue(j["result"]["errors"])
        self.assertTrue(Path(target).exists())

    def test_clean_endpoint_refuses_arbitrary_path(self):
        p = Path(__file__)  # this very test file must survive
        st, data, _ = self.req("POST", "/api/clean/junk", body={"selection": {"user_cache": [str(p)], "temp": [str(p)]}})
        job = json.loads(data)["job"]
        for _ in range(40):
            j = json.loads(self.req("GET", f"/api/job/{job}")[1])
            if j["status"] != "running":
                break
            time.sleep(0.1)
        self.assertTrue(p.exists())
        self.assertEqual(j["result"]["freed"], 0)

    def test_unknown_app_rejected(self):
        st, _, _ = self.req("POST", "/api/apps/uninstall", body={"id": "/System/Applications/Mail.app"})
        self.assertEqual(st, 404)

    def test_oversized_body_rejected(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.putrequest("POST", "/api/trash")
        c.putheader("Host", "127.0.0.1")
        c.putheader("X-Token", server.TOKEN)
        c.putheader("Content-Length", str(50_000_000))
        c.endheaders()
        self.assertEqual(c.getresponse().status, 413)

    def test_unknown_routes_404(self):
        self.assertEqual(self.req("GET", "/api/nope")[0], 404)
        self.assertEqual(self.req("GET", "/../../etc/passwd", token=False)[0], 404)


if __name__ == "__main__":
    unittest.main()
