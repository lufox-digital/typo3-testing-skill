#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
"""Behaviour tests for skills/typo3-testing/scripts/compare-pages.py.

A local HTTP server plays the website. Standard library only; run with
"python3 tests/test_compare_pages.py".
"""

from __future__ import annotations

import base64
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "skills/typo3-testing/scripts/compare-pages.py"
)


def page(
    text: str,
    mark: str = "1790000000",
    nonce: str = "a",
    links: str = "",
    script: str = "1",
) -> str:
    return (
        f'<html><head><link href="/_assets/{"0" * 32}/main.css?{mark}">'
        f'<script nonce="{nonce}">var hidden = {script};</script></head>'
        f"<body><p>{text}</p>{links}</body></html>"
    )


class ComparePagesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.site: dict[str, tuple[int, str | bytes]] = {}
        self.auth: str | None = None
        self.content_type = "text/html; charset=utf-8"
        case = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = case.site.get(self.path, (404, page("Not found")))
                if case.auth and self.headers.get("Authorization") != case.auth:
                    status, body = 401, ""
                self.send_response(status)
                if status in {301, 302}:
                    self.send_header("Location", str(body))
                    body = ""
                self.send_header("Content-Type", case.content_type)
                self.end_headers()
                self.wfile.write(body if isinstance(body, bytes) else body.encode())

            def log_message(self, format, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        self.list = self.dir / "paths.txt"
        self.list.write_text("/\n/a\n")
        self.site = {"/": (200, page("Start")), "/a": (200, page("Alpha beta"))}

    def run_script(self, *args: object, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, **env},
        )

    def snap(self, name: str) -> None:
        result = self.run_script("snap", self.base, self.list, self.dir / name)
        self.assertEqual(result.returncode, 0, result.stderr)

    def diff(self) -> subprocess.CompletedProcess:
        return self.run_script("diff", self.dir / "before", self.dir / "after")

    def test_nonce_and_mark_are_no_difference_and_the_new_mark_is_counted(self):
        self.snap("before")
        self.site["/"] = (200, page("Start", mark="1790000999", nonce="b"))
        self.snap("after")
        result = self.diff()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(
            "0 with other text or links, 0 with other markup only", result.stdout
        )
        self.assertIn("1 pages (new mark), not shown for 1 (old mark)", result.stdout)

    def test_changed_text_is_shown(self):
        self.snap("before")
        self.site["/a"] = (200, page("Alpha gamma"))
        self.snap("after")
        result = self.diff()
        self.assertEqual(result.returncode, 1)
        self.assertIn("1 place(s): 'beta' -> 'gamma'", result.stdout)
        self.assertIn("other text or links: /a\n", result.stdout)
        self.assertIn(
            "1 with other text or links, 0 with other markup only", result.stdout
        )

    def test_changed_script_is_markup_and_not_text(self):
        self.snap("before")
        self.site["/a"] = (200, page("Alpha beta", script="2"))
        self.snap("after")
        result = self.diff()
        self.assertEqual(result.returncode, 0)
        self.assertIn(
            "0 with other text or links, 1 with other markup only", result.stdout
        )
        self.assertIn("other markup only: /a\n", result.stdout)

    def test_changed_link_target_is_a_difference(self):
        self.site["/a"] = (200, page("x", links='<a href="/old">y</a>'))
        self.snap("before")
        self.site["/a"] = (200, page("x", links='<a href="/new">y</a>'))
        self.snap("after")
        self.assertEqual(self.diff().returncode, 1)

    def test_changed_markup_alone_is_counted_and_passes(self):
        self.snap("before")
        self.site["/a"] = (200, page("Alpha <b>beta</b>"))
        self.snap("after")
        result = self.diff()
        self.assertEqual(result.returncode, 0)
        self.assertIn("1 with other markup", result.stdout)

    def test_changed_redirect_target_is_a_difference(self):
        self.site["/a"] = (301, "/a/")
        self.snap("before")
        self.site["/a"] = (301, "/b/")
        self.snap("after")
        result = self.diff()
        self.assertEqual(result.returncode, 1)
        self.assertIn("/a: 301 /a/ ", result.stdout)
        self.assertIn(" -> 301 /b/ ", result.stdout)

    def test_changed_byte_of_another_charset_is_a_difference(self):
        self.site["/a"] = (200, page("B\u00e4r").encode("latin-1"))
        self.snap("before")
        self.site["/a"] = (200, page("B\u00f6r").encode("latin-1"))
        self.snap("after")
        self.assertEqual(self.diff().returncode, 1)

    def test_changed_content_type_is_a_difference(self):
        self.snap("before")
        self.content_type = "text/html; charset=iso-8859-1"
        self.snap("after")
        result = self.diff()
        self.assertEqual(result.returncode, 1)
        self.assertIn("2 with another status, target or type", result.stdout)

    def test_changed_content_type_does_not_hide_changed_text(self):
        self.snap("before")
        self.content_type = "text/html"
        self.site["/a"] = (200, page("Alpha gamma"))
        self.snap("after")
        self.assertIn("1 with other text or links", self.diff().stdout)

    def test_case_of_the_content_type_is_no_difference(self):
        self.snap("before")
        self.content_type = "text/html; charset=UTF-8"
        self.snap("after")
        self.assertEqual(self.diff().returncode, 0)

    def test_changed_button_label_is_a_difference(self):
        button = '<input type="submit" value="{}">'
        self.site["/a"] = (200, page("x", links=button.format("Send")))
        self.snap("before")
        self.site["/a"] = (200, page("x", links=button.format("Go")))
        self.snap("after")
        self.assertEqual(self.diff().returncode, 1)

    def test_long_values_are_shown_from_the_place_that_differs(self):
        link = '<a href="/x?cHash={}">y</a>'
        self.site["/a"] = (200, page("x", links=link.format("0" * 200 + "1")))
        self.snap("before")
        self.site["/a"] = (200, page("x", links=link.format("0" * 200 + "2")))
        self.snap("after")
        self.assertRegex(self.diff().stdout, r"01\].* -> .*02\]")

    def test_thousands_of_changed_words_do_not_take_minutes(self):
        def table(offset: int) -> str:
            return " ".join(f"row {i} {i * 7 + offset}" for i in range(8000))

        self.site["/a"] = (200, page(table(0)))
        self.snap("before")
        self.site["/a"] = (200, page(table(1)))
        self.snap("after")
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "diff",
                self.dir / "before",
                self.dir / "after",
            ],
            check=False,
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 1)

    def test_page_without_mark_is_reported_as_not_shown(self):
        self.site["/a"] = (200, "<html><body>static</body></html>")
        self.snap("before")
        self.snap("after")
        self.assertIn("1 (no mark)", self.diff().stdout)

    def test_different_page_sets_cannot_be_compared(self):
        self.snap("before")
        self.list.write_text("/\n")
        self.snap("after")
        self.assertEqual(self.diff().returncode, 2)

    def test_missing_snapshot_cannot_be_compared(self):
        self.snap("before")
        self.assertEqual(self.diff().returncode, 2)

    def test_snap_without_an_answer_fails(self):
        result = self.run_script(
            "snap", "http://127.0.0.1:1", self.list, self.dir / "before"
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("2x no answer", result.stdout)

    def test_snapshot_without_answers_cannot_be_compared(self):
        self.snap("before")
        self.run_script("snap", "http://127.0.0.1:1", self.list, self.dir / "after")
        result = self.diff()
        self.assertEqual(result.returncode, 2)
        self.assertIn("no answer for 2 pages", result.stderr)

    def test_no_entry_can_name_another_host(self):
        self.list.write_text("/\n@127.0.0.1:1/\n", "utf-8")
        result = self.run_script("snap", self.base, self.list, self.dir / "before")
        self.assertEqual(result.returncode, 2)
        self.assertIn("do not start with a slash", result.stderr)
        self.list.write_text("/x\u2028@127.0.0.1:1/\n", "utf-8")
        result = self.run_script("snap", self.base, self.list, self.dir / "before")
        self.assertEqual((result.returncode, result.stdout), (0, "1x 404\n"))

    def test_crawl_stays_on_the_host_and_skips_files(self):
        links = (
            '<a href="/a#top">a</a><a href="https://example.org/b">b</a>'
            '<a href="/fileadmin/c.html">c</a><a href="/d.pdf">d</a>'
            '<a href="/gone">e</a>'
        )
        self.site["/"] = (200, page("Start", links=links))
        # A page that links back must not come into the list twice.
        self.site["/a"] = (
            200,
            page("Alpha", links='<a href="/">s</a><a href="/a">a</a>'),
        )
        for path in ("/b", "/fileadmin/c.html", "/d.pdf"):
            self.site[path] = (200, page("Must not be in the list"))
        self.assertEqual(self.run_script("crawl", self.base, self.list).returncode, 0)
        self.assertEqual(self.list.read_text(), "/\n/a\n")

    def test_crawl_follows_the_redirect_of_the_start_page(self):
        self.site = {"/": (302, "/de/"), "/de/": (200, page("Start"))}
        self.assertEqual(self.run_script("crawl", self.base, self.list).returncode, 0)
        self.assertEqual(self.list.read_text(), "/de/\n")

    def test_crawl_names_the_reason_when_it_finds_no_page(self):
        self.site = {}
        result = self.run_script("crawl", self.base, self.list)
        self.assertEqual(result.returncode, 2)
        self.assertIn("no page found: / answers 404", result.stderr)
        self.site = {"/": (301, "https://www.example.org/")}
        result = self.run_script("crawl", self.base, self.list)
        self.assertEqual(result.returncode, 2)
        self.assertIn("/ answers 301 https://www.example.org/", result.stderr)

    def test_crawl_accepts_addresses_that_are_not_encoded(self):
        links = '<a href="/\u00fc b">a</a><a href="http://[x">b</a><a href="/a">c</a>'
        self.site["/"] = (200, page("Start", links=links))
        self.site["/%C3%BC%20b"] = (200, page("Umlaut"))
        new = self.dir / "new" / "paths.txt"
        self.assertEqual(self.run_script("crawl", self.base, new).returncode, 0)
        self.assertEqual(new.read_text("utf-8"), "/\n/\u00fc b\n/a\n")

    def test_basic_authentication_comes_from_the_environment(self):
        self.auth = "Basic " + base64.b64encode(b"user:pass").decode()
        out = self.dir / "before"
        denied = self.run_script("snap", self.base, self.list, out)
        self.assertIn("2x 401", denied.stdout)
        allowed = self.run_script(
            "snap", self.base, self.list, out, PAGES_AUTH="user:pass"
        )
        self.assertIn("2x 200", allowed.stdout)


if __name__ == "__main__":
    unittest.main()
