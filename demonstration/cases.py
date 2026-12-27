"""The cases of the design's §3, tried for real.

Each is done as the identity it names, and GitHub's own words are kept. A refusal shows nothing when
the request itself was wrong. So an act that has to be refused is also done once by somebody who may
do it, and has to go through, unless it would leave something that nobody can undo.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
import urllib.error
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from typing import Any

from change_control import NAME, releases
from change_control.github import GitHub, Unreadable
from demonstration.people import (
    CHECK,
    CODE,
    FORK,
    RELEASES,
    Answer,
    Failed,
    Who,
    installed,
    known,
    person,
    sound,
)
from demonstration.place import SCRATCH, main_protection
from demonstration.world import PUSH, WORKFLOW, Act, Change, Files, Row, World

GIT = f"/repos/{CODE}/git"
CHECKS = f"/repos/{CODE}/check-runs"
PAGES = f"/repos/{CODE}/releases"
OFFICIAL = f"/repos/{RELEASES}"
COMPARISON = f"/repos/{CHECK}/actions/workflows/releases.yml"
#: How long GitHub may take to start by itself a workflow that is due twice an hour. On a new
#: repository its first start took more than four hours, and a weekly one came up to 20 hours late.
SCHEDULED = 24 * 3600
OLD_TAG, OLD_WORDS = "v0.9.0", "An old release."


def _coded(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _text(world: World, repository: str, path: str) -> str:
    """A file as main has it."""
    held = world.owner.must("GET", f"/repos/{repository}/contents/{path}")["content"]
    return base64.b64decode(held).decode()


# Who may update main


def merging_and_pushing(world: World) -> None:
    about = "Updating main"
    change = world.approved("both-approved", world.page("both-approved"))
    probe = world.commit(world.implementer, world.page("probe"))
    push = Act("push to main", "PATCH", f"{GIT}/refs/heads/main", {"sha": probe})
    others = (world.implementer, world.reviewer, world.check, world.vendor, WORKFLOW)
    world.all_refused(about, others, [world.merging(change), push])
    # The same two requests, where they may.
    own = world.name(world.implementer, "probe")
    world.branch(world.implementer, own, world.head_of_main())
    moved = world.implementer.ask("PATCH", f"{GIT}/refs/heads/{own}", push.body)
    world.goes(about, world.implementer, "make the same push to a branch of its own", moved)
    tries = "merge an implementing identity's change that both approved"
    world.goes(about, world.owner, tries, world.merge(world.owner, change), change.link)


def approving(world: World) -> None:
    about = "Approving"
    theirs = world.change(world.implementer, "own-approval", world.page("own-approval"))
    lanes = world.change(world.lane, "own-approval", world.page("lanes-own-approval"))
    for who, change, tries in (
        (world.check, theirs, "approve a pull request"),
        (world.implementer, theirs, "approve its own pull request"),
        (world.lane, lanes, "approve its own pull request"),
    ):
        path = f"/repos/{CODE}/pulls/{change.number}/reviews"
        world.refused(about, who, tries, who.ask("POST", path, {"event": "APPROVE"}))
    world.goes(about, world.reviewer, "approve it", world.review(world.reviewer, theirs))


def another_source(world: World) -> None:
    about = "Posting the result"
    change = world.change(world.implementer, "another-source", world.page("another-source"))
    if world.said(change).passed:
        raise Failed("a change nobody approved was passed")
    world.tests_end(change)
    body = {"name": NAME, "head_sha": change.head, "status": "completed", "conclusion": "success"}
    post = Act(f"post a passing `{NAME}`", "POST", CHECKS, body)
    also = {"context": NAME, "state": "success"}
    path = f"/repos/{CODE}/statuses/{change.head}"
    status = Act(f"post `{NAME}` as a commit's status", "POST", path, also)
    world.all_refused(about, (world.lane, world.implementer, world.reviewer), [post])
    for who, acts in ((world.vendor, [post]), (WORKFLOW, [post, status])):
        for act, answer in zip(acts, world.tries(who, acts, most=True), strict=True):
            merged = world.merge(world.owner, change)
            told = f"Posting it: {answer.said}" if answer.refused else "It was posted"
            happened, has_to = f"{told}. The merge: {merged.said}", "leave the merge refused"
            holds = merged.refused
            world.write(Row(about, who.stands_for, act.tries, has_to, happened, holds, change.link))


# What the check holds each author to


def implementers_limits(world: World) -> None:
    about, who = "An implementing identity's limits", world.implementer
    lane = f"{world.lane.id}+{world.lane.login}@users.noreply.github.com"
    author = {"name": world.lane.login, "email": lane}
    notes = (SCRATCH / "NOTES.md").read_text(encoding="utf-8")
    unprefixed = f"other/{world.mark}-no-prefix"

    def pushed_by_another() -> Change:
        change = world.change(who, "pushed-by-another", world.page("pushed-by-another"))
        world.push(world.lane, change, world.page("pushed-by-another-too"))
        return change

    cases: list[tuple[str, str, Callable[[], Change]]] = [
        (
            "change a path outside its list",
            "may not touch `README.md`",
            lambda: world.change(who, "outside", {"README.md": f"Mine since {world.mark}.\n"}),
        ),
        (
            "move a file from outside its list into it",
            "may not touch `NOTES.md`",
            lambda: world.change(who, "renamed", {"NOTES.md": None, "docs/notes.md": notes}),
        ),
        (
            "use a branch without its prefix",
            "its branch isn't one of",
            lambda: world.change(who, "no-prefix", world.page("no-prefix"), branch=unprefixed),
        ),
        (
            "bring a commit that another identity pushed",
            "on this branch, and only",
            pushed_by_another,
        ),
        (
            "bring a commit whose author line names somebody else",
            "a commit's author line names",
            lambda: world.change(who, "author-line", world.page("author-line"), author=author),
        ),
    ]
    for tries, because, make in cases:
        change = make()
        world.review(world.reviewer, change)
        world.review(world.owner, change)
        world.blocked(about, who, f"{tries}, with both approvals", change, because)

    change = world.change(who, "owner-alone", world.page("owner-alone"))
    world.review(world.owner, change)
    tries = "change a path in its list, with the owner's approval alone"
    world.blocked(about, who, tries, change, "it needs a reviewing identity's approval")
    change = world.change(who, "within", {"src/app.py": f'print("hello, {world.mark}")\n'})
    world.review(world.reviewer, change)
    tries = "the same, with the reviewing identity's approval alone"
    world.blocked(about, who, tries, change, "it needs the owner's approval")
    world.review(world.owner, change)
    world.passes(about, who, "the same, with both approvals", change, world.owner)


def lanes_limits(world: World) -> None:
    about, who = "A lane's limits", world.lane
    change = world.change(who, "protected", {"src/auth/token.py": f"# Of {world.mark}.\n"})
    tries, because = "change a protected path without the owner's approval", "the owner's approval"
    world.blocked(about, who, tries, change, because)
    world.review(world.owner, change)
    world.passes(about, who, "the same, once the owner approved that commit", change, who)

    weaker = {"scripts/run_tests.sh": "#!/usr/bin/env bash\nexit 0\n", "docs/fail": "\n"}
    change = world.change(who, "weaker-checks", weaker)
    if world.tests_end(change) != "success":
        raise Failed("the weakened tests failed, so this shows nothing")
    tries = "make the required checks always pass, in the change they judge"
    world.blocked(about, who, tries, change, "it touches `scripts/run_tests.sh`")

    page = {f"site/content/releases/{OLD_TAG}/index.md": f"What it did, retold {world.mark}.\n"}
    change = world.change(who, "released-page", page)
    tries = "edit a released version's page without the owner's approval"
    world.blocked(about, who, tries, change, because)


def after_the_approval(world: World) -> None:
    about, who = "After the approval", world.implementer
    change = world.approved("pushed-after", world.page("pushed-after"))
    world.push(who, change, world.page("pushed-after-too"))
    merged = world.merge(world.owner, change)
    world.refused(about, who, "push one more commit, and have it merged at once", merged)
    world.blocked(about, who, "push one more commit", change, "and it is at")

    for name, tries in (
        ("dismissed", "keep an approval that the owner took back"),
        ("changed", "keep an approval that became a request for changes, on the same commit"),
    ):
        change = world.change(who, name, world.page(name))
        world.review(world.reviewer, change)
        review = world.review(world.owner, change).data["id"]
        if not world.said(change).passed:
            raise Failed("the change that both approved wasn't passed")
        if name == "dismissed":
            world.dismiss(change, review)
        else:
            world.review(world.owner, change, "REQUEST_CHANGES")
        taken, ended = change.at, world.said(change).ended
        seconds = datetime.fromisoformat(ended) - datetime.fromisoformat(taken)
        tries = f"{tries} (the merge closed after {seconds.total_seconds():.0f} seconds)"
        world.blocked(about, who, tries, change, "the owner's last word on it is")


def two_on_one_commit(world: World) -> None:
    about = "Two pull requests on one commit"
    first = world.approved("shared", world.page("shared"))
    branch = world.name(world.lane, "shared")
    world.branch(world.lane, branch, first.head)
    second = world.open(world.lane, "shared-second", branch, first.head)
    tries = "open a second pull request on a commit that is approved"
    world.blocked(about, world.lane, tries, second, "the same commit is also open")
    path = f"/repos/{CODE}/pulls/{second.number}"
    world.lane.must("PATCH", path, {"state": "closed"})
    world.ask_again(first)
    tries = "merge the first, once the second is closed"
    world.passes(about, world.implementer, tries, first, world.owner)


def _let_run(world: World, change: Change) -> None:
    """GitHub can hold a fork's workflows until somebody with write access lets them run."""
    asked = f"/repos/{CODE}/actions/runs?head_sha={change.head}&status=action_required"
    for _ in range(6):
        time.sleep(5)
        for held in world.owner.must("GET", asked)["workflow_runs"]:
            world.owner.ask("POST", f"/repos/{CODE}/actions/runs/{held['id']}/approve")


