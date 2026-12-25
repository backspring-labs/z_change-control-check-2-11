"""Publish an official release, in the releases' own repository.

    python3 -m change_control.publish draft  v1.2.3 --to OWNER/RELEASES --check OWNER/CHECK
    python3 -m change_control.publish finish v1.2.3 --to OWNER/RELEASES --check OWNER/CHECK
    python3 -m change_control.publish copy   v1.2.3 --to OWNER/RELEASES --check OWNER/CHECK

``draft`` makes a draft from the tagged commit: its notes, its full id and its source. The owner
then adds the release's records to the draft. ``finish`` reads everything again. It publishes when
the source is the commit's, file by file, the records are the ones the release's committed package
names, and the draft holds nothing else. After that GitHub lets nobody change a file or the tag, so
a wrong file couldn't be replaced.

``copy`` is for the day the releases' repository is new. It copies what was published in the guarded
repository until then, up to that release: the page's words as the owner listed them, the records
its package names, and the source of its commit.

Exit: 0 done; 1 refused, saying why.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import re
import sys
import tarfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from change_control import github, policy, releases
from change_control.rules import named

NOTES, TIMELINE = "CHANGELOG.md", "docs/ROADMAP.md"
PACKAGE = "site/content/releases/{tag}/package.yaml"
#: GitHub Actions' own App. A check posted by any other says nothing here.
ACTIONS = 15368
UNWATCHED = timedelta(days=2)
VERSION = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
#: Seconds between two copies: GitHub refuses whoever makes more than 80 things in a minute.
BETWEEN = 4


class Refused(RuntimeError):
    """The release isn't what it has to be, so nothing is published."""


def on_main(hub: github.GitHub, rule: policy.Policy, tag: str) -> str:
    """The commit the tag names, when it is on main."""
    place = f"/repos/{rule.repository}"
    at = hub.get(f"{place}/git/ref/tags/{tag}")["object"]
    if at["type"] == "tag":
        at = hub.get(f"{place}/git/tags/{at['sha']}")["object"]
    commit = at["sha"]
    if hub.get(f"{place}/compare/{commit}...{rule.base}")["merge_base_commit"]["sha"] != commit:
        raise Refused(f"{tag} is {commit[:8]}, which isn't on {rule.base}")
    return commit


def tagged(hub: github.GitHub, rule: policy.Policy, tag: str) -> str:
    """The commit the tag names, when it is on main and its checks passed."""
    commit = on_main(hub, rule, tag)
    place = f"/repos/{rule.repository}"
    ended: dict[str, set[str | None]] = {}
    for run in hub.each(f"{place}/commits/{commit}/check-runs", within="check_runs"):
        if run["app"]["id"] == ACTIONS:
            ended.setdefault(run["name"], set()).add(run["conclusion"])
    # Only the named ones. The check for a release's package fails until that package lands, which
    # is after the tag.
    wrong = [name for name in rule.release_checks if ended.get(name) != {"success"}]
    if wrong:
        raise Refused(f"on {commit[:8]} these checks haven't passed: {named(wrong)}")
    return commit


def words(hub: github.GitHub, rule: policy.Policy, tag: str, commit: str) -> dict[str, str]:
    """The release's title and notes, as the tagged commit has them."""

    def read(path: str) -> str:
        return hub.raw(f"/repos/{rule.repository}/contents/{path}?ref={commit}").decode()

    version = re.escape(tag.removeprefix("v"))
    section = re.search(
        rf"^## \[{version}\] +[—-] +\d{{4}}-\d\d-\d\d *\n(.*?)(?=^## \[|\Z)",
        read(NOTES),
        re.MULTILINE | re.DOTALL,
    )
    if not section or not section[1].strip():
        raise Refused(f"{NOTES} has no notes for {tag}")
    entry = re.search(
        rf"^### v{version} \([\d-]+\) *— *(?:Current *— *)?(.+?) *$", read(TIMELINE), re.MULTILINE
    )
    if not entry:
        raise Refused(f"{TIMELINE} has no entry for {tag}")
    first = _made_from(rule, commit)
    return {"name": f"{tag} — {entry[1]}", "body": f"{first}\n\n{section[1].strip()}\n"}


def _made_from(rule: policy.Policy, commit: str) -> str:
    source = f"https://github.com/{rule.repository}/tree/{commit}"
    return f"Made from [`{rule.repository}` at `{commit}`]({source})."


def package(
    hub: github.GitHub, rule: policy.Policy, tag: str, *, may_say_nothing: bool = False
) -> tuple[str, str] | None:
    """The records' file name and sha256, as the release's package on main names them, or nothing
    when it says that there are none, and why. Packages said nothing about it once."""
    path = PACKAGE.format(tag=tag)
    text = hub.raw(f"/repos/{rule.repository}/contents/{path}?ref={rule.base}").decode()
    if may_say_nothing and not re.search(r"^records\b", text, re.MULTILINE):
        return None
    said = re.findall(
        r"^records:\n  (?:none: .*\w|asset: ([\w.-]+)\n  sha256: ([0-9a-f]{64})\n)",
        text,
        re.MULTILINE,
    )
    if len(said) != 1:
        raise Refused(f"{path} on {rule.base} doesn't name the records' sha256, or say why not")
    return said[0] if said[0][0] else None


