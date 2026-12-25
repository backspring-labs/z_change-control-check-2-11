"""GitHub's API, as far as this check needs it. Standard library only: what holds the key of the
check runs no code but its own."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
#: Seconds before each further try when GitHub fails or can't be reached.
WAITS = (2, 5)
#: No reading here comes near this many pages. More is a loop, and is refused.
MOST_PAGES = 200
JSON = "application/vnd.github+json"


class Unreadable(RuntimeError):
    """GitHub couldn't be read, or its answer couldn't. Nothing passes on it."""


def words(error: Unreadable) -> str:
    """Why GitHub refused, in its own words when it gave any."""
    cause = error.__cause__
    if isinstance(cause, urllib.error.HTTPError):
        try:
            return f"{json.loads(cause.read())['message']} ({cause.code})"
        except (ValueError, KeyError, TypeError):
            pass
    return str(error)


class _Stay(urllib.request.HTTPRedirectHandler):
    """An answer that leads elsewhere isn't followed: the token would go along."""

    def redirect_request(self, *_: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_Stay)


class GitHub:
    def __init__(self, token: str, api: str = API) -> None:
        self._token, self._api = token, api
        self._uploads = UPLOADS if api == API else api

    def _open(self, request: urllib.request.Request, *, token: bool = True) -> tuple[bytes, Any]:
        """The answer's body and headers. Every address with the token is one of GitHub's two."""
        if token:
            if not request.full_url.startswith((f"{self._api}/", f"{self._uploads}/")):
                raise Unreadable("GitHub's answer leads to another host")
            request.add_header("Authorization", f"Bearer {self._token}")
            request.add_header("X-GitHub-Api-Version", "2022-11-28")
        request.add_header("User-Agent", "change-control")
        where = f"{request.get_method()} {urllib.parse.urlsplit(request.full_url).path}"
        for wait in (*WAITS, None):
            try:
                with _OPENER.open(request, timeout=60) as answer:
                    return answer.read(), answer.headers
            except urllib.error.HTTPError as error:
                if error.code < 500 or wait is None:
                    raise Unreadable(f"GitHub answered {error.code} to {where}") from error
            except OSError as error:
                if wait is None:
                    raise Unreadable(f"{where} failed: {type(error).__name__}") from None
            time.sleep(wait)
        raise AssertionError("unreachable")

    def _send(self, method: str, url: str, body: Any = None) -> tuple[Any, str]:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Accept": JSON, "Content-Type": "application/json"}
        request = urllib.request.Request(url, data, headers, method=method)
        answer, headers = self._open(request)
        try:
            return json.loads(answer), headers.get("Link") or ""
        except ValueError:
            raise Unreadable(f"GitHub's answer to {method} {url} isn't JSON") from None

    def get(self, path: str) -> Any:
        return self._send("GET", self._api + path)[0]

    def each(self, path: str, *, within: str = "", **query: str) -> Iterator[Any]:
        """Every row of a list, page after page. A caller that has what it needs stops early. Some
        lists come inside an object, under the key ``within``."""
        url = f"{self._api}{path}?{urllib.parse.urlencode({**query, 'per_page': 100})}"
        for _ in range(MOST_PAGES):
            rows, link = self._send("GET", url)
            if within:
                rows = rows.get(within) if isinstance(rows, dict) else None
            if not isinstance(rows, list):
                raise Unreadable(f"GitHub's answer to {path} isn't a list")
            yield from rows
            following = [part for part in link.split(",") if 'rel="next"' in part]
            if not following:
                return
            url = following[0].split(">")[0].strip().removeprefix("<")
        raise Unreadable(f"{path} has more pages than this check reads")

    def raw(self, path: str, accept: str = "application/vnd.github.raw+json") -> bytes:
        """A file's bytes. GitHub hands most of them over from another host, which is asked without
        the token. So whoever reads one compares it with a digest that came from GitHub's API."""
        request = urllib.request.Request(self._api + path, headers={"Accept": accept})
        try:
            return self._open(request)[0]
        except Unreadable as error:
            answer = error.__cause__
            if not isinstance(answer, urllib.error.HTTPError) or answer.code != 302:
                raise
        elsewhere = urllib.request.Request(answer.headers["Location"])
        return self._open(elsewhere, token=False)[0]

    def upload(self, path: str, name: str, data: bytes) -> Any:
        url = f"{self._uploads}{path}?{urllib.parse.urlencode({'name': name})}"
        request = urllib.request.Request(url, data, {"Content-Type": "application/gzip"})
        return json.loads(self._open(request)[0])

    def post(self, path: str, body: Any) -> Any:
        return self._send("POST", self._api + path, body)[0]

    def put(self, path: str, body: Any) -> Any:
        return self._send("PUT", self._api + path, body)[0]

    def patch(self, path: str, body: Any) -> Any:
        return self._send("PATCH", self._api + path, body)[0]
