"""GitHub as this check sees it, served over HTTP: one repository, and what is posted on it."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

OWNER, LANE, DEV, DEV2, REVIEWER, REVIEWER2, WORKFLOW, STRANGER = 1, 10, 20, 21, 30, 31, 40, 99
REPO, REPO_ID = "acme/widget", 555
ZERO, HEAD, OLD, OLDER = "0" * 40, "a" * 40, "b" * 40, "c" * 40
POLICY = f"""
schema = 1
protected = ["src/auth/**", "compose*.yml", "scripts/deploy.sh"]
[repository]
name = "{REPO}"
id = {REPO_ID}
base = "main"
[owner]
id = {OWNER}
[releases]
checks = ["tests", "integration"]
[[identity]]
id = {LANE}
label = "a lane"
role = "lane"
[[identity]]
id = {DEV}
label = "the implementing role"
role = "implementer"
branch = "role/dev/"
allowed = ["docs/**", "src/**", "requirements/*.lock"]
reviewers = [{REVIEWER}]
[[identity]]
id = {DEV2}
label = "the other implementing role"
role = "implementer"
branch = "role/dev2/"
forbidden = ["src/core/**"]
reviewers = [{REVIEWER}, {REVIEWER2}]
[[identity]]
id = {REVIEWER}
label = "the reviewing role"
role = "reviewer"
[[identity]]
id = {REVIEWER2}
label = "the second reviewing role"
role = "reviewer"
[refresh]
branch = "deps/refresh-"
author = {DEV}
pusher = {WORKFLOW}
allowed = ["requirements/*.lock"]
"""
#: What the owner adds to it, for a program to merge routine changes.
GRANT = '[grant]\nroutine = ["docs/**", "src/**"]\n'


def account(who: int | None) -> dict | None:
    return None if who is None else {"id": who, "login": f"account-{who}", "type": "User"}


class Change:
    """One pull request. By default: the implementing role's, one file, approved by both."""

    def __init__(
        self, number: int = 7, author: int | None = DEV, branch: str = "role/dev/x"
    ) -> None:
        self.number, self.author, self.branch, self.head = number, author, branch, HEAD
        self.base, self.state, self.head_repo = "main", "open", REPO_ID
        self.files: list[tuple[str, str | None]] = [("docs/a.md", None)]
        self.lines: list[int | None] = [author]
        self.pushes: list[tuple] = [(author, "branch_creation", ZERO, HEAD)]
        self.reviews: list[tuple] = [(REVIEWER, "APPROVED", HEAD), (OWNER, "APPROVED", HEAD)]
        self.files_changed: int | None = None
        self.commits_total: int | None = None
        self.files_at: str | None = None
        self.removed: set[str] = set()

    def pull(self) -> dict:
        return {
            "number": self.number,
            "state": self.state,
            "user": account(self.author),
            "head": {
                "sha": self.head,
                "ref": self.branch,
                "repo": None if self.head_repo is None else {"id": self.head_repo},
            },
            "base": {"ref": self.base, "repo": {"id": REPO_ID}},
            "changed_files": len(self.files) if self.files_changed is None else self.files_changed,
            "commits": len(self.lines) if self.commits_total is None else self.commits_total,
        }

    def rows(self, kind: str) -> list[dict]:
        if kind == "files":
            url = "https://api.github.com/repositories/555/contents/x?ref="
            rows = []
            for new, old in self.files:
                gone = new in self.removed
                at = "d" * 40 if gone else self.files_at or self.head
                status = "removed" if gone else "renamed" if old else "modified"
                rows.append({"filename": new, "status": status, "contents_url": url + at})
                rows[-1] |= {"previous_filename": old} if old else {}
            return rows
        if kind == "commits":
            return [{"sha": f"{n:040d}", "author": account(a)} for n, a in enumerate(self.lines)]
        return [
            {
                "id": n,
                "user": account(who),
                "state": state,
                "commit_id": commit,
                "submitted_at": f"2026-01-01T00:00:{n:02d}Z",
            }
            for n, (who, state, commit) in enumerate(self.reviews)
        ]