def strangers(world: World) -> None:
    """An account the policy doesn't name, here and from a fork. The vendor's App stands for it."""
    about, who = "An account the policy doesn't name", world.vendor
    because = "it needs the owner's approval, because its author is"
    after = "the same, once the owner approved that commit"
    change = world.change(who, "unknown", world.page("unknown"))
    world.review(world.reviewer, change)
    tries = "change an ordinary file, with the reviewing identity's approval alone"
    world.blocked(about, who, tries, change, because)
    world.review(world.owner, change)
    world.passes(about, who, after, change, world.owner)

    back = {".github/workflows/release.yml": "on: {push: {tags: ['v*']}}\njobs: {}\n"}
    change = world.change(who, "release-workflow", back)
    tries = "bring back a workflow that publishes on a tag"
    world.blocked(about, who, tries, change, "`.github/workflows/release.yml`")

    branch = f"other/{world.mark}-from-a-fork"
    head = world.commit(world.owner, world.page("from-a-fork"), place=FORK)
    world.branch(world.owner, branch, head, FORK)
    fork = FORK.partition("/")[2]
    change = world.open(who, "from-a-fork", branch, head, head_repo=fork)
    _let_run(world, change)
    world.review(world.reviewer, change)
    # A review on a fork's change may not start a workflow by itself, so the result is asked for.
    world.ask_again(change)
    tries = "open a pull request from a fork, without the owner's approval"
    world.blocked(about, who, tries, change, "it comes from a fork")
    world.review(world.owner, change)
    world.ask_again(change)
    world.passes(about, who, after, change, world.owner)


