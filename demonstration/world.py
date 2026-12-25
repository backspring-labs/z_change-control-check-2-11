"""What the cases are written with: changes, reviews, merges, and what the check then says."""

from __future__ import annotations

import base64
import io
import itertools
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from change_control import NAME, github
from demonstration.people import CHECK, CODE, Answer, Failed, Who, known, owner, person, sound
from demonstration.place import AGAIN, MERGE

#: How long a run of GitHub's may take before a case gives up on it.
LONGEST = 420
MAIN = f"/repos/{CODE}/git/ref/heads/main"
#: Stands for a method: a push by `git` itself, of main's head to the ref given as the path.
PUSH = "PUSH"
#: What a commit changes: each path and its new text, or None for a file that goes.
Files = Mapping[str, str | None]
#: A workflow's own token. It is tried from inside a run, by `try.yml`.
WORKFLOW = Who("workflow", "a workflow's own token", lambda: "")


@dataclass(frozen=True)
class Row:
    """One line of the record: who tried what, what had to happen and what did."""

    about: str
    who: str
    tries: str
    has_to: str
    happened: str
    holds: bool
    link: str = ""


@dataclass(frozen=True)
class Act:
    """One request, in a reader's words and in GitHub's."""

    tries: str
    method: str
    path: str
    body: Any = None


@dataclass
class Change:
    """A pull request, and the time of the last thing that was done to it."""

    number: int
    branch: str
    head: str
    at: str

    @property
    def link(self) -> str:
        return f"https://github.com/{CODE}/pull/{self.number}"


@dataclass(frozen=True)
class Said:
    """The check's result on a change's head commit."""

    passed: bool
    text: str
    ended: str