class Hub:
    def __init__(self) -> None:
        self.changes: dict[int, Change] = {}
        self.asked: list[str] = []
        #: What each address was sent as a sign-in, or None.
        self.tokens: dict[str, str | None] = {}
        self.releases: list[dict] = []
        self.issues: list[dict] = []
        #: Every result on every commit, as it stands: (commit, status, conclusion, summary).
        self.runs: dict[int, dict] = {}
        self.page_size = 100
        #: Called with each request before it is answered: to change the world in mid-judgement.
        self.before: Callable[[str], None] = lambda asked: None
        #: Answers to give instead, by the request's start: (status, body, headers).
        self.instead: dict[str, tuple[int, object, dict]] = {}
        #: Other repositories' answers, by theirs: a function of the method, the rest and the body.
        self.others: dict[str, Callable[[str, str, object], tuple[int, object, dict]]] = {}
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if body and self.headers["Content-Type"] != "application/gzip":
                    body = json.loads(body)
                hub.tokens[self.path] = self.headers["Authorization"]
                status, answer, headers = hub.answer(self.command, self.path, body or None)
                raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
                self.send_response(status)
                for name, value in {"Content-Length": str(len(raw)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PATCH = do_PUT = _answer

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.api = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def add(self, change: Change) -> Change:
        self.changes[change.number] = change
        return change

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def answer(self, method: str, url: str, body: dict | None) -> tuple[int, object, dict]:
        asked = f"{method} {url}"
        self.asked.append(asked)
        self.before(asked)
        for start, given in self.instead.items():
            if asked.startswith(start):
                return given
        for start, other in self.others.items():
            if url.startswith(start):
                return other(method, url.removeprefix(start), body)
        if url.startswith("/user/"):
            return 200, {"login": f"account-{url.rpartition('/')[2]}"}, {}
        parts, query = urlsplit(url).path.split("/")[4:], parse_qs(urlsplit(url).query)
        if method == "POST" and parts == ["issues"]:
            self.issues.append({"state": "open", **body})
            return 201, {}, {}
        if parts == ["issues"]:
            asked = query.get("state", ["open"])[0]
            return self._page(url, query, [i for i in self.issues if asked in ("all", i["state"])])
        if parts == ["releases"]:
            return self._page(url, query, self.releases)
        if method == "PATCH" and parts[0] == "releases":
            (row,) = (row for row in self.releases if row["id"] == int(parts[1]))
            row |= body
            return 200, row, {}
        if parts == []:
            return 200, {"id": REPO_ID}, {}
        if method == "POST" and parts == ["check-runs"]:
            self.runs[len(self.runs) + 1] = {"summary": "", "conclusion": None, **body}
            return 201, {"id": len(self.runs)}, {}
        if method == "PATCH" and parts[0] == "check-runs":
            self.runs[int(parts[1])] |= {k: v for k, v in body.items() if k != "output"}
            self.runs[int(parts[1])] |= {"summary": body["output"]["summary"]}
            return 200, {}, {}
        if parts == ["pulls"]:
            base = query.get("base", [None])[0]
            rows = [c.pull() for c in self.changes.values() if c.state == "open"]
            return self._page(url, query, [r for r in rows if base in (None, r["base"]["ref"])])
        if parts == ["activity"]:
            rows = [
                {"actor": account(who), "activity_type": kind, "before": before, "after": after}
                for c in self.changes.values()
                if query["ref"] == [f"refs/heads/{c.branch}"]
                for who, kind, before, after in c.pushes
            ]
            return self._page(url, query, rows)
        change = self.changes.get(int(parts[1]))
        if change is None:
            return 404, {"message": "Not Found"}, {}
        if len(parts) == 2:
            return 200, change.pull(), {}
        return self._page(url, query, change.rows(parts[2]))

    def _page(self, url: str, query: dict, rows: list) -> tuple[int, object, dict]:
        page = int(query.get("page", ["1"])[0])
        size = min(self.page_size, int(query["per_page"][0]))
        more = {}
        if len(rows) > page * size:
            plain = url.partition("&page=")[0]
            more = {"Link": f'<{self.api}{plain}&page={page + 1}>; rel="next", <x>; rel="last"'}
        return 200, rows[(page - 1) * size : page * size], more

    @property
    def standing(self) -> dict:
        """The newest result on the head commit, which is the one GitHub's protection reads."""
        return self.runs[max(self.runs)]