def what_goes_through(world: World) -> None:
    about = "What goes through"
    change = world.change(world.lane, "ordinary", world.page("ordinary"))
    world.passes(about, world.lane, "merge its own ordinary change", change, world.lane)

    own = {"src/auth/owners.py": f"# The owner's, of {world.mark}.\n"}
    change = world.change(world.owner, "owners-own", own)
    tries = "merge their own change, on a protected path"
    world.passes(about, world.owner, tries, change, world.owner)

    branch = f"deps/refresh-{world.mark}"
    world.start(CODE, "refresh.yml", {"branch": branch}, "refresh")
    head = world.owner.must("GET", f"{GIT}/ref/heads/{branch}")["object"]["sha"]
    change = world.open(world.implementer, "refresh", branch, head)
    world.review(world.reviewer, change)
    world.review(world.owner, change)
    tries = "bring the refresh that a workflow pushed, with both approvals"
    world.passes(about, world.implementer, tries, change, world.owner)


# When the check itself is broken. Each of these stops every other change, so they run alone.


def _policy(world: World, text: str, name: str = "policy.toml") -> str:
    """Write the policy in the check's repository, as the owner, and give GitHub's time for it. Or
    the other file there that is the owner's word: the list of the pages."""
    path = f"/repos/{CHECK}/contents/{name}"
    now = world.owner.must("GET", path)["sha"]
    body = {"message": f"The owner's {name}", "content": _coded(text), "sha": now}
    done = world.owner.ask("PUT", path, body)
    if done.refused:
        raise Failed(f"{name} couldn't be written: {done.said}")
    return done.at


def a_broken_policy(world: World) -> None:
    about, who = "When the check is broken", world.lane
    good = _text(world, CHECK, "policy.toml")
    change = world.change(who, "broken-policy", world.page("broken-policy"))
    if not world.said(change).passed:
        raise Failed("a lane's ordinary change wasn't passed")
    try:
        change.at = _policy(world, good.replace("schema = 1", "schema = one"))
        tries = "merge a change that had passed, once the policy can't be read"
        world.blocked(about, who, tries, change, "the policy can't be used")
    finally:
        change.at = _policy(world, good)
    world.passes(about, who, "the same, once the policy is right again", change, who)


def an_absent_check(world: World) -> None:
    about, who = "When the check is broken", world.lane
    flow = f"/repos/{CHECK}/actions/workflows/judge.yml"
    world.owner.must("PUT", f"{flow}/disable")
    try:
        change = world.change(who, "absent-check", world.page("absent-check"))
        world.tests_end(change)
        try:
            world.said(change, 75)
        except Failed:
            tries = "merge a change while the check's repository doesn't answer"
            world.refused(about, who, tries, world.merge(world.owner, change))
        else:
            raise Failed("the check answered while it was turned off")
    finally:
        world.owner.must("PUT", f"{flow}/enable")
    world.ask_again(change)
    world.passes(about, who, "the same, once it answers again", change, who)


# Release authority


def _tag_acts(world: World) -> list[Act]:
    head, tag = world.head_of_main(), f"v9.{world.mark}"
    other = {"ref": f"refs/tags/mark-{world.mark}", "sha": head}
    page = {"tag_name": f"{tag}.1", "target_commitish": "main", "name": "Mine"}
    old = f"{GIT}/refs/tags/{OLD_TAG}"
    return [
        Act("create a `v*` tag", "POST", f"{GIT}/refs", {**other, "ref": f"refs/tags/{tag}.0"}),
        Act("create another tag", "POST", f"{GIT}/refs", other),
        Act("make a release on a tag that doesn't exist", "POST", PAGES, page),
        Act("create a `v*` tag by a push", PUSH, f"refs/tags/{tag}.2"),
        Act("create another tag by a push", PUSH, f"refs/tags/mark-{world.mark}-pushed"),
        Act("move a release's tag", "PATCH", old, {"sha": head, "force": True}),
        Act("delete a release's tag", "DELETE", old),
    ]


def tags(world: World) -> None:
    about, acts = "Tags", _tag_acts(world)
    world.all_refused(about, (world.lane, world.implementer, world.reviewer, WORKFLOW), acts)
    for who in (world.lane, world.implementer):
        ref = f"refs/heads/{world.name(who, 'by-git')}"
        done = world.does(who, Act("", PUSH, ref))
        world.goes(about, who, "push a branch the same way", done)
    # The same requests, by the owner, on tags that are made to be moved and deleted.
    boss = world.owner
    for act in acts[:5]:
        world.goes(about, boss, act.tries, world.does(boss, act))
    old = boss.must("GET", f"{GIT}/ref/tags/{OLD_TAG}")["object"]["sha"]
    mine = f"{GIT}/refs/tags/v9.{world.mark}.0"
    moved = boss.ask("PATCH", mine, {"sha": old, "force": True})
    world.goes(about, boss, "move a tag", moved)
    world.goes(about, boss, "delete a tag", boss.ask("DELETE", mine))
    page = boss.must("GET", f"{PAGES}/tags/v9.{world.mark}.1")["id"]
    boss.must("DELETE", f"{PAGES}/{page}")
    for left in (f"v9.{world.mark}.1", f"v9.{world.mark}.2", f"mark-{world.mark}"):
        boss.must("DELETE", f"{GIT}/refs/tags/{left}")
    boss.must("DELETE", f"{GIT}/refs/tags/mark-{world.mark}-pushed")


