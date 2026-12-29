#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
"""Compare the pages of a website before and after a rollout.

  compare-pages.py crawl BASE LIST [--max N]   write the paths found from / to LIST
  compare-pages.py snap BASE LIST DIR          store each page of LIST in DIR
  compare-pages.py diff BEFORE AFTER [--show N] [--mark REGEX]

BASE is the scheme and the host, for example https://www.example.org. "crawl" and
"snap" only send GET requests, at most four at a time. "snap" stores a redirect as a
redirect. "crawl" leaves out query strings, so add an address such as
/index.php?id=2 to LIST by hand. It stops after ten requests for each page of --max.
For a site behind HTTP basic authentication, set PAGES_AUTH=user:password in the
environment. The password is sent over https only, or to this computer.

"diff" compares the status, the redirect target, the content type, and the visible
text with the targets of the links. It also counts the pages with the same text whose
markup changed after nonces, timestamps and hashes of assets are removed. A space that
was added or removed next to a tag changes the markup and not the text.

The mark is a value that changes with each deployment. The default is the
timestamp that TYPO3 appends to CSS and JavaScript files. A page whose mark
changed was rendered after the rollout. A page without a mark, or with the old
mark, shows nothing about the rollout.

Exit codes: 0 no difference in status, target, type, text or links, 1 differences,
2 the snapshots cannot be compared. Standard library only.
"""

from __future__ import annotations

import argparse
import base64
import collections
import concurrent.futures
import difflib
import hashlib
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

DEFAULT_MARK = r"\.(?:css|js)\?(\d{9,11})\b"
LOCAL = {"localhost", "127.0.0.1", "::1"}
NO_PAGE = re.compile(
    r"^/(typo3|fileadmin|_assets|typo3temp)(/|$)"
    r"|\.(pdf|jpe?g|png|gif|svg|webp|zip|docx?|xlsx?|ics|vcf|mp4)$",
    re.IGNORECASE,
)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url: str) -> tuple[int, str, str, bytes]:
    """Status, Location, Content-Type and body. Status 0: no complete answer."""
    url = quote(url, safe="/:?#[]@!$&'()*+,;=%~")
    request = urllib.request.Request(url, headers={"User-Agent": "compare-pages"})
    if auth := os.environ.get("PAGES_AUTH"):
        token = base64.b64encode(auth.encode()).decode()
        request.add_header("Authorization", f"Basic {token}")
    try:
        try:
            answer = urllib.request.build_opener(NoRedirect).open(request, timeout=40)
        except urllib.error.HTTPError as error:
            answer = error
        with answer:
            head = answer.headers
            kind = head.get("Content-Type", "")
            status = answer.status or 0
            return status, head.get("Location", ""), kind, answer.read()
    except (OSError, http.client.HTTPException) as error:
        return 0, str(error), "", b""


