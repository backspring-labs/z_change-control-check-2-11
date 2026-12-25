"""Who takes part: one test App for each identity of the design, and the owner's account.

A test App's key is made for this demonstration, is kept in a folder only this account can read, and
dies with the App. The real ones are never here.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from change_control import github

ORG = "backspring-labs"
CODE, CHECK, RELEASES, FORK = (
    f"{ORG}/z_change-control-{name}-2-11" for name in ("code", "check", "releases", "fork")
)
KEYS = Path(os.environ.get("DEMONSTRATION_KEYS", "~/.config/change-control-demonstration"))
WRITE, READ = "write", "read"
#: The answers that say no: not allowed, not there for this identity, not possible as things stand.
REFUSALS = (403, 404, 405, 409, 422)


@dataclass(frozen=True)
class Part:
    """A test App: what it stands for, what it may do and where it is installed."""

    stands_for: str
    permissions: dict[str, str]
    on: tuple[str, ...]


PARTS = {
    "check": Part(
        "the check, which posts `change control`",
        {"checks": WRITE, "contents": READ, "pull_requests": READ},
        (CODE,),
    ),
    "trigger": Part("the trigger, which starts the check", {"actions": WRITE}, (CHECK,)),
    "lane": Part(
        "a lane",
        {
            "actions": READ,
            "checks": READ,
            "contents": WRITE,
            "issues": WRITE,
            "pull_requests": WRITE,
        },
        (CODE,),
    ),
    # The next two hold what the operator's own implementing and reviewing Apps hold.
    "implementer": Part(
        "an implementing identity",
        {"contents": WRITE, "issues": WRITE, "pull_requests": WRITE},
        (CODE,),
    ),
    "reviewer": Part(
        "the reviewing identity",
        {"contents": READ, "issues": READ, "pull_requests": WRITE},
        (CODE,),
    ),
    # Everything that either of the other vendors' Apps can write. It is on the fork as well, so to
    # leave it out of the guarded repository is to take one repository off its list.
    "vendor": Part(
        "another vendor's App",
        {
            "actions": WRITE,
            "checks": WRITE,
            "contents": WRITE,
            "issues": WRITE,
            "pull_requests": WRITE,
            "workflows": WRITE,
        },
        (CODE, FORK),
    ),
    # It isn't on main's list, and the policy holds no grant. Its own case adds both and takes them
    # away again.
    "executor": Part(
        "the program that merges routine changes",
        {"checks": READ, "contents": WRITE, "pull_requests": READ},
        (CODE,),
    ),
}


@dataclass(frozen=True)
class Answer:
    status: int
    data: Any
    #: GitHub's own clock when it answered.
    at: str

    @property
    def refused(self) -> bool:
        return self.status in REFUSALS

    @property
    def said(self) -> str:
        data = self.data if isinstance(self.data, dict) else {}
        errors = [e.get("message") if isinstance(e, dict) else e for e in data.get("errors") or []]
        words = "; ".join(str(w) for w in (data.get("message"), *errors) if w)
        return f"{self.status} {words}".strip()


class Failed(RuntimeError):
    """Something the demonstration itself needed didn't work, so it shows nothing."""


def sound(answer: Answer) -> Answer:
    """The answer, when it says yes or no. A sign-in that ran out, a limit on how much may be asked
    and a failure of GitHub's are neither, and would read as a refusal."""
    limited = "rate limit" in answer.said.casefold()
    if limited or not (answer.status < 300 or answer.refused):
        raise Failed(f"GitHub neither did it nor refused it: {answer.said}")
    return answer