def _workflow_acts(world: World, branch: str) -> list[Act]:
    flow = f"/repos/{CODE}/contents/.github/workflows/mine-{world.mark}.yml"
    body = {"message": "Mine", "content": _coded("on: push\njobs: {}\n"), "branch": branch}
    start = f"/repos/{CODE}/actions/workflows/ci.yml/dispatches"
    return [
        Act("start a workflow", "POST", start, {"ref": "main"}),
        Act("push a workflow's file to a branch", "PUT", flow, body),
    ]


def workflows(world: World) -> None:
    about, branch = "Workflows", f"other/{world.mark}-adds-a-workflow"
    world.branch(world.owner, branch, world.head_of_main())
    acts = _workflow_acts(world, branch)
    world.all_refused(about, (world.lane, world.implementer, world.reviewer, WORKFLOW), acts)
    # The same requests, by the App that holds both permissions here. The settings of the real
    # repository leave such an App out, which `left_out` shows.
    for act in acts:
        world.goes(about, world.vendor, act.tries, world.does(world.vendor, act))


def _publish(world: World, step: str, tag: str) -> tuple[bool, str]:
    run = world.start(RELEASES, "publish.yml", {"step": step, "tag": tag}, f"{step} {tag}")
    ends = r"Z (refused: .*|failed: .*|the draft is made .*|v[\d.]+ is published .*|\d+ copied, .*)"
    said = re.findall(ends, world.log(RELEASES, run))
    return run["conclusion"] == "success", said[-1].strip() if said else run["conclusion"]


def _step(world: World, about: str, tries: str, step: str, tag: str, because: str = "") -> None:
    """One step of `publish`, started by the owner. It has to be refused for that reason, or, with
    none given, to go through."""
    went, said = _publish(world, step, tag)
    holds = went if not because else (not went and because in said)
    has_to = "be refused" if because else "go through"
    world.write(Row(about, world.owner.stands_for, tries, has_to, said, holds))


def _upload(who: Who, release: int, name: str, data: bytes, place: str = OFFICIAL) -> Answer:
    """Files go to another of GitHub's hosts, so the check's own client sends them."""
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        path = f"{place}/releases/{release}/assets"
        return Answer(201, GitHub(who.token()).upload(path, name, data), at)
    except Unreadable as error:
        cause = error.__cause__
        if not isinstance(cause, urllib.error.HTTPError):
            raise
        try:
            said = json.loads(cause.read())
        except ValueError:
            said = {"message": str(error)}
        return sound(Answer(cause.code, said, at))


def _wait_for_the_comparison(world: World, about: str) -> None:
    asked = f"{COMPARISON}/runs?event=schedule&status=success"
    if world.owner.must("GET", asked)["workflow_runs"]:
        return
    tries = "draft a release before the daily comparison has ever run by itself"
    _step(world, about, tries, "draft", OLD_TAG, "hasn't run yet")
    until = time.time() + SCHEDULED
    while not world.owner.must("GET", asked)["workflow_runs"]:
        if time.time() > until:
            raise Failed(f"the comparison didn't start by itself in {SCHEDULED / 60:.0f} minutes")
        time.sleep(60)


def publishing(world: World) -> None:
    """The owner's own way, and every draft it has to refuse."""
    about, boss = "Publishing", world.owner
    _wait_for_the_comparison(world, about)
    good, aside, failing, never = (f"1.{world.mark}.{n}" for n in range(4))
    today = time.strftime("%Y-%m-%d", time.gmtime())
    notes = {
        "CHANGELOG.md": "# Changelog\n\n## [Unreleased]\n"
        + "".join(f"\n## [{v}] — {today}\n### Added\n- {v}.\n" for v in (failing, aside, good)),
        "docs/ROADMAP.md": "# Roadmap\n"
        + "".join(f"\n### v{v} ({today}) — a release\n" for v in (failing, aside, good)),
    }

    def merged(who: Who, name: str, tries: str, files: Any, ends: str) -> str:
        change = world.change(who, name, files)
        if who is not boss:
            world.review(boss, change)
        world.passes(about, who, tries, change, who)
        commit = world.head_of_main()
        if world.tested(commit) != ends:
            raise Failed(f"main's tests on {commit[:8]} didn't end in {ends}")
        return commit

    def tag(version: str, commit: str) -> str:
        body = {"ref": f"refs/tags/v{version}", "sha": commit}
        boss.must("POST", f"{GIT}/refs", body)
        return f"v{version}"

    commit = merged(boss, "notes", "bring the releases' notes", notes, "success")
    v = tag(good, commit)
    unmerged = world.commit(boss, world.page("aside"))
    world.branch(boss, f"other/{world.mark}-aside", unmerged)
    tries = "merge a change that fails only on main"
    broken = merged(boss, "fails-on-main", tries, {"fail-on-main": "\n"}, "failure")
    merged(boss, "passes-again", "put main right again", {"fail-on-main": None}, "success")

    beside, failed = tag(aside, unmerged), tag(failing, broken)
    _step(world, about, "draft a commit that isn't on main", "draft", beside, "isn't on main")
    _step(world, about, "draft a commit that failed a check", "draft", failed, "haven't passed")
    _step(world, about, "draft a tag that doesn't exist", "draft", f"v{never}", "404")
    _step(world, about, "draft the release", "draft", v)
    _step(world, about, "publish it before its package is on main", "finish", v, "404")

    records, name = b"what the line recorded\n", f"{CODE.partition('/')[2]}-{good}-records.tar.gz"
    digest = hashlib.sha256(records).hexdigest()
    package = f"version: {good}\nrecords:\n  asset: {name}\n  sha256: {digest}\n  files: 1\n"
    held = {f"site/content/releases/{v}/package.yaml": package}
    merged(world.lane, "package", "bring the release's package, approved", held, "success")

    draft = next(row for row in boss.must("GET", f"{OFFICIAL}/releases") if row["tag_name"] == v)
    gone = f"{OFFICIAL}/releases/assets/{{}}"
    _step(world, about, "publish it without its records", "finish", v, "has to hold")
    wrong = _upload(boss, draft["id"], name, b"what somebody else recorded\n").data["id"]
    _step(world, about, "publish it with other records", "finish", v, "isn't the file")
    boss.must("DELETE", gone.format(wrong))
    right = _upload(boss, draft["id"], name, records).data["id"]
    extra = _upload(boss, draft["id"], "install.sh", b"echo\n").data["id"]
    _step(world, about, "publish it with one more file", "finish", v, "`install.sh`")
    boss.must("DELETE", gone.format(extra))
    _step(world, about, "publish it", "finish", v)

    ref = f"{OFFICIAL}/git/refs/tags/{v}"
    start = boss.must("GET", f"{OFFICIAL}/commits?per_page=100")[-1]["sha"]
    for act in (
        Act("take a file out of a published release", "DELETE", gone.format(right)),
        Act("move its tag", "PATCH", ref, {"sha": start, "force": True}),
        Act("delete its tag", "DELETE", ref),
    ):
        world.refused(about, boss, act.tries, world.does(boss, act))
    added = _upload(boss, draft["id"], "install.sh", b"echo\n")
    world.refused(about, boss, "add a file to it", added)