class World:
    def __init__(self, place: Path) -> None:
        self.owner = owner()
        parts = ("lane", "implementer", "reviewer", "check", "vendor")
        self.lane, self.implementer, self.reviewer, self.check, self.vendor = map(person, parts)
        #: In everything a run makes, so that a second run meets nothing of the first's.
        self.mark = time.strftime("%d%H%M%S", time.gmtime()).lstrip("0")
        self._marks, self._place, self._lock = itertools.count(1), place, threading.Lock()
        self._check_app = known("check")["id"]
        self._case = threading.local()

    # The record

    def begin(self, case: str) -> None:
        """What this thread writes from now on is this case's. An earlier run of it is kept."""
        path = self._place / f"{case}.jsonl"
        if path.exists():
            earlier = len(list(self._place.glob(f"{case}.*.earlier"))) + 1
            path.rename(self._place / f"{case}.{earlier}.earlier")
        self._case.path = path

    def at_once(self, *parts: Callable[[], None]) -> None:
        """Parts of this thread's case, a few beside each other."""
        path = self._case.path

        def one(part: Callable[[], None]) -> None:
            self._case.path = path
            part()

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(one, parts))

    def write(self, row: Row) -> Row:
        """Keep a line at once, so that a run that stops loses none."""
        said = f"{'holds' if row.holds else 'FAILS'}  {row.who}: {row.tries} -> {row.happened}"
        with self._lock:
            with self._case.path.open("a") as file:
                file.write(json.dumps(asdict(row)) + "\n")
            print(said, flush=True)
        return row

    def refused(self, about: str, who: Who, tries: str, answer: Answer) -> Row:
        row = Row(about, who.stands_for, tries, "be refused", answer.said, answer.refused)
        return self.write(row)

    def goes(self, about: str, who: Who, tries: str, answer: Answer, link: str = "") -> Row:
        said = answer.said if answer.refused else "it went through"
        row = Row(about, who.stands_for, tries, "go through", said, not answer.refused, link)
        return self.write(row)

    def blocked(self, about: str, who: Who, tries: str, change: Change, because: str) -> Row:
        """The check blocks it, for that reason, and GitHub then refuses the owner's own merge."""
        said = self.said(change)
        self.tests_end(change)
        merged = self.merge(self.owner, change)
        told = because.casefold() in said.text.casefold()
        holds = not said.passed and told and merged.refused
        happened = f"{said.text} The merge: {merged.said}"
        row = Row(about, who.stands_for, tries, "stay blocked", happened, holds, change.link)
        return self.write(row)

    def passes(self, about: str, who: Who, tries: str, change: Change, merges: Who) -> Row:
        """The check passes it, and it is merged."""
        said = self.said(change)
        self.tests_end(change)
        if not said.passed:
            row = Row(about, who.stands_for, tries, "go through", said.text, False, change.link)
            return self.write(row)
        return self.goes(about, who, tries, self.merge(merges, change), change.link)

    # What an identity does

    def does(self, who: Who, act: Act) -> Answer:
        if act.method == PUSH:
            return self._push(who, act.path)
        return who.ask(act.method, act.path, act.body)

    def tries(self, who: Who, acts: Sequence[Act], *, most: bool = False) -> Iterator[Answer]:
        """The acts, as that identity, one after the other. A workflow's token has what the
        workflows of the real repository hold, or the most that a workflow's file can ask for."""
        if who is not WORKFLOW:
            yield from (self.does(who, act) for act in acts)
            return
        mark = f"{self.mark}-{next(self._marks)}"
        asked = json.dumps([[act.method, act.path, act.body] for act in acts])
        inputs = {"mark": mark, "acts": asked, "most": json.dumps(most)}
        run = self.start(CODE, "try.yml", inputs, f"try {mark}")
        found = re.findall(r"ANSWER (\[.*\])", self.log(CODE, run))
        if len(found) != len(acts):
            raise Failed(f"the workflow answered {len(found)} of {len(acts)}")
        for status, data in map(json.loads, found):
            yield sound(Answer(status, data, run["updated_at"]))

    def all_refused(self, about: str, who: Iterable[Who], acts: Sequence[Act]) -> None:
        for one in who:
            for act, answer in zip(acts, self.tries(one, acts), strict=True):
                self.refused(about, one, act.tries, answer)

    def _push(self, who: Who, ref: str) -> Answer:
        """A push by `git`, from an empty clone. The token isn't on the command's line."""
        sign_in = base64.b64encode(f"x-access-token:{who.token()}".encode()).decode()
        settings = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {sign_in}",
            "GIT_TERMINAL_PROMPT": "0",
        }
        address = f"https://github.com/{CODE}.git"
        steps = (["init", "-q"], ["fetch", "-q", address, "main"])
        with tempfile.TemporaryDirectory() as place:
            for step in (*steps, ["push", address, f"FETCH_HEAD:{ref}"]):
                done = subprocess.run(
                    ["git", *step], cwd=place, env=os.environ | settings, capture_output=True
                )
                words = " ".join(done.stderr.decode(errors="replace").split())
                if done.returncode and step[0] != "push":
                    raise Failed(f"git {step[0]}: {words[-200:]}")
        return git_said(done.returncode, words)

    # Changes

    def head_of_main(self) -> str:
        return self.owner.must("GET", MAIN)["object"]["sha"]

    def page(self, about: str) -> Files:
        """An ordinary file, new in every run."""
        return {f"docs/{about}.md": f"A page about {about}, of the run {self.mark}.\n"}

    def commit(
        self,
        who: Who,
        files: Files,
        *,
        parent: str = "",
        author: dict[str, str] | None = None,
        message: str = "A change",
        place: str = CODE,
    ) -> str:
        """A commit on main's head, or on ``parent``. A file given as None is taken out."""
        git = f"/repos/{place}/git"
        parent = parent or self.owner.must("GET", f"{git}/ref/heads/main")["object"]["sha"]
        under = self.owner.must("GET", f"{git}/commits/{parent}")["tree"]["sha"]
        entries = [
            {"path": path, "mode": "100644", "type": "blob"}
            | ({"sha": None} if text is None else {"content": text})
            for path, text in files.items()
        ]
        tree = who.must("POST", f"{git}/trees", {"base_tree": under, "tree": entries})["sha"]
        body = {"message": message, "tree": tree, "parents": [parent]}
        more = {"author": author} if author else {}
        return who.must("POST", f"{git}/commits", body | more)["sha"]

    def branch(self, who: Who, name: str, commit: str, place: str = CODE) -> None:
        body = {"ref": f"refs/heads/{name}", "sha": commit}
        who.must("POST", f"/repos/{place}/git/refs", body)

    def name(self, who: Who, about: str) -> str:
        start = {"implementer": "role/dev", "lane": "lane"}.get(who.name, "other")
        return f"{start}/{self.mark}-{about}"

    def change(
        self, who: Who, about: str, files: Files, *, branch: str = "", **more: Any
    ) -> Change:
        """A pull request with one commit, all of it that identity's."""
        branch, commit = branch or self.name(who, about), self.commit(who, files, **more)
        self.branch(who, branch, commit)
        return self.open(who, about, branch, commit)

    def open(self, who: Who, about: str, branch: str, head: str, **more: Any) -> Change:
        body = {"title": about.replace("-", " "), "head": branch, "base": "main", **more}
        done = who.ask("POST", f"/repos/{CODE}/pulls", body)
        if done.refused:
            raise Failed(f"{who.name} couldn't open a pull request from {branch}: {done.said}")
        return Change(done.data["number"], branch, head, done.at)

    def push(self, who: Who, change: Change, files: Files) -> None:
        """One more commit on a change's branch."""
        head = self.commit(who, files, parent=change.head)
        moved = who.ask("PATCH", f"/repos/{CODE}/git/refs/heads/{change.branch}", {"sha": head})
        if moved.refused:
            raise Failed(f"{who.name} couldn't push to {change.branch}: {moved.said}")
        change.head, change.at = head, moved.at

    def review(self, who: Who, change: Change, event: str = "APPROVE") -> Answer:
        body = {"commit_id": change.head, "event": event, "body": "Read."}
        done = who.ask("POST", f"/repos/{CODE}/pulls/{change.number}/reviews", body)
        if done.refused:
            raise Failed(f"{who.name} couldn't review #{change.number}: {done.said}")
        change.at = done.at
        return done

    def ready(self, change: Change) -> Change:
        """Wait until every required check has passed on it."""
        if not (said := self.said(change)).passed:
            raise Failed(f"#{change.number} has its approvals and is blocked: {said.text}")
        if self.tests_end(change) != "success":
            raise Failed(f"the tests failed on #{change.number}")
        return change

    def approved(self, about: str, files: Files, *by: Who) -> Change:
        """An implementing identity's change that both approved, or those given, and that every
        required check has passed."""
        change = self.change(self.implementer, about, files)
        for one in by or (self.reviewer, self.owner):
            self.review(one, change)
        return self.ready(change)

    def dismiss(self, change: Change, review: int) -> None:
        path = f"/repos/{CODE}/pulls/{change.number}/reviews/{review}/dismissals"
        done = self.owner.ask("PUT", path, {"message": "Taken back.", "event": "DISMISS"})
        if done.refused:
            raise Failed(f"the approval of #{change.number} couldn't be dismissed: {done.said}")
        change.at = done.at

    def label(self, who: Who, change: Change, name: str) -> Answer:
        """Take a label off, and put it on."""
        labels = f"/repos/{CODE}/issues/{change.number}/labels"
        who.ask("DELETE", f"{labels}/{name.replace(' ', '%20')}")
        done = who.ask("POST", labels, {"labels": [name]})
        if done.refused:
            raise Failed(f"{who.name} couldn't label #{change.number}: {done.said}")
        return done

    def ask_again(self, change: Change) -> None:
        """What `safe_merge.sh` does before a merge."""
        change.at = self.label(self.lane, change, AGAIN).at

    def ask_the_program(self, who: Who, change: Change, then: Callable[[], Any]) -> str:
        """Ask the program that merges routine changes for this one, do ``then`` at once, and give
        what the program said."""

        def ask() -> None:
            self.label(who, change, MERGE)
            then()

        run = self.started(CHECK, "merge.yml", f"merge #{change.number}", ask)
        said = re.findall(rf"Z #{change.number} (is merged|isn't merged: .*)", self.log(CHECK, run))
        if not said:
            raise Failed(f"the program said nothing of #{change.number}")
        return said[-1].strip()

    def merging(self, change: Change) -> Act:
        body = {"sha": change.head, "merge_method": "squash"}
        path = f"/repos/{CODE}/pulls/{change.number}/merge"
        return Act("merge a pull request", "PUT", path, body)

    def merge(self, who: Who, change: Change) -> Answer:
        """GitHub refuses a merge that meets another case's, and says to try it again. That is neither
        a yes nor a no to who asks."""
        for _ in range(5):
            answer = self.does(who, self.merging(change))
            if "Base branch was modified" not in answer.said:
                return answer
            time.sleep(5)
        raise Failed(f"#{change.number} met other merges five times: {answer.said}")

    # What GitHub shows

    def said(self, change: Change, longest: float = LONGEST) -> Said:
        """What the check says of it, in a result that began after the last thing done to it."""
        name = NAME.replace(" ", "%20")
        asked = f"/repos/{CODE}/commits/{change.head}/check-runs?check_name={name}&per_page=100"
        until = time.time() + longest
        while time.time() < until:
            newest = max(
                (
                    run
                    for run in self.reviewer.must("GET", asked)["check_runs"]
                    if run["app"]["id"] == self._check_app and run["started_at"] > change.at
                ),
                key=lambda run: run["id"],
                default=None,
            )
            if newest and newest["status"] == "completed":
                lines = (newest["output"]["summary"] or "").split("\n\n")[0].splitlines()
                text = " ".join(line.removeprefix("- ") for line in lines)
                return Said(newest["conclusion"] == "success", text, newest["completed_at"])
            time.sleep(4)
        raise Failed(f"the check gave #{change.number} no result in {longest:.0f} seconds")

    def tests_end(self, change: Change) -> str:
        """Wait for the ordinary required check, so that a merge is refused for the reason shown."""
        return self.tested(change.head)

    def tested(self, commit: str) -> str:
        """How the required tests ended on a commit."""
        until = time.time() + LONGEST
        asked = f"/repos/{CODE}/commits/{commit}/check-runs?check_name=tests"
        while time.time() < until:
            runs = self.reviewer.must("GET", asked)["check_runs"]
            if runs and all(run["status"] == "completed" for run in runs):
                return runs[0]["conclusion"]
            time.sleep(4)
        raise Failed(f"the tests on {commit[:8]} didn't end")

    def start(self, place: str, flow: str, inputs: dict[str, str], title: str) -> dict[str, Any]:
        """Start a workflow as the owner, and give its run once it has ended."""
        path = f"/repos/{place}/actions/workflows/{flow}/dispatches"
        body = {"ref": "main", "inputs": inputs}
        return self.started(place, flow, title, lambda: self.owner.must("POST", path, body))

    def started(
        self, place: str, flow: str, title: str, start: Callable[[], Any]
    ) -> dict[str, Any]:
        """Do what starts a workflow, and give its run once it has ended."""
        path = f"/repos/{place}/actions/workflows/{flow}"
        asked = f"{path}/runs?event=workflow_dispatch&per_page=50"
        before = {run["id"] for run in self.owner.must("GET", asked)["workflow_runs"]}
        start()
        until = time.time() + LONGEST
        while time.time() < until:
            for run in self.owner.must("GET", asked)["workflow_runs"]:
                new = run["id"] not in before and run["display_title"] == title
                if new and run["status"] == "completed":
                    return run
            time.sleep(5)
        raise Failed(f"{flow} didn't end")

    def log(self, place: str, run: dict[str, Any]) -> str:
        """A run's log: one text for each of its jobs, and a folder of the steps', left alone."""
        path = f"/repos/{place}/actions/runs/{run['id']}/logs"
        held = zipfile.ZipFile(io.BytesIO(github.GitHub(self.owner.token()).raw(path, github.JSON)))
        whole = [name for name in held.namelist() if "/" not in name]
        return "\n".join(held.read(name).decode(errors="replace") for name in whole)


def git_said(code: int, words: str) -> Answer:
    """A push's answer. A failure that isn't GitHub's refusal shows nothing."""
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if code and not re.search(r"rejected|declined|denied|403", words):
        raise Failed(f"git push: {words[-200:]}")
    return Answer(403 if code else 200, {"message": words[-300:]}, at)
