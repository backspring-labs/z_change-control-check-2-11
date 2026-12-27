"""The scratch repositories: what they hold, and the settings the design proposes for the real ones.

    python3 -m demonstration place

Everything here is done by the owner's account, and doing it again changes only what differs.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from change_control import NAME, releases
from change_control.github import GitHub
from change_control.publish import ACTIONS
from demonstration.people import (
    CHECK,
    CODE,
    FORK,
    ORG,
    RELEASES,
    Failed,
    Who,
    folder,
    known,
    made,
    owner,
    person,
)

ROOT = Path(__file__).parent.parent
SCRATCH = Path(__file__).parent / "scratch/code"
#: GitHub Actions' own account, which every workflow's token acts as.
WORKFLOW_ACCOUNT = 41898282
AGAIN, MERGE = "judge again", "merge"


def files(place: Path) -> dict[str, tuple[str, str]]:
    """A folder's files: each path, its mode and its text."""
    found = {}
    for path in sorted(p for p in place.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        mode = "100755" if path.stat().st_mode & 0o100 else "100644"
        found[path.relative_to(place).as_posix()] = (mode, path.read_text(encoding="utf-8"))
    return found


def this_repository() -> dict[str, tuple[str, str]]:
    """The check itself, as committed here."""
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    found = {}
    for line in listed.stdout.splitlines():
        about, _, path = line.partition("\t")
        mode, _, blob = about.split()
        shown = ["git", "cat-file", "blob", blob]
        text = subprocess.run(shown, cwd=ROOT, capture_output=True, text=True, check=True).stdout
        found[path] = (mode, text)
    return found


def policy(ids: dict[str, int], repository_id: int) -> str:
    return f"""# The policy of the scratch repository.
schema = 1
protected = ["src/auth/**", "scripts/**", "site/content/releases/**"]

[repository]
name = "{CODE}"
id = {repository_id}
base = "main"

[owner]
id = {ids["owner"]}

[releases]
checks = ["tests"]

[[identity]]
id = {ids["lane"]}
label = "the lane"
role = "lane"

[[identity]]
id = {ids["implementer"]}
label = "the implementing identity"
role = "implementer"
branch = "role/dev/"
allowed = ["docs/**", "src/**", "requirements/*.lock"]
reviewers = [{ids["reviewer"]}]

[[identity]]
id = {ids["reviewer"]}
label = "the reviewing identity"
role = "reviewer"

[refresh]
branch = "deps/refresh-"
author = {ids["implementer"]}
pusher = {WORKFLOW_ACCOUNT}
allowed = ["requirements/*.lock"]
"""


def repository(who: Who, name: str, about: str) -> int:
    """The repository's id. It is made when it isn't there, public, and with one commit in it."""
    found = who.ask("GET", f"/repos/{name}")
    if found.refused:
        body = {
            "name": name.partition("/")[2],
            "description": about,
            "private": False,
            "auto_init": True,
            "has_wiki": False,
            "has_projects": False,
        }
        return who.must("POST", f"/orgs/{ORG}/repos", body)["id"]
    return found.data["id"]


def put(who: Who, name: str, held: dict[str, tuple[str, str]], message: str) -> str:
    """Make main hold exactly these files, by one commit, and give that commit. `git` pushes it with
    this account's own SSH key: the sign-in that `gh` keeps may not write a workflow's file."""
    address = f"git@github.com:{name}.git"
    mail = f"{who.id}+{who.login}@users.noreply.github.com"
    settings = ["-c", f"user.name={who.login}", "-c", f"user.email={mail}"]
    with tempfile.TemporaryDirectory() as aside:

        def git(*command: str, text: str = "") -> str:
            done = subprocess.run(
                ["git", *settings, *command], cwd=aside, input=text, capture_output=True, text=True
            )
            if done.returncode:
                raise Failed(f"git {command[0]} for {name}: {done.stderr.strip()[-300:]}")
            return done.stdout.strip()

        git("init", "-q")
        git("fetch", "-q", "--depth", "1", address, "main")
        head = git("rev-parse", "FETCH_HEAD")
        for path, (mode, text) in held.items():
            blob = git("hash-object", "-w", "--stdin", text=text)
            git("update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}")
        tree = git("write-tree")
        if tree == git("rev-parse", "FETCH_HEAD^{tree}"):
            return head
        commit = git("commit-tree", tree, "-p", head, "-m", message)
        git("push", "-q", address, f"{commit}:refs/heads/main")
        return commit


def variable(who: Who, name: str, key: str, value: str) -> None:
    body = {"name": key, "value": value}
    if who.ask("GET", f"/repos/{name}/actions/variables/{key}").refused:
        who.must("POST", f"/repos/{name}/actions/variables", body)
    else:
        who.must("PATCH", f"/repos/{name}/actions/variables/{key}", body)


def secret(name: str, key: str, part: str, *more: str) -> None:
    """GitHub takes a secret sealed, and `gh` seals it. The key goes in by a pipe, unprinted."""
    with (folder() / f"{part}.pem").open() as held:
        command = ["gh", "secret", "set", key, "--repo", name, *more]
        subprocess.run(command, stdin=held, check=True, capture_output=True)


def environment(who: Who, name: str, key: str, part: str) -> None:
    """An environment of the check's repository, which main alone may use, and the key it holds."""
    only_main = {"protected_branches": False, "custom_branch_policies": True}
    where = f"/repos/{CHECK}/environments/{name}"
    who.must("PUT", where, {"deployment_branch_policy": only_main})
    rules = who.must("GET", f"{where}/deployment-branch-policies")["branch_policies"]
    if [rule["name"] for rule in rules] != ["main"]:
        who.must("POST", f"{where}/deployment-branch-policies", {"name": "main"})
    secret(CHECK, key, part, "--env", name)


def tags(who: Who, name: str, rules: list[str], passes: list[dict[str, Any]]) -> None:
    body = {
        "name": "tags",
        "target": "tag",
        "enforcement": "active",
        "bypass_actors": passes,
        "conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}},
        "rules": [{"type": rule} for rule in rules],
    }
    there = [r["id"] for r in who.must("GET", f"/repos/{name}/rulesets") if r["name"] == "tags"]
    if there:
        who.must("PUT", f"/repos/{name}/rulesets/{there[0]}", body)
    else:
        who.must("POST", f"/repos/{name}/rulesets", body)


def starts() -> dict[str, Any]:
    """The guarded repository's Actions policy, read off its workflows. In a public repository GitHub
    blocks `pull_request_target` unless a policy allows it (from December 2026), and then no pull
    request starts the check. A policy names every event of the workflows that it covers."""
    texts = {path: text for path, (_, text) in files(ROOT / "guarded").items()}
    ours = {
        path: text
        for path, text in texts.items()
        if re.search(r"^  pull_request_target:", text, re.M)
    }
    events = {
        event
        for text in ours.values()
        for event in re.findall(
            r"^  (\w+):$", text.partition("\non:\n")[2].partition("\n\n")[0], re.M
        )
    }
    return {
        "name": "change control may start",
        "target": "actions",
        "enforcement": "active",
        "conditions": {"workflow_path": {"include": sorted(ours), "exclude": []}},
        "rules": [
            {
                "type": "restrict_action_events",
                "parameters": {"allowed_events": sorted(events)},
            }
        ],
    }


def may_start(who: Who, name: str) -> None:
    body, where = starts(), f"/repos/{name}/actions/policies"
    there = [p["id"] for p in who.must("GET", where)["policies"] if p["name"] == body["name"]]
    if there:
        who.must("PUT", f"{where}/{there[0]}", body)
    else:
        who.must("POST", where, body)


def main_protection(who: Who, check_app: int, *apps: str) -> dict[str, Any]:
    """The design's §2.5: the owner and these Apps may update main, and nobody else."""
    body = {
        "required_status_checks": {
            "strict": False,
            "checks": [
                {"context": "tests", "app_id": ACTIONS},
                {"context": NAME, "app_id": check_app},
            ],
        },
        "enforce_admins": True,
        "required_pull_request_reviews": {"required_approving_review_count": 0},
        "restrictions": {"users": [who.login], "teams": [], "apps": list(apps)},
    }
    return who.must("PUT", f"/repos/{CODE}/branches/main/protection", body)


def the_check(boss: Who, code: int) -> None:
    """The check's own files on its main, with the scratch repository's policy. No setting changes."""
    ids = {part: person(part).id for part in ("lane", "implementer", "reviewer")}
    ids["owner"] = boss.id
    held = this_repository()
    held["policy.toml"] = ("100644", policy(ids, code))
    listed = releases.pages(GitHub(boss.token()), CODE)
    held["releases.json"] = ("100644", json.dumps(listed, indent=1, sort_keys=True) + "\n")
    # Once a day on the real one. Here twice an hour, so that one is seen to start by itself.
    at = ".github/workflows/releases.yml"
    mode, text = held[at]
    held[at] = (mode, text.replace('cron: "17 9 * * *"', 'cron: "7,37 * * * *"'))
    put(boss, CHECK, held, "The check, with the scratch repository's policy")


def build() -> None:
    boss = owner()
    say = print
    code = repository(boss, CODE, "Scratch: stands in for a repository that change control guards")
    repository(boss, CHECK, "Scratch: stands in for the check's own repository")
    repository(boss, RELEASES, "Scratch: stands in for the official releases' repository")
    say("the repositories are there")

    # The code's main, its old tags and its old release page, before anything is protected.
    guarded = files(ROOT / "guarded")
    if boss.ask("GET", f"/repos/{CODE}/git/ref/tags/v0.9.0").refused:
        commit = put(boss, CODE, files(SCRATCH) | guarded, "The scratch repository")
        for tag in ("v0.7.0", "v0.8.0", "v0.9.0"):
            body = {"ref": f"refs/tags/{tag}", "sha": commit}
            boss.must("POST", f"/repos/{CODE}/git/refs", body)
        page = {"tag_name": "v0.9.0", "name": "v0.9.0", "body": "An old release."}
        boss.must("POST", f"/repos/{CODE}/releases", page)
    if boss.ask("GET", f"/repos/{FORK}").refused:
        body = {"organization": ORG, "name": FORK.partition("/")[2]}
        boss.must("POST", f"/repos/{CODE}/forks", body)
    for label, asks in ((AGAIN, "Asks for a fresh result"), (MERGE, "Asks a program to merge it")):
        if boss.ask("GET", f"/repos/{CODE}/labels/{label.replace(' ', '%20')}").refused:
            body = {"name": label, "color": "5319e7", "description": asks}
            boss.must("POST", f"/repos/{CODE}/labels", body)
    for name in (CODE, CHECK, RELEASES):
        limits = {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": False}
        boss.must("PUT", f"/repos/{name}/actions/permissions/workflow", limits)
    say("their content is there")

    missing = [
        part for part in ("check", "trigger", "lane", "implementer", "reviewer") if not made(part)
    ]
    if missing:
        return say(f"next, the test Apps: {', '.join(missing)} aren't made yet")

    # The check's repository, and the keys it holds.
    variable(boss, CHECK, "GUARDED", CODE.partition("/")[2])
    variable(boss, CHECK, "CHECK_CLIENT_ID", known("check")["client_id"])
    environment(boss, "judge", "CHECK_KEY", "check")
    if made("executor"):
        variable(boss, CHECK, "MERGE_CLIENT_ID", known("executor")["client_id"])
        environment(boss, "merge", "MERGE_KEY", "executor")

    the_check(boss, code)
    say("the check's repository is ready")

    # The guarded repository's trigger, then its protection.
    may_start(boss, CODE)
    variable(boss, CODE, "CHANGE_CONTROL_REPOSITORY", CHECK.partition("/")[2])
    variable(boss, CODE, "CHANGE_CONTROL_CLIENT_ID", known("trigger")["client_id"])
    secret(CODE, "CHANGE_CONTROL_KEY", "trigger")
    main_protection(boss, known("check")["id"], known("lane")["slug"])
    only_owner = [{"actor_type": "OrganizationAdmin", "actor_id": 1, "bypass_mode": "always"}]
    tags(boss, CODE, ["creation", "update", "deletion"], only_owner)
    say("the guarded repository is protected")

    # The releases' repository: a published tag can't move, not even by the owner's hand.
    variable(boss, RELEASES, "CHECK", CHECK)
    boss.must("PUT", f"/repos/{RELEASES}/immutable-releases")
    tags(boss, RELEASES, ["update", "deletion"], [])
    put(boss, RELEASES, files(ROOT / "official"), "The one workflow that publishes")
    say(f"the releases' repository is ready, at {time.strftime('%H:%M UTC', time.gmtime())}")