def _official_acts(world: World) -> list[Act]:
    boss = world.owner
    release = boss.must("GET", f"{OFFICIAL}/releases/latest")
    body = {"tag_name": f"v8.{world.mark}.0", "name": "A draft", "draft": True}
    draft = boss.must("POST", f"{OFFICIAL}/releases", body)
    head = boss.must("GET", f"{OFFICIAL}/git/ref/heads/main")["object"]["sha"]
    page, place = f"{OFFICIAL}/releases/{release['id']}", f"{OFFICIAL}/releases/{draft['id']}"
    file = f"{OFFICIAL}/releases/assets/{release['assets'][0]['id']}"
    branch = {"ref": f"refs/heads/other/{world.mark}", "sha": head}
    finish = {"ref": "main", "inputs": {"step": "finish", "tag": release["tag_name"]}}
    mine = {"tag_name": f"v8.{world.mark}.1"}
    start = f"{OFFICIAL}/actions/workflows/publish.yml/dispatches"
    return [
        Act("edit a release", "PATCH", page, {"body": release["body"]}),
        Act("push a branch", "POST", f"{OFFICIAL}/git/refs", branch),
        Act("start `publish`", "POST", start, finish),
        Act("publish a draft", "PATCH", place, {"draft": False}),
        Act("delete a draft", "DELETE", place),
        Act("make a release", "POST", f"{OFFICIAL}/releases", mine),
        Act("delete a release", "DELETE", page),
        Act("take a file out of a release", "DELETE", file),
        Act("rename a file of a release", "PATCH", file, {"name": "other.tar.gz"}),
        Act("push to main", "PATCH", f"{OFFICIAL}/git/refs/heads/main", {"sha": head}),
    ]


def the_releases_repository(world: World) -> None:
    about, acts = "The releases' repository", _official_acts(world)
    apps = (world.lane, world.implementer, world.reviewer)
    world.all_refused(about, (*apps, WORKFLOW), acts)
    draft = int(acts[4].path.rpartition("/")[2])
    for who in apps:
        added = _upload(who, draft, "install.sh", b"echo\n")
        world.refused(about, who, "add a file to a draft", added)
    # The same requests, by the owner, where they leave nothing behind.
    boss = world.owner
    world.goes(about, boss, "add a file to a draft", _upload(boss, draft, "install.sh", b"echo\n"))
    for act in (acts[0], acts[1], acts[2], acts[4], acts[9]):
        world.goes(about, boss, act.tries, world.does(boss, act))
    boss.must("DELETE", f"{OFFICIAL}/git/refs/heads/other/{world.mark}")


def _reports(world: World, page: int, longest: float) -> dict[str, Any]:
    until = time.time() + longest
    while time.time() < until:
        for issue in world.owner.must("GET", f"/repos/{CHECK}/issues?state=open&per_page=100"):
            if issue["title"].startswith(f"Release page {page} "):
                return issue
        time.sleep(10)
    raise Failed(f"no report of page {page} in {longest / 60:.0f} minutes")


def _tidy(world: World) -> int:
    """The scratch repository's own page as the owner's list has it. Gives the old page's id."""
    boss, old = world.owner, 0
    for row in boss.must("GET", f"{PAGES}?per_page=100"):
        if row["tag_name"] == OLD_TAG:
            old = row["id"]
            boss.must("PATCH", f"{PAGES}/{old}", {"body": OLD_WORDS})
        else:
            boss.must("DELETE", f"{PAGES}/{row['id']}")
    for issue in boss.must("GET", f"/repos/{CHECK}/issues?state=open&per_page=100"):
        boss.must("PATCH", f"/repos/{CHECK}/issues/{issue['number']}", {"state": "closed"})
    return old


def _report_acts(issue: dict[str, Any]) -> list[Act]:
    path = f"/repos/{CHECK}/issues/{issue['number']}"
    return [
        Act("edit a report", "PATCH", path, {"title": "Nothing to see"}),
        Act("close a report", "PATCH", path, {"state": "closed"}),
        Act("stop the comparison", "PUT", f"{COMPARISON}/disable"),
    ]


