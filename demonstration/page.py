"""A page with one button for each test App.

    python3 -m demonstration page --at ADDRESS:PORT

Pressing one opens GitHub with the App's permissions filled in, and GitHub asks to confirm. GitHub
then leads back here with a code, which is good once and for an hour, and this trades it for the
App's key. The page then says where to install the App, and what GitHub says of it.
"""

from __future__ import annotations

import html
import json
import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from demonstration.people import ORG, PARTS, Failed, Who, installed, keep, made

NEW = f"https://github.com/organizations/{ORG}/settings/apps/new"
TOP = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width">"""
STYLE = """body{font:16px/1.5 system-ui;max-width:52rem;margin:2rem auto;padding:0 1rem}
section{border:1px solid #8886;border-radius:8px;padding:.8rem 1rem;margin:1rem 0}
button,a.do{font:inherit;padding:.4rem .9rem;border-radius:6px;border:1px solid;cursor:pointer}
.ok{color:#137333}.no{color:#b3261e}
@media(prefers-color-scheme:dark){body{background:#111;color:#eee}
.ok{color:#81c995}.no{color:#f28b82}a{color:#8ab4f8}}"""


def manifest(part: str, address: str) -> dict[str, Any]:
    """What GitHub needs to make this App: private to the organization, with no events sent out."""
    return {
        "name": f"z-cc-2-11-{part}",
        "url": f"https://github.com/{ORG}",
        "description": f"A test App for the change-control demonstration: {PARTS[part].stands_for}",
        "hook_attributes": {"url": "https://example.com/", "active": False},
        "redirect_url": f"http://{address}/made",
        "public": False,
        "default_permissions": PARTS[part].permissions,
        "default_events": [],
    }


def _state(part: str) -> tuple[str, bool]:
    """What there is of it, and whether that is what the demonstration needs."""
    if made(part) is None:
        return "not made yet", False
    found = installed(part)
    if found is None:
        return "made, and not installed", False
    wrong = []
    if found["permissions"] != PARTS[part].permissions:
        wrong.append(f"it may do {json.dumps(found['permissions'], sort_keys=True)}")
    if found["covers"] != "selected" or found["repositories"] != sorted(PARTS[part].on):
        wrong.append(f"it is on {', '.join(found['repositories']) or 'nothing'}")
    return ("; ".join(wrong), False) if wrong else ("ready", True)


def _section(part: str, address: str, state: str) -> str:
    about = PARTS[part]
    try:
        said, ready = _state(part)
    except Failed as error:
        said, ready = str(error), False
    known, do = made(part), ""
    if known is None:
        given = html.escape(json.dumps(manifest(part, address)), quote=True)
        do = (
            f'<form method="post" action="{NEW}?state={state}">'
            f'<input type="hidden" name="manifest" value="{given}">'
            "<button>Make this App</button></form>"
        )
    elif not ready:
        where = f"https://github.com/organizations/{ORG}/settings/apps/{known['slug']}"
        named = ", ".join(repository.partition("/")[2] for repository in about.on)
        do = (
            f'<a class="do" href="{where}/installations" target="_blank">Install it</a>'
            f" and choose <b>Only select repositories</b>: <b>{html.escape(named)}</b>"
        )
    colour = "ok" if ready else "no"
    return (
        f"<section><b>{part}</b> stands for {html.escape(about.stands_for)}."
        f'<br><span class="{colour}">{html.escape(said)}</span><p>{do}</p></section>'
    )


def serve(address: str) -> None:
    host, _, port = address.rpartition(":")
    #: One for each App and each run of this page: GitHub gives it back with the code.
    states = {part: secrets.token_urlsafe(24) for part in PARTS}
    nobody = Who("anyone", "", lambda: "")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked = urlsplit(self.path)
            if asked.path == "/made":
                self._made(parse_qs(asked.query))
            elif asked.path == "/":
                body = "".join(_section(part, address, states[part]) for part in PARTS)
                title = f"{len(PARTS)} test Apps for the change-control demonstration"
                self._say(
                    200, f"<title>{title}</title><style>{STYLE}</style><h1>{title}</h1>{body}"
                )
            else:
                self._say(404, "nothing here")

        def _made(self, query: dict[str, list[str]]) -> None:
            state, code = (query.get(k, [""])[0] for k in ("state", "code"))
            part = next((p for p, s in states.items() if secrets.compare_digest(s, state)), None)
            if part is None or not code.isalnum():
                return self._say(400, "this page didn't ask for that")
            answer = nobody.ask("POST", f"/app-manifests/{code}/conversions")
            if answer.refused or answer.data["owner"]["login"] != ORG:
                return self._say(502, "GitHub gave no App for that code")
            keep(part, answer.data)
            states[part] = secrets.token_urlsafe(24)
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

        def _say(self, status: int, text: str) -> None:
            raw = f"{TOP}{text}"
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(raw.encode())

        def log_message(self, *_: Any) -> None:
            """The address GitHub leads back to holds the code, so no address is written down."""

    print(f"http://{address}/")
    HTTPServer((host, int(port)), Handler).serve_forever()