class Text(HTMLParser):
    """The words, link targets and image texts of a page, in order."""

    SILENT = frozenset({"script", "style", "noscript", "template"})
    BUTTONS = frozenset({"submit", "button", "reset"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.words: list[str] = []
        self.links: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag in self.SILENT:
            self.hidden += 1
        if self.hidden:
            return
        if tag == "a" and values.get("href"):
            self.links.append(values["href"])
            self.words.append(f"[a {values['href']}]")
        if tag == "img" and values.get("alt"):
            self.words.append(f"[img {values['alt']}]")
        if tag == "input" and (values.get("type") or "").lower() in self.BUTTONS:
            self.words.append(f"[button {values.get('value')}]")

    def handle_endtag(self, tag):
        if tag in self.SILENT and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.words += data.split()


def parse(body: str) -> Text:
    text = Text()
    text.feed(body)
    text.close()
    return text


def words(page: dict) -> list[str]:
    """The visible words of a stored page. Only HTML has tags to leave out."""
    if is_html(page.get("type", "")):
        return parse(page["body"]).words
    return page["body"].split()


def markup(body: str) -> str:
    body = re.sub(r'nonce="[^"]*"', 'nonce=""', body)
    body = re.sub(r"\?\d{9,11}\b", "", body)
    return re.sub(r"/_assets/[0-9a-f]{32}/", "/_assets/", body)


def paths_on_host(base: str, path: str, links: list[str]) -> list[str]:
    """The paths of the links that lead to a page of the same host."""
    paths = []
    for link in links:
        try:
            target = urlsplit(urljoin(base + path, link))
        except ValueError:
            continue
        found = target.path or "/"
        if target.netloc == urlsplit(base).netloc and not NO_PAGE.search(found):
            paths.append(found)
    return paths


def is_html(kind: str) -> bool:
    """An answer without a type counts as HTML."""
    return not kind or "html" in kind.lower()


def read_answer(
    status: int, location: str, kind: str, body: bytes
) -> tuple[bool, list[str]]:
    """Whether the answer is a page, and the links to follow."""
    if status == 200 and is_html(kind):
        return True, parse(body.decode("utf-8", "replace")).links
    return False, [location] if status in {301, 302, 303, 307, 308} else []


def crawl(base: str, limit: int) -> list[str]:
    todo, seen, pages = ["/"], {"/"}, []
    start = ""
    # A redirect is no page, so the number of pages alone would never end a chain of them.
    requests = 10 * limit
    while todo and len(pages) < limit and requests:
        requests -= 1
        path = todo.pop(0)
        status, location, kind, body = fetch(base + path)
        is_page, links = read_answer(status, location, kind, body)
        if is_page:
            pages.append(path)
        start = start or f"/ answers {status or 'nothing'} {location}".rstrip()
        for new in paths_on_host(base, path, links):
            if new not in seen:
                seen.add(new)
                todo.append(new)
    if not pages:
        print(f"no page found: {start}", file=sys.stderr)
    elif not requests:
        print(f"stopped after {10 * limit} requests", file=sys.stderr)
    return pages


def snap(base: str, paths: list[str], out: Path) -> dict[str, dict]:
    out.mkdir(parents=True, exist_ok=True)

    def one(path: str) -> tuple[str, dict]:
        status, location, kind, body = fetch(base + path)
        name = hashlib.sha256(path.encode()).hexdigest()[:16] + ".html"
        (out / name).write_bytes(body)
        answer = {"status": status, "location": location, "type": kind}
        return path, {**answer, "file": name}

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        index = dict(pool.map(one, dict.fromkeys(paths)))
    (out / "index.json").write_text(json.dumps(index, indent=1))
    return index


def load(folder: Path) -> dict[str, dict]:
    index = json.loads((folder / "index.json").read_text())
    for page in index.values():
        # surrogateescape keeps two different bytes of another charset different
        body = (folder / page["file"]).read_bytes()
        page["body"] = body.decode("utf-8", "surrogateescape")
        page["answer"] = (
            f"{page['status']} {page['location']} {page.get('type', '').lower()}"
        )
    return index


def changed_places(x: list[str], y: list[str]) -> list[tuple[str, str]]:
    """The replaced words of two texts, each pair cut to the part that differs."""
    start = len(os.path.commonprefix([x, y]))
    x, y = x[start:], y[start:]
    end = len(os.path.commonprefix([x[::-1], y[::-1]]))
    x, y = x[: len(x) - end], y[: len(y) - end]
    places = []
    # Without autojunk, thousands of changed words take minutes.
    matcher = difflib.SequenceMatcher(None, x, y, autojunk=len(x) + len(y) > 4000)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op != "equal":
            was, now = " ".join(x[i1:i2]), " ".join(y[j1:j2])
            cut = max(0, len(os.path.commonprefix([was, now])) - 40)
            places.append((was[cut : cut + 100], now[cut : cut + 100]))
    return places


def listed(paths: list[str], show: int) -> str:
    rest = f" and {len(paths) - show} more" if len(paths) > show else ""
    return ", ".join(paths[:show]) + rest


def obstacle(old: dict[str, dict], new: dict[str, dict]) -> str:
    """Why the two snapshots cannot be compared, or an empty string."""
    if not old or old.keys() != new.keys():
        return "the snapshots hold different pages, or none"
    silent = [p for p in old if not (old[p]["status"] and new[p]["status"])]
    if silent:
        return f"no answer for {len(silent)} pages: {silent[:5]}"
    return ""


def mark_kind(mark: str, was: str, now: str) -> str:
    marks = set(re.findall(mark, now))
    if not marks:
        return "none"
    return "new" if marks - set(re.findall(mark, was)) else "old"


def print_changes(
    changes: collections.Counter, other: dict[str, list[str]], show: int
) -> None:
    for (was, now), places in changes.most_common(show):
        print(f"{places} place(s): {was!r} -> {now!r}")
    for kind, label in (("text", "text or links"), ("markup", "markup only")):
        if other[kind]:
            print(f"other {label}: {listed(other[kind], show)}")


def diff(before: Path, after: Path, mark: str, show: int) -> int:
    try:
        old, new = load(before), load(after)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"cannot read the snapshots: {error!r}", file=sys.stderr)
        return 2
    if reason := obstacle(old, new):
        print(reason, file=sys.stderr)
        return 2
    count: collections.Counter = collections.Counter()
    changes: collections.Counter = collections.Counter()
    other: dict[str, list[str]] = {"answer": [], "text": [], "markup": []}
    for path in old:
        a, b = old[path], new[path]
        count["mark " + mark_kind(mark, a["body"], b["body"])] += 1
        if a["answer"] != b["answer"]:
            other["answer"].append(path)
            print(f"{path}: {a['answer']} -> {b['answer']}")
        if (a["status"], a["location"]) != (b["status"], b["location"]):
            continue
        x, y = words(a), words(b)
        if x != y:
            other["text"].append(path)
            changes.update(changed_places(x, y))
        elif markup(a["body"]) != markup(b["body"]):
            other["markup"].append(path)
    print_changes(changes, other, show)
    print(
        f"{len(old)} pages: {len(other['answer'])} with another status, target or type, "
        f"{len(other['text'])} with other text or links, "
        f"{len(other['markup'])} with other markup only"
    )
    print(
        f"rendered after the rollout: {count['mark new']} pages (new mark), "
        f"not shown for {count['mark old']} (old mark) and {count['mark none']} (no mark)"
    )
    return 1 if other["answer"] or other["text"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("crawl")
    sub.add_argument("base")
    sub.add_argument("list", type=Path)
    sub.add_argument("--max", type=int, default=100)
    sub = commands.add_parser("snap")
    sub.add_argument("base")
    sub.add_argument("list", type=Path)
    sub.add_argument("dir", type=Path)
    sub = commands.add_parser("diff")
    sub.add_argument("before", type=Path)
    sub.add_argument("after", type=Path)
    sub.add_argument("--show", type=int, default=20)
    sub.add_argument("--mark", default=DEFAULT_MARK)
    args = parser.parse_args(argv)
    if args.command == "diff":
        return diff(args.before, args.after, args.mark, args.show)
    base = args.base.rstrip("/")
    target = urlsplit(base)
    if (
        os.environ.get("PAGES_AUTH")
        and target.scheme != "https"
        and target.hostname not in LOCAL
    ):
        print("PAGES_AUTH needs an https address", file=sys.stderr)
        return 2
    if args.command == "crawl":
        args.list.parent.mkdir(parents=True, exist_ok=True)
        pages = crawl(base, args.max)
        args.list.write_text("".join(f"{p}\n" for p in pages), "utf-8")
        print(f"{len(pages)} pages")
        return 0 if pages else 2
    # Only "\n" ends an entry, and an entry starts with "/". Otherwise BASE and an entry
    # such as "@example.org/" name another host, which gets the password of PAGES_AUTH.
    paths = [line for line in args.list.read_text("utf-8").split("\n") if line]
    if wrong := [path for path in paths if not path.startswith("/")]:
        print(f"these entries do not start with a slash: {wrong[:5]}", file=sys.stderr)
        return 2
    states = collections.Counter(
        p["status"] for p in snap(base, paths, args.dir).values()
    )
    print(", ".join(f"{n}x {status or 'no answer'}" for status, n in states.items()))
    return 2 if states[0] or not paths else 0


if __name__ == "__main__":
    sys.exit(main())