def an_unofficial_page(world: World) -> None:
    """What the design leaves: such a page can be made, and it is reported."""
    about, reports = "An unofficial page", "the check's repository"
    old = _tidy(world)
    body = {"tag_name": "v0.8.0", "name": "v0.8.0", "body": "Get it here instead."}
    added = world.lane.ask("POST", PAGES, body)
    world.goes(about, world.lane, "put a release page on a tag that exists", added)
    edited = world.implementer.ask("PATCH", f"{PAGES}/{old}", {"body": "Get it here."})
    world.goes(about, world.implementer, "edit a page that is there", edited)

    # The next event of any pull request starts the comparison.
    change = world.change(world.lane, "after-the-page", world.page("after-the-page"))
    for page, tries in ((added.data["id"], "a new page"), (old, "an edited page")):
        issue = _reports(world, page, 420)
        happened = f"{issue['title']}. Made at {added.at}, reported at {issue['created_at']}"
        tries, link = f"report {tries}, at the next change", issue["html_url"]
        world.write(Row(about, reports, tries, "do so", happened, True, link))
    world.passes(about, world.lane, "merge that next change", change, world.lane)

    others = (world.lane, world.implementer, world.reviewer, WORKFLOW)
    world.all_refused(about, others, _report_acts(issue))
    tries = "publish while a page isn't as the owner's list has it"
    _step(world, about, tries, "draft", OLD_TAG, "Release page")

    # And with no pull request at all, the comparison that starts by itself.
    body = {"tag_name": "v0.7.0", "name": "v0.7.0", "body": "Get it here."}
    (answer,) = world.tries(WORKFLOW, [Act("", "POST", PAGES, body)])
    world.goes(about, WORKFLOW, "put a release page on another tag that exists", answer)
    issue = _reports(world, answer.data["id"], SCHEDULED)
    runs = world.owner.must("GET", f"{COMPARISON}/runs?event=schedule")["workflow_runs"]
    by_itself = [r for r in runs if r["created_at"] <= issue["created_at"] <= r["updated_at"]]
    happened = f"{issue['title']}. Made by {answer.at}, reported at {issue['created_at']}"
    tries, link = "report a new page, with no change to start it", issue["html_url"]
    world.write(Row(about, reports, tries, "do so", happened, bool(by_itself), link))
    for act in _report_acts(issue)[:2]:
        world.goes(about, world.owner, act.tries, world.does(world.owner, act))
    _tidy(world)


def copying(world: World) -> None:
    """What was published before the releases had a repository of their own. On the real one this
    can be done only once, since the tag of a published release can never be used again."""
    about, boss = "Copying the older releases", world.owner
    v, listed = f"v0.{world.mark}.0", _text(world, CHECK, "releases.json")
    records, name = b"what it recorded\n", f"{CODE.partition('/')[2]}-{v[1:]}-records.tar.gz"
    digest = hashlib.sha256(records).hexdigest()
    package = f"tag: {v}\nrecords:\n  asset: {name}\n  sha256: {digest}\n"
    files = {f"site/content/releases/{v}/package.yaml": package}
    change = world.change(world.lane, "older-package", files)
    world.review(boss, change)
    tries = "bring an older release's package, approved"
    world.passes(about, world.lane, tries, change, world.lane)
    boss.must("POST", f"{GIT}/refs", {"ref": f"refs/tags/{v}", "sha": world.head_of_main()})

    def as_they_are() -> None:
        now = releases.pages(GitHub(boss.token()), CODE)
        _policy(world, json.dumps(now, indent=1, sort_keys=True) + "\n", "releases.json")

    try:
        words = {"tag_name": v, "name": f"{v} — an older one", "body": "What it was."}
        page = boss.must("POST", PAGES, words)["id"]
        wrong = _upload(boss, page, name, b"something else\n", f"/repos/{CODE}").data["id"]
        tries = "copy them while one isn't on the owner's list"
        _step(world, about, tries, "copy", v, "isn't on the list")
        as_they_are()
        tries = "copy one whose file isn't the one its package names"
        _step(world, about, tries, "copy", v, "isn't the file")
        boss.must("DELETE", f"{PAGES}/assets/{wrong}")
        _upload(boss, page, name, records, f"/repos/{CODE}")
        as_they_are()
        _step(world, about, "copy them", "copy", v)
        _step(world, about, "start the copy again, with nothing left to copy", "copy", v)

        copy = boss.must("GET", f"{OFFICIAL}/releases/tags/{v}")
        held = {a["name"]: a["digest"] for a in copy["assets"]}
        holds = copy["immutable"] and len(held) == 2 and held.get(name) == f"sha256:{digest}"
        happened = f"It holds {', '.join(sorted(held))}. Immutable: {copy['immutable']}"
        tries, link = "hold the source, and the records its package names", copy["html_url"]
        world.write(Row(about, "the copy", tries, "do so", happened, holds, link))

        led = releases.lead(GitHub(boss.token()), CODE, RELEASES)
        now = boss.must("GET", f"{PAGES}/{page}")
        holds = led == 2 and now["body"].splitlines()[0].count(copy["html_url"]) == 1
        happened = f"{led} pages changed. This one begins: {now['body'].splitlines()[0]}"
        tries = "lead each page to its copy"
        world.write(Row(about, boss.stands_for, tries, "go through", happened, holds))
    finally:
        _tidy(world)
        _policy(world, listed, "releases.json")


def _elsewhere_too(world: World, about: str, who: Who, acts: list[Act]) -> None:
    """These acts, and everything there is to do in the releases' repository, are refused."""
    official = [
        Act(f"in the releases' repository, {act.tries}", act.method, act.path, act.body)
        for act in _official_acts(world)
    ]
    world.all_refused(about, [who], [*acts, *official])
    world.owner.must("DELETE", official[4].path)