def _blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def differences(archive: bytes, tree: Any) -> list[str]:
    """What the archive holds that the commit doesn't have, or has otherwise, and the reverse. A
    file is its path, its mode and the id git gives its bytes."""
    if tree["truncated"]:
        raise Refused("GitHub lists only a part of the commit's files")
    wanted = {e["path"]: (e["mode"], e["sha"]) for e in tree["tree"] if e["type"] == "blob"}
    found: dict[str, tuple[str, str]] = {}
    wrong = []
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as held:
        for member in held:
            path = member.name.partition("/")[2]
            if member.isdir():
                continue
            if member.isfile() and (file := held.extractfile(member)):
                mode = "100755" if member.mode & 0o100 else "100644"
                one = (mode, _blob(file.read()))
            elif member.issym():
                one = ("120000", _blob(member.linkname.encode()))
            else:
                one = ("", "")
            if path in found:
                wrong.append(path)
            found[path] = one
    return sorted({*wrong, *(p for p, _ in found.items() ^ wanted.items())})


def watched(hub: github.GitHub, rule: policy.Policy, check: str, listed: Path) -> None:
    """The guarded repository's own Releases page is as the owner listed it, and is still compared
    with that list every day. GitHub stops a schedule after 60 days with no activity."""
    ran = f"/repos/{check}/actions/workflows/releases.yml/runs?event=schedule&status=success"
    runs = hub.get(f"{ran}&per_page=1")["workflow_runs"]
    last = datetime.fromisoformat(runs[0]["created_at"]) if runs else None
    if last is None or datetime.now(UTC) - last > UNWATCHED:
        when = f"since {last:%Y-%m-%d}" if last else "yet"
        raise Refused(f"the daily comparison in {check} hasn't run {when}")
    lines = releases.differences(releases.read(listed), releases.pages(hub, rule.repository))
    if lines:
        raise Refused("; ".join(lines))


def _source(rule: policy.Policy, tag: str) -> str:
    return f"{rule.repository.partition('/')[2]}-{tag.removeprefix('v')}-source.tar.gz"


def _compared(hub: github.GitHub, rule: policy.Policy, commit: str, archive: bytes) -> None:
    tree = hub.get(f"/repos/{rule.repository}/git/trees/{commit}?recursive=1")
    wrong = differences(archive, tree)
    if wrong:
        raise Refused(f"the source archive isn't {commit[:8]}'s: {named(wrong)}")


def draft(hub: github.GitHub, rule: policy.Policy, tag: str, to: str) -> str:
    commit = tagged(hub, rule, tag)
    if [r for r in hub.each(f"/repos/{to}/releases") if r["tag_name"] == tag]:
        raise Refused(f"{to} has a release or a draft for {tag} already")
    said = words(hub, rule, tag, commit)
    archive = hub.raw(f"/repos/{rule.repository}/tarball/{commit}")
    _compared(hub, rule, commit, archive)
    made = hub.post(f"/repos/{to}/releases", {"tag_name": tag, "draft": True, **said})
    hub.upload(f"/repos/{to}/releases/{made['id']}/assets", _source(rule, tag), archive)
    return f"the draft is made from {commit}: add the release's records to it, then run `finish`"


def _publish(hub: github.GitHub, to: str, number: int, files: dict[str, str], **said: str) -> None:
    """Publish a draft whose files are known by their digests. GitHub never lets the tag of a
    published release be used again, so the draft is read once more before."""
    place = f"/repos/{to}/releases/{number}"

    def held() -> tuple[dict[str, str], bool]:
        now = hub.get(place)
        return {a["name"]: a["digest"] for a in now["assets"]}, now["immutable"]

    if held()[0] != files:
        raise Refused("the draft holds another file than the one that was checked")
    hub.patch(place, {**said, "draft": False, "make_latest": "legacy"})
    now, immutable = held()
    if now != files:
        raise Refused("IT IS PUBLISHED, and a file in it isn't the one that was checked")
    if not immutable:
        raise Refused(
            f"IT IS PUBLISHED, and its files can still be changed: {to} doesn't have immutable"
            " releases turned on. Turn them on, delete this release and publish it again"
        )


