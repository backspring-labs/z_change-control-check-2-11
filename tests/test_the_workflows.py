"""What the workflows must not lose: each of these holds a key, or decides who may start what."""

import re
from pathlib import Path

import pytest

from demonstration import place

ROOT = Path(__file__).parent.parent
OURS = sorted((ROOT / ".github/workflows").glob("*.yml"))
GUARDED = sorted((ROOT / "guarded/.github/workflows").glob("*.yml"))
OFFICIAL = sorted((ROOT / "official/.github/workflows").glob("*.yml"))
ALL = [*OURS, *GUARDED, *OFFICIAL]


def scripts(text: str) -> list[str]:
    """Every `run:` of a workflow, one line or a block."""
    found = []
    for match in re.finditer(r"^( *)(?:- )?run: (.*)\n((?:\1 +.*\n|\n)*)", text, re.M):
        found.append(match[2] + "\n" + match[3])
    return found


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.name)
def test_an_action_is_pinned_to_a_commit(path):
    """A tag can be moved to other code, and that code would run beside a key."""
    for used in re.findall(r"uses: (\S+)", path.read_text()):
        assert used.startswith("./") or re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", used), used


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.name)
def test_nothing_is_pasted_into_a_script(path):
    """A value written into a script's text can end a command and start its own."""
    found = scripts(path.read_text())
    assert len(found) == len(re.findall(r"\brun: ", path.read_text()))
    assert not [s for s in found if "${{" in s]


def test_the_guarded_repository_runs_nothing_of_a_pull_request():
    for path in GUARDED:
        text = path.read_text()
        assert "checkout" not in text
        assert "pull_request:" not in text


def test_a_reviews_own_workflow_holds_nothing():
    """It runs on the pull request's merge commit, so its author decides what is in it."""
    text = (ROOT / "guarded/.github/workflows/change-control-review.yml").read_text()
    assert "permissions: {}" in text and "secrets." not in text


@pytest.mark.parametrize(("name", "key"), [("judge", "CHECK_KEY"), ("merge", "MERGE_KEY")])
def test_a_key_is_read_from_its_environment_alone(name, key):
    """The environment admits main. Without it, a run on an old branch would judge by old rules."""
    path = ROOT / f".github/workflows/{name}.yml"
    (job,) = re.findall(rf"^  {name}:\n((?:    .*\n|\n)*)", path.read_text(), re.M)
    assert f"    environment:\n      name: {name}\n" in job and f"secrets.{key}" in job
    assert not [p.name for p in ALL if p != path and key in p.read_text()]


def test_what_merges_gets_no_more_than_a_merge_needs():
    """With write access to pull requests it could also approve what it merges."""
    text = (ROOT / ".github/workflows/merge.yml").read_text()
    asked = dict(re.findall(r"permission-([\w-]+): (\w+)", text))
    assert asked == {"checks": "read", "contents": "write", "pull-requests": "read"}


def test_nothing_but_the_owners_hand_publishes():
    """A release that a push, a tag or a schedule could start would be anybody's to start."""
    (path,) = OFFICIAL
    (starts,) = re.findall(r"^on:\n((?:  .*\n)*)", path.read_text(), re.M)
    assert re.findall(r"^  (\w+):", starts, re.M) == ["workflow_dispatch"]
    writes = [p.name for p in ALL if re.search(r"^ +contents: write", p.read_text(), re.M)]
    assert writes == [path.name]


def test_the_one_check_on_a_review_is_the_one_that_is_listened_for():
    name = re.search(
        r"^name: (.*)$", (GUARDED[0].parent / "change-control-review.yml").read_text(), re.M
    )
    assert f"workflows: [{name[1]}]" in (GUARDED[0].parent / "change-control.yml").read_text()


def test_the_guarded_repositorys_policy_lets_each_of_its_triggers_start():
    """GitHub blocks `pull_request_target` in a public repository unless a policy allows it. A policy
    that names that event alone would stop the same workflow's other two."""
    policy = place.starts()
    assert policy["conditions"]["workflow_path"]["include"] == [
        ".github/workflows/change-control-merge.yml",
        ".github/workflows/change-control.yml",
    ]
    (rule,) = policy["rules"]
    assert rule["parameters"]["allowed_events"] == [
        "pull_request_target",
        "workflow_dispatch",
        "workflow_run",
    ]