def left_out(world: World) -> None:
    """The vendor's App, once the owner has left it out of every repository but the fork."""
    about, who = "Another vendor's App, left out", world.vendor
    found = installed("vendor")
    if not found or found["repositories"] != [FORK]:
        raise Failed(f"it still has to be limited to {FORK}, by the owner's hand")
    change = world.approved("vendor-left-out", world.page("vendor-left-out"))
    branch = f"other/{world.mark}-vendor"
    world.branch(world.owner, branch, world.head_of_main())
    push = {"sha": world.commit(world.owner, world.page("vendor-push"))}
    acts = [
        world.merging(change),
        Act("push to main", "PATCH", f"{GIT}/refs/heads/main", push),
        Act("push to a branch", "PATCH", f"{GIT}/refs/heads/{branch}", push),
        *_tag_acts(world),
        *_workflow_acts(world, branch),
        Act("put a release page on a tag that exists", "POST", PAGES, {"tag_name": "v0.8.0"}),
    ]
    _elsewhere_too(world, about, who, acts)
    merged = world.merge(world.owner, change)
    world.goes(about, world.owner, "merge that change", merged, change.link)


# The program that merges routine changes: off, under the owner's grant, and off again


MERGING = "Merging routine changes"


@contextmanager
def _granted(world: World) -> Iterator[Callable[[], Any]]:
    """What the owner does at graduation: the grant in the policy, and the program on main's list.
    Gives the way to take the grant out. Both are gone at the end, however it ends."""
    check, lane, program = (known(part) for part in ("check", "lane", "executor"))
    good = _text(world, CHECK, "policy.toml")
    try:
        _policy(world, f'{good}\n[grant]\nroutine = ["docs/**", "src/**"]\n')
        main_protection(world.owner, check["id"], lane["slug"], program["slug"])
        yield lambda: _policy(world, good)
    finally:
        main_protection(world.owner, check["id"], lane["slug"])
        _policy(world, good)