def _digest(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def finish(hub: github.GitHub, rule: policy.Policy, tag: str, to: str) -> str:
    commit = tagged(hub, rule, tag)
    records = package(hub, rule, tag)
    found = [r for r in hub.each(f"/repos/{to}/releases") if r["tag_name"] == tag]
    if len(found) != 1 or not found[0]["draft"]:
        raise Refused(f"{to} has to have one draft for {tag}, and nothing else for it")
    held = {a["name"]: a["id"] for a in found[0]["assets"]}
    wanted = [_source(rule, tag), *(records[:1] if records else [])]
    if sorted(a["name"] for a in found[0]["assets"]) != sorted(wanted):
        raise Refused(
            f"the draft has to hold {named(wanted)}, and it holds {named(held) or 'nothing'}"
        )
    checked = {}
    for name, number in held.items():
        data = hub.raw(f"/repos/{to}/releases/assets/{number}", "application/octet-stream")
        checked[name] = _digest(data)
        if not records or name != records[0]:
            _compared(hub, rule, commit, data)
        elif checked[name] != f"sha256:{records[1]}":
            raise Refused(f"`{name}` isn't the file the release's package names")
    _publish(hub, to, found[0]["id"], checked, **words(hub, rule, tag, commit))
    without = "" if records else ", without records, as its package says"
    return f"{tag} is published from {commit}{without}. Its files and its tag can't change"


def _version(tag: str) -> tuple[int, ...]:
    found = VERSION.fullmatch(tag)
    if not found:
        raise Refused(f"{named([tag])} isn't a release's tag")
    return tuple(int(part) for part in found.groups())


def _copy(hub: github.GitHub, rule: policy.Policy, page: Any, to: str) -> None:
    tag, place = page["tag_name"], f"/repos/{rule.repository}"
    commit, records = on_main(hub, rule, tag), package(hub, rule, tag, may_say_nothing=True)
    held = {a["name"]: a["id"] for a in page["assets"]}
    if list(held) != ([records[0]] if records else []):
        wanted = named([records[0]]) if records else "no file"
        raise Refused(f"the page of {tag} holds {named(held) or 'no file'}, not {wanted}")
    files = {_source(rule, tag): hub.raw(f"{place}/tarball/{commit}")}
    _compared(hub, rule, commit, files[_source(rule, tag)])
    for name, number in held.items():
        files[name] = hub.raw(f"{place}/releases/assets/{number}", "application/octet-stream")
        if not records or _digest(files[name]) != f"sha256:{records[1]}":
            raise Refused(f"`{name}` on the page of {tag} isn't the file its package names")
    first = f"First published on {page['published_at'][:10]}, [on this page]({page['html_url']})."
    said = {
        "name": page["name"],
        "body": f"{first} {_made_from(rule, commit)}\n\n{page['body'] or ''}",
    }
    made = hub.post(f"/repos/{to}/releases", {"tag_name": tag, "draft": True, **said})
    for name, data in files.items():
        hub.upload(f"/repos/{to}/releases/{made['id']}/assets", name, data)
    _publish(hub, to, made["id"], {name: _digest(data) for name, data in files.items()}, **said)


def copy(hub: github.GitHub, rule: policy.Policy, tag: str, to: str) -> str:
    """Every release up to this one, oldest first. One that is there already is left alone, so a
    run that stopped is started again. The pages' words were compared with the owner's list."""
    here = {page["tag_name"]: page for page in hub.each(f"/repos/{rule.repository}/releases")}
    wanted = sorted((t for t in here if _version(t) <= _version(tag)), key=_version)
    if tag not in here or any(here[t]["draft"] or here[t]["prerelease"] for t in wanted):
        raise Refused(f"{rule.repository} has to have {tag} on its page, and no draft before it")
    there = {row["tag_name"]: row["draft"] for row in hub.each(f"/repos/{to}/releases")}
    begun = [t for t in wanted if there.get(t)]
    if begun:
        raise Refused(f"{to} has a draft for {named(begun)}: delete it, then start again")
    new = [t for t in wanted if t not in there]
    for one in new:
        _copy(hub, rule, here[one], to)
        print(f"{one} is copied", flush=True)
        time.sleep(BETWEEN)
    return f"{len(new)} copied, and {to} has all {len(wanted)} up to {tag}"


STEPS = {"draft": draft, "finish": finish, "copy": copy}


def main(argv: list[str] | None = None, api: str = github.API) -> int:
    parser = argparse.ArgumentParser(prog="change_control.publish", description=__doc__)
    parser.add_argument("step", choices=STEPS)
    parser.add_argument("tag")
    parser.add_argument("--to", required=True, help="the releases' repository")
    parser.add_argument("--check", required=True, help="the repository this code is in")
    parser.add_argument("--policy", type=Path, default=Path("policy.toml"))
    parser.add_argument("--list", type=Path, default=releases.LIST)
    asked = parser.parse_args(argv)
    hub = github.GitHub(os.environ.get("GITHUB_TOKEN", ""), api)
    try:
        rule = policy.parse(asked.policy.read_text(encoding="utf-8"))
        if os.environ.get("GITHUB_ACTOR_ID") != str(rule.owner):
            raise Refused("only the owner publishes")
        if not VERSION.fullmatch(asked.tag):
            raise Refused("a release's tag is written like v1.2.3")
        watched(hub, rule, asked.check, asked.list)
        print(STEPS[asked.step](hub, rule, asked.tag, asked.to))
    except Exception as error:
        print(f"refused: {error}" if isinstance(error, Refused) else f"failed: {error!r}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
