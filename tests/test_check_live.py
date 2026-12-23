"""Cited-link rules of scripts/check_live.py, run against a simulated site. No network."""
import contextlib
import hashlib
import importlib.util
import io
import os
import socket
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_live", ROOT / "scripts" / "check_live.py")
check_live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_live)

BASE = "https://site.example"
CITED = "https://cited.example/page"
PAGES = [f"{BASE}/{n}.html" for n in range(5)]


class Response(io.BytesIO):
    status = 200


def run_check(cited_error):
    """Run the whole check on a healthy site whose one cited link raises cited_error."""
    clip = b"clip"
    files = {
        f"{BASE}/robots.txt": f"Sitemap: {BASE}/sitemap.xml".encode(),
        f"{BASE}/sitemap.xml": "".join(f"<loc>{u}</loc>" for u in PAGES).encode(),
        f"{BASE}/sample/sample-clip.webm": clip,
        f"{BASE}/sample/sample-clip.webm.ots": bytes(33) + hashlib.sha256(clip).digest(),
    }
    for u in PAGES:
        files[u] = (f'<link rel="canonical" href="{u}"><meta http-equiv="Content-Security-Policy" '
                    f'content="connect-src https://a.pool.opentimestamps.org"><a href="{CITED}">source</a>').encode()

    def urlopen(req, timeout=None):
        if req.full_url == CITED:
            raise cited_error
        return Response(files[req.full_url])

    out = io.StringIO()
    with mock.patch.object(check_live.urllib.request, "urlopen", urlopen), \
            mock.patch.object(check_live.time, "sleep"), \
            mock.patch.object(check_live, "stale_check", return_value=False), \
            mock.patch.object(check_live.sys, "argv", ["check_live.py", BASE]), \
            mock.patch.dict(os.environ), contextlib.redirect_stdout(out):
        os.environ.pop("GITHUB_OUTPUT", None)
        code = check_live.main()
    return code, out.getvalue()


def http(code):
    return urllib.error.HTTPError(CITED, code, "", {}, None)


class CitedLinkTest(unittest.TestCase):
    def test_418_is_a_warning_and_the_run_passes(self):
        code, out = run_check(http(418))
        self.assertEqual(code, 0, out)
        self.assertIn(f"::warning::cited link {CITED}: HTTP 418", out)
        self.assertNotIn("::error::", out)

    def test_refusals_and_temporary_errors_are_warnings(self):
        temporary_dns = urllib.error.URLError(socket.gaierror(socket.EAI_AGAIN, "try again"))
        for error in (*map(http, (401, 403, 408, 429, 500, 503)), temporary_dns, TimeoutError("timed out")):
            with self.subTest(error=error):
                code, out = run_check(error)
                self.assertEqual(code, 0, out)
                self.assertIn(f"::warning::cited link {CITED}", out)

    def test_gone_links_fail_the_run(self):
        no_such_host = urllib.error.URLError(socket.gaierror(socket.EAI_NONAME, "not known"))
        for error in (*map(http, (400, 404, 410)), no_such_host):
            with self.subTest(error=error):
                code, out = run_check(error)
                self.assertEqual(code, 1, out)
                self.assertIn(f"::error::cited link {CITED}", out)


if __name__ == "__main__":
    unittest.main()