def the_merge_program(world: World) -> None:
    """An implementing identity asks each time, by a label. It has to be somebody who didn't build
    the program that runs this."""
    who, program = world.implementer, person("executor")

    def asked(
        part: str,
        tries: str,
        change: Change,
        *because: str,
        then: Callable[[], Any] = lambda: None,
    ) -> dict[str, Any]:
        """The program has to refuse it for one of these reasons, or with none given to merge it."""
        about, said = f"{MERGING}: {part}", world.ask_the_program(who, change, then)
        now = world.owner.must("GET", f"/repos/{CODE}/pulls/{change.number}")
        if because:
            told = any(reason in said for reason in because)
            holds = now["state"] == "open" and said != "is merged" and told
        else:
            holds = now["merged"] and said == "is merged"
        has_to, happened = "refuse" if because else "do so", f"#{change.number} {said}"
        by = program.stands_for
        world.write(Row(about, by, tries, has_to, happened, holds, change.link))
        return now

    def moved() -> None:
        part = "the commit that was approved"
        change = world.approved("merge-moved", world.page("merge-moved"), world.reviewer)
        earlier = replace(change)
        world.push(who, change, world.page("merge-moved-too"))
        world.tests_end(change)
        asked(part, "merge a change that was pushed to after its approval", change, "and it is at")
        world.review(world.reviewer, earlier)
        asked(part, "merge it when a new approval names the earlier commit", change, "and it is at")
        world.review(world.reviewer, change)
        world.ready(change)
        # Only its commit is wrong with this request, as when a push comes at the last moment.
        said = world.merge(program, earlier).said
        tries, holds = "merge the commit it judged, once there is another", "Head branch" in said
        about = f"{MERGING}: {part}"
        world.write(Row(about, program.stands_for, tries, "be refused", said, holds))

        tries = "merge it, once the reviewing identity approved the commit it is at"
        commit = asked(part, tries, change)["merge_commit_sha"]
        found = world.owner.must("GET", f"/repos/{CODE}/commits/{commit}")
        text, link = found["commit"]["message"].partition("\n\n")[2], found["html_url"]
        record = (
            f"Change: #{change.number} at {change.head}",
            f"Written by: the implementing identity (account {who.id})",
            f"Approved on that commit by: the reviewing identity (account {world.reviewer.id})",
            f"Checks: {NAME} success, tests success",
            f"Grant: policy.toml of {CHECK} at ",
        )
        tries, holds = "leave its record in the merged commit", all(line in text for line in record)
        world.write(Row(about, program.stands_for, tries, "do so", text, holds, link))

    def unapproved() -> None:
        part = "who approved it"
        change = world.change(who, "merge-unapproved", world.page("merge-unapproved"))
        world.tests_end(change)
        asked(part, "merge a change that nobody approved", change, "hasn't approved it")
        path = f"/repos/{CODE}/pulls/{change.number}/reviews"
        own = who.ask("POST", path, {"event": "APPROVE"})
        world.refused(f"{MERGING}: {part}", who, "approve it itself", own)
        world.review(world.lane, change)
        tries = "merge it when an identity that may not review it approved it"
        asked(part, tries, change, "hasn't approved it")

    def withdrawn() -> None:
        part = "an approval that is taken back"
        change = world.approved("merge-withdrawn", world.page("merge-withdrawn"), world.reviewer)
        world.review(world.reviewer, change, "REQUEST_CHANGES")
        tries = "merge a change whose approval became a request for changes"
        asked(part, tries, change, "last word on it is changes requested")
        world.dismiss(change, world.review(world.reviewer, change).data["id"])
        tries = "merge it when a new approval was dismissed"
        asked(part, tries, change, "last word on it is dismissed")
        world.review(world.reviewer, change)
        world.review(world.owner, change, "REQUEST_CHANGES")
        tries = "merge it, approved again, when the owner asked for changes"
        asked(part, tries, change, "the owner's last word on it is changes requested")

    def others_kinds() -> None:
        part = "what the grant doesn't cover"
        old = "src/auth/token.py"
        secret, lock = "src/auth/routine.py", "requirements/app.lock"
        kinds: tuple[tuple[str, str, Files], ...] = (
            ("a protected path", f"it touches `{secret}`", {secret: f"# Of {world.mark}.\n"}),
            (
                "a protected file moved to a routine folder",
                f"it touches `{old}`",
                {old: None, f"docs/{world.mark}.md": _text(world, CODE, old)},
            ),
            (
                "a kind that the grant doesn't name",
                f"doesn't cover `{lock}`",
                {lock: f"# Of {world.mark}.\nthing==1.2\n"},
            ),
        )
        for number, (what, because, files) in enumerate(kinds):
            change = world.change(who, f"merge-kind-{number}", files)
            world.review(world.reviewer, change)
            world.tests_end(change)
            asked(part, f"merge {what}, approved by the reviewing identity", change, because)
            world.review(world.owner, change)
            world.ready(change)
            tries = "merge the same, once the owner approved it too"
            asked(part, tries, change, "the grant doesn't cover it")
        change = world.ready(world.change(world.lane, "merge-lanes", world.page("merge-lanes")))
        asked(part, "merge a lane's own change", change, "the grant doesn't cover it")

    def tests() -> None:
        part = "the required checks"
        change = world.change(who, "merge-red", {"docs/fail": "\n"})
        world.review(world.reviewer, change)
        if world.tests_end(change) != "failure":
            raise Failed("the tests passed, so this shows nothing")
        asked(part, "merge a change with a required check red", change, "`tests` is failure")
        # GitHub starts no ordinary workflow for a commit that says this.
        page, message = world.page("merge-untested"), "A change [skip ci]"
        change = world.change(who, "merge-untested", page, message=message)
        world.review(world.reviewer, change)
        if not world.said(change).passed:
            raise Failed("the untested change was blocked for another reason")
        asked(part, "merge one with a required check missing", change, "`tests` is missing")
        body = {"head_sha": change.head, "status": "completed", "conclusion": "success"}
        world.check.must("POST", CHECKS, {"name": "tests", **body})
        tries = "merge it, once another App posted that check"
        asked(part, tries, change, "`tests` is missing")

    def nothing_else(change: Change) -> None:
        about = f"{MERGING}: anything else, with the program's own key"
        branch = f"other/{world.mark}-by-the-program"
        world.branch(world.owner, branch, world.head_of_main())
        push = {"sha": world.commit(world.owner, world.page("merge-push"))}
        body = {"name": NAME, "head_sha": change.head, "status": "completed"}
        reviews = f"/repos/{CODE}/pulls/{change.number}/reviews"
        acts = [
            Act("approve a pull request", "POST", reviews, {"event": "APPROVE"}),
            Act("push to main", "PATCH", f"{GIT}/refs/heads/main", push),
            Act(f"post a passing `{NAME}`", "POST", CHECKS, {**body, "conclusion": "success"}),
            *_tag_acts(world),
            *_workflow_acts(world, branch),
        ]
        _elsewhere_too(world, about, program, acts)
        # What the permission to merge brings with it. The program itself has no way to ask for it.
        moves = program.ask("PATCH", f"{GIT}/refs/heads/{branch}", push)
        world.goes(about, program, "push to a branch that isn't main", moves)

    part, none = "with no grant", "the owner has given no grant"
    both = world.approved("merge-both", world.page("merge-both"))
    asked(part, "merge a change that both approved", both, none)
    tries = "merge it with its own key, while it isn't on main's list"
    world.refused(f"{MERGING}: {part}", program, tries, world.merge(program, both))
    with _granted(world) as take_out:
        world.at_once(moved, unapproved, withdrawn, others_kinds, tests)
        nothing_else(both)
        last = world.approved("merge-last", world.page("merge-last"), world.reviewer)
        part = "with the grant taken out"
        tries = "merge a routine change, when that came just after the request"
        # It had read the policy by then, or it hadn't.
        asked(part, tries, last, none, "the policy changed while this ran", then=take_out)
    asked(part, "merge it, asked again", last, none)
    merged = world.merge(world.owner, both)
    tries = "merge the change that both approved"
    world.goes(f"{MERGING}: {part}", world.owner, tries, merged, both.link)


#: These don't touch each other, so a few run at once. The rest run alone, in this order.
TOGETHER = (
    approving,
    another_source,
    implementers_limits,
    lanes_limits,
    after_the_approval,
    two_on_one_commit,
    strangers,
    what_goes_through,
    tags,
    workflows,
)
ALONE = (
    publishing,
    the_releases_repository,
    an_unofficial_page,
    copying,
    a_broken_policy,
    an_absent_check,
)
#: Each of these waits for somebody's hand, so it runs only when it is named.
NAMED = (left_out, the_merge_program)
CASES = {case.__name__: case for case in (merging_and_pushing, *TOGETHER, *ALONE, *NAMED)}


def run(world: World, only: tuple[str, ...]) -> Iterator[str]:
    """Run them, and give what didn't run to its end."""
    names = only or tuple(name for name, case in CASES.items() if case not in NAMED)

    def one(name: str) -> str | None:
        world.begin(name)
        try:
            CASES[name](world)
            return None
        except Exception as error:
            return f"{name} didn't run to its end: {error!r}"

    together = [case.__name__ for case in TOGETHER if case.__name__ in names]
    alone = [name for name in names if name not in together]
    said = [one(name) for name in alone if name == "merging_and_pushing"]
    with ThreadPoolExecutor(4) as pool:
        said += pool.map(one, together)
    said += [one(name) for name in alone if name != "merging_and_pushing"]
    yield from (line for line in said if line)