@dataclass
class Who:
    """An identity, and what GitHub answers it. A refusal is an answer here, and no error."""

    name: str
    stands_for: str
    token: Callable[[], str] = field(repr=False)
    #: The account's numeric id, which is what a policy names.
    id: int = 0
    login: str = ""

    def ask(self, method: str, path: str, body: Any = None) -> Answer:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"{github.API}{path}", data, method=method)
        request.add_header("Accept", github.JSON)
        request.add_header("Content-Type", "application/json")
        request.add_header("User-Agent", "change-control-demonstration")
        if token := self.token():
            request.add_unredirected_header("Authorization", f"Bearer {token}")
        for wait in (5, 30, 90, None):
            try:
                with urllib.request.urlopen(request, timeout=30) as answer:
                    said = self._read(answer.status, answer)
            except urllib.error.HTTPError as error:
                said = self._read(error.code, error)
            except OSError as error:
                said = Answer(599, {"message": type(error).__name__}, "")
            if wait is None:
                break
            if said.status < 500 and "rate limit" not in said.said.casefold():
                break
            time.sleep(wait)
        return sound(said)

    @staticmethod
    def _read(status: int, answer: Any) -> Answer:
        raw = answer.read()
        at = time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.strptime(answer.headers["Date"], "%a, %d %b %Y %H:%M:%S GMT")
        )
        try:
            return Answer(status, json.loads(raw) if raw else None, at)
        except ValueError:
            return Answer(status, raw.decode(errors="replace"), at)

    def must(self, method: str, path: str, body: Any = None) -> Any:
        """For what the demonstration needs done, as against what it tries."""
        answer = self.ask(method, path, body)
        if answer.refused:
            raise Failed(f"{self.name}: {method} {path}: {answer.said}")
        return answer.data


def _coded(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def signed(client_id: str, key: Path, now: float) -> str:
    """An App's own sign-in, good for nine minutes. `openssl` signs it."""
    claims = {"iat": int(now) - 60, "exp": int(now) + 540, "iss": client_id}
    parts = [_coded(json.dumps(p).encode()) for p in ({"alg": "RS256", "typ": "JWT"}, claims)]
    text = ".".join(parts)
    command = ["openssl", "dgst", "-sha256", "-sign", str(key)]
    done = subprocess.run(command, input=text.encode(), capture_output=True, check=True)
    return f"{text}.{_coded(done.stdout)}"


def folder() -> Path:
    place = KEYS.expanduser()
    place.mkdir(mode=0o700, parents=True, exist_ok=True)
    return place


def keep(part: str, made: dict[str, Any]) -> None:
    """A new App's id and key, each readable by this account alone."""
    kept = {k: made[k] for k in ("id", "slug", "client_id")}
    for name, text in ((f"{part}.pem", made["pem"]), (f"{part}.json", json.dumps(kept))):
        descriptor = os.open(folder() / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(text)


def made(part: str) -> dict[str, Any] | None:
    path = folder() / f"{part}.json"
    return json.loads(path.read_text()) if path.exists() else None


def known(part: str) -> dict[str, Any]:
    found = made(part)
    if found is None:
        raise Failed(f"there is no App for `{part}` yet")
    return found


def itself(part: str) -> Who:
    """The App as itself. It can read about itself, and ask for its sign-in to repositories."""
    client_id = known(part)["client_id"]
    key = folder() / f"{part}.pem"
    return Who(part, PARTS[part].stands_for, lambda: signed(client_id, key, time.time()))


def installed(part: str) -> dict[str, Any] | None:
    """Where GitHub says it is installed, what it may do there, and on which repositories."""
    app = itself(part)
    rows = [r for r in app.must("GET", "/app/installations") if r["account"]["login"] == ORG]
    if not rows:
        return None
    sign_in = app.must("POST", f"/app/installations/{rows[0]['id']}/access_tokens")
    inside = Who(part, "", lambda: sign_in["token"])
    held = inside.must("GET", "/installation/repositories?per_page=100")["repositories"]
    return {
        "permissions": {k: v for k, v in sign_in["permissions"].items() if k != "metadata"},
        "covers": sign_in["repository_selection"],
        "repositories": sorted(r["full_name"] for r in held),
        "sign_in": sign_in,
    }


def person(part: str) -> Who:
    """The App as it acts on repositories. Its sign-in lasts an hour, and is renewed before that."""
    kept: dict[str, Any] = {"until": 0.0}

    def token() -> str:
        if time.time() > kept["until"]:
            found = installed(part)
            if found is None:
                raise Failed(f"the App for `{part}` isn't installed")
            kept.update(until=time.time() + 3000, token=found["sign_in"]["token"])
        return kept["token"]

    slug = known(part)["slug"]
    who = Who(part, PARTS[part].stands_for, token, login=f"{slug}[bot]")
    who.id = who.must("GET", f"/users/{slug}%5Bbot%5D")["id"]
    return who


def owner() -> Who:
    """The owner's account, as `gh` is signed in here. It stands for the owner in every case."""
    command = ["gh", "auth", "token"]
    token = subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()
    who = Who("owner", "the owner's account", lambda: token)
    about = who.must("GET", "/user")
    who.id, who.login = about["id"], about["login"]
    return who
