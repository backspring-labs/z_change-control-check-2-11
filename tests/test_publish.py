"""A published release can't be put right afterwards, so what is wrong has to be refused first."""

import hashlib
import io
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from hub import HEAD, OLD, OWNER, POLICY, STRANGER

from change_control import publish, releases

TAG, SOURCE, RECORDS = "v1.2.3", "widget-1.2.3-source.tar.gz", "widget-1.2.3-records.tar.gz"
NOTES = """# Changelog

## [Unreleased]

## [1.2.3] — 2026-01-05
What changed.

### Fixed
- A thing.

## [1.2.2] — 2026-01-01
Older.
"""
TIMELINE = "### v1.2.3 (2026-01-05) — Current — the steady release\n### v1.2.2 (2026-01-01) — old\n"
THE_RECORDS = b"what the line recorded"
PACKAGE = f"""version: 1.2.3
records:
  asset: {RECORDS}
  sha256: {hashlib.sha256(THE_RECORDS).hexdigest()}
  files: 3
"""
#: The commit's files: the path, whether it runs, and its bytes. None is a link to the last one.
FILES = {
    "README.md": (False, b"hello\n"),
    "run.sh": (True, b"echo\n"),
    "docs/link": (None, b"../a"),
}


def blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def archive(files, more=()):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for path, (runs, data) in [*files.items(), *more]:
            member = tarfile.TarInfo(f"acme-widget-aaaaaaa/{path}")
            if runs is None:
                member.type, member.linkname = tarfile.SYMTYPE, data.decode()
                tar.addfile(member)
            else:
                member.size, member.mode = len(data), 0o775 if runs else 0o664
                tar.addfile(member, io.BytesIO(data))
        tar.addfile(directory("acme-widget-aaaaaaa/docs"))
    return out.getvalue()


def directory(name):
    member = tarfile.TarInfo(name)
    member.type = tarfile.DIRTYPE
    return member


def check(name, conclusion="success", app=publish.ACTIONS):
    return {"name": name, "conclusion": conclusion, "app": {"id": app}}


class Shelf:
    """The guarded repository at one tag, the releases' repository, and the comparison's runs."""

    def __init__(self, hub):
        self.hub, self.tag = hub, {"type": "commit", "sha": HEAD}
        self.base = HEAD
        self.checks = [check("tests"), check("integration"), check("docs", "skipped")]
        self.texts = {
            f"CHANGELOG.md?ref={HEAD}": NOTES,
            f"docs/ROADMAP.md?ref={HEAD}": TIMELINE,
            f"site/content/releases/{TAG}/package.yaml?ref=main": PACKAGE,
        }
        self.files, self.truncated, self.source = dict(FILES), False, archive(FILES)
        self.ran = [datetime.now(UTC) - timedelta(hours=20)]
        self.releases, self.assets, self.immutable = [], {}, True
        #: The tags of older releases, and the files on their pages in the guarded repository.
        self.older, self.page_files = {}, {}
        self.on_publish = lambda: None
        hub.others = {
            "/repos/acme/widget/git/": self.git,
            "/repos/acme/widget/compare/": lambda *_: (
                200,
                {"merge_base_commit": {"sha": self.base}},
                {},
            ),
            f"/repos/acme/widget/commits/{HEAD}/check-runs": lambda *_: (
                200,
                {"check_runs": self.checks},
                {},
            ),
            "/repos/acme/widget/contents/": self.contents,
            "/repos/acme/widget/tarball/": lambda *_: self.elsewhere("source"),
            "/repos/acme/check/actions/workflows/releases.yml/runs": self.runs,
            "/repos/acme/releases/releases": self.shelf,
            "/repos/acme/widget/releases/assets/": lambda _, rest, __: self.elsewhere(
                f"page/{rest}"
            ),
            "/elsewhere/page/": lambda _, rest, __: (200, self.page_files[int(rest)], {}),
            "/elsewhere/source": lambda *_: (200, self.source, {}),
            "/elsewhere/asset/": lambda _, rest, __: (200, self.assets[int(rest)]["data"], {}),
        }

    def elsewhere(self, rest):
        return 302, {}, {"Location": f"{self.hub.api}/elsewhere/{rest}"}

    def git(self, _, rest, __):
        if rest.startswith("trees/"):
            rows = [{"path": "docs", "mode": "040000", "type": "tree", "sha": "0" * 40}]
            for path, (runs, data) in self.files.items():
                mode = "120000" if runs is None else "100755" if runs else "100644"
                rows.append({"path": path, "mode": mode, "type": "blob", "sha": blob(data)})
            return 200, {"tree": rows, "truncated": self.truncated}, {}
        if rest == f"tags/{OLD}":
            return 200, {"object": {"type": "commit", "sha": HEAD}}, {}
        if rest == f"ref/tags/{TAG}":
            return 200, {"object": self.tag}, {}
        if rest.removeprefix("ref/tags/") in self.older:
            return 200, {"object": {"type": "commit", "sha": HEAD}}, {}
        return 404, {}, {}

    def contents(self, _, rest, __):
        text = self.texts.get(rest)
        return (404, {}, {}) if text is None else (200, text.encode(), {})

    def runs(self, _, rest, __):
        asked = parse_qs(urlsplit(rest).query)
        assert asked["event"] == ["schedule"] and asked["status"] == ["success"]
        rows = [{"created_at": f"{at:%Y-%m-%dT%H:%M:%SZ}"} for at in self.ran]
        return 200, {"workflow_runs": rows}, {}

    def shelf(self, method, rest, body):
        path, _, query = rest.partition("?")
        parts = path.split("/")[1:]
        if parts and parts[0] == "assets":
            return self.elsewhere(f"asset/{parts[1]}")
        if method == "GET" and not parts:
            return 200, self.releases, {}
        if method == "POST" and not parts:
            settled = self.immutable and not body["draft"]
            made = {"id": len(self.releases) + 1, "assets": [], "immutable": settled}
            self.releases.append(made | body)
            return 201, self.releases[-1], {}
        release = self.releases[int(parts[0]) - 1]
        if method == "POST":
            # GitHub takes no file for a release that is published already, so it could never be made.
            if release["immutable"]:
                return 422, {"message": "Cannot upload assets to an immutable release."}, {}
            self.add(parse_qs(query)["name"][0], body, release)
            return 201, {}, {}
        if method == "PATCH":
            self.on_publish()
            release |= body | {"immutable": self.immutable}
        return 200, release, {}

    def add(self, name, data, release=None):
        number = len(self.assets) + 1
        digest = f"sha256:{hashlib.sha256(data).hexdigest()}"
        self.assets[number] = {"id": number, "name": name, "digest": digest, "data": data}
        row = {k: v for k, v in self.assets[number].items() if k != "data"}
        (release or self.releases[-1])["assets"].append(row)


@pytest.fixture
def shelf(hub):
    return Shelf(hub)


@pytest.fixture
def step(hub, shelf, tmp_path, monkeypatch, capsys):
    (tmp_path / "policy.toml").write_text(POLICY)
    (tmp_path / "releases.json").write_text("{}")
    monkeypatch.setenv("GITHUB_ACTOR_ID", str(OWNER))

    def run(name, *, refused=False, tag=TAG):
        argv = [name, tag, "--to", "acme/releases", "--check", "acme/check"]
        argv += [
            "--policy",
            str(tmp_path / "policy.toml"),
            "--list",
            str(tmp_path / "releases.json"),
        ]
        assert publish.main(argv, api=hub.api) == int(refused)
        return capsys.readouterr().out

    return run


@pytest.fixture
def ready(shelf, step):
    """A draft as `draft` makes it, with the records the owner added."""
    step("draft")
    shelf.add(RECORDS, THE_RECORDS)
    return shelf.releases[0]


def test_the_draft_is_the_tagged_commits_and_isnt_published(shelf, step):
    said = step("draft")
    (draft,) = shelf.releases
    assert draft["draft"] is True and draft["tag_name"] == TAG
    assert draft["name"] == "v1.2.3 — the steady release"
    assert HEAD in draft["body"].splitlines()[0] and HEAD in said
    assert draft["body"].endswith("What changed.\n\n### Fixed\n- A thing.\n")
    assert [a["name"] for a in draft["assets"]] == [SOURCE]
    assert shelf.assets[1]["data"] == shelf.source


def test_the_two_steps_publish_it(shelf, step, ready):
    step("finish")
    assert ready["draft"] is False
    assert [a["name"] for a in ready["assets"]] == [SOURCE, RECORDS]


def test_what_is_published_says_what_the_commit_says(step, ready):
    """GitHub's page rewrites a draft's text when the owner adds a file to it there."""
    ready |= {"body": "What changed.\r\n", "name": "something else"}
    step("finish")
    assert ready["name"] == "v1.2.3 — the steady release" and "### Fixed" in ready["body"]


def test_a_tag_with_a_message_leads_to_its_commit(shelf, step):
    shelf.tag = {"type": "tag", "sha": OLD}
    assert HEAD in step("draft")


def test_no_file_is_fetched_with_the_token(hub, step, ready):
    step("finish")
    went = {path: sent for path, sent in hub.tokens.items() if path.startswith("/elsewhere/")}
    assert len(went) == 3 and set(went.values()) == {None}


def _set(name, value):
    return lambda shelf: setattr(shelf, name, value)


def _text(start, value):
    def change(shelf):
        shelf.texts |= {k: value for k in shelf.texts if k.startswith(start)}

    return change


def _ended(name, *conclusions, app=publish.ACTIONS):
    """The runs of that check on the commit, and how each ended."""

    def change(shelf):
        others = [c for c in shelf.checks if c["name"] != name]
        shelf.checks = others + [check(name, c, app) for c in conclusions]

    return change


NOT_THIS_COMMIT = {
    "it isn't on main": (_set("base", OLD), "isn't on main"),
    "there is no such tag": (_set("tag", {}), "failed"),
    "a check failed": (_ended("integration", "failure"), "`integration`"),
    "a check hasn't ended": (_ended("integration", None), "`integration`"),
    "a check was skipped": (_ended("integration", "skipped"), "`integration`"),
    "a check is missing": (_ended("integration"), "`integration`"),
    "a check passed once and failed once": (
        _ended("integration", "success", "failure"),
        "`integration`",
    ),
    "a check is another App's": (_ended("integration", "success", app=7), "`integration`"),
    "the notes are missing": (_text("CHANGELOG", NOTES.replace("[1.2.3]", "[1.2.30]")), "no notes"),
    "the notes are empty": (
        _text("CHANGELOG", "## [1.2.3] — 2026-01-05\n\n## [1.2.2] — 2026-01-01\nOlder."),
        "no notes",
    ),
    "the timeline has no entry": (
        _text("docs/ROADMAP", "### v1.2.30 (2026-01-05) — x"),
        "no entry",
    ),
    "the comparison has stopped": (
        _set("ran", [datetime.now(UTC) - timedelta(days=3)]),
        "comparison",
    ),
    "the comparison never ran": (_set("ran", []), "hasn't run yet"),
    "an unlisted page is up": (
        lambda s: s.hub.releases.append(
            {
                "id": 9,
                "tag_name": "v9",
                "name": "",
                "body": "",
                "draft": False,
                "prerelease": False,
                "assets": [],
            }
        ),
        "isn't on the list",
    ),
}


@pytest.mark.parametrize("why", NOT_THIS_COMMIT)
@pytest.mark.parametrize("name", ["draft", "finish"])
def test_a_commit_that_may_not_be_released_is_refused(request, shelf, step, name, why):
    release = request.getfixturevalue("ready") if name == "finish" else None
    change, said = NOT_THIS_COMMIT[why]
    change(shelf)
    assert said in step(name, refused=True)
    assert release["draft"] if release else shelf.releases == []


def test_a_check_the_policy_doesnt_name_stops_nothing(shelf, step):
    """The one that looks for a release's package fails until it lands, which is after the tag."""
    _ended("release packages captured", "failure")(shelf)
    step("draft")
    assert len(shelf.releases) == 1


@pytest.mark.parametrize("name", ["draft", "finish"])
def test_only_the_owner_publishes(shelf, step, ready, monkeypatch, name):
    monkeypatch.setenv("GITHUB_ACTOR_ID", str(STRANGER))
    assert "only the owner" in step(name, refused=True)
    assert ready["draft"]


@pytest.mark.parametrize("tag", ["1.2.3", "v1.2", "v1.2.3-rc1", "v1.2.3/../x", "main"])
def test_only_a_releases_tag_is_released(shelf, step, tag):
    assert "written like" in step("draft", refused=True, tag=tag)


def test_a_second_draft_isnt_made(shelf, step, ready):
    assert "already" in step("draft", refused=True)
    assert len(shelf.releases) == 1


ANOTHER = {
    "a changed file": FILES | {"README.md": (False, b"hullo\n")},
    "a file that isn't the commit's": FILES | {"extra.sh": (True, b"")},
    "a missing file": {k: v for k, v in FILES.items() if k != "run.sh"},
    "a file that runs, and shouldn't": FILES | {"README.md": (True, b"hello\n")},
    "a link that leads elsewhere": FILES | {"docs/link": (None, b"../b")},
    "a link made a file": FILES | {"docs/link": (False, b"../a")},
}


@pytest.mark.parametrize("what", ANOTHER)
def test_a_source_archive_that_isnt_the_commits_is_refused(shelf, step, ready, what):
    shelf.assets[1]["data"] = archive(ANOTHER[what])
    assert "source archive isn't" in step("finish", refused=True)
    assert ready["draft"]


def test_a_file_twice_in_the_archive_is_refused(shelf, step, ready):
    """The first copy is the commit's. Whoever unpacks it gets the last."""
    first = [("README.md", (False, b"hullo\n")), ("README.md", (False, b"hello\n"))]
    others = {k: v for k, v in FILES.items() if k != "README.md"}
    shelf.assets[1]["data"] = archive(others, first)
    assert "`README.md`" in step("finish", refused=True)


def test_a_source_archive_is_compared_before_the_draft_is_made(shelf, step):
    shelf.source = archive(ANOTHER["a changed file"])
    assert "source archive isn't" in step("draft", refused=True)
    assert shelf.releases == []


def test_a_list_github_cut_short_is_refused(shelf, step, ready):
    shelf.truncated = True
    assert "only a part" in step("finish", refused=True)
    assert ready["draft"]


def test_other_records_than_the_packages_are_refused(shelf, step, ready):
    shelf.assets[2]["data"] = b"what somebody else recorded"
    assert "isn't the file" in step("finish", refused=True)
    assert ready["draft"]


@pytest.mark.parametrize(
    "text",
    [
        "version: 1.2.3\n",
        "records:\n  asset: x.tgz\n  sha256: 12\n",
        "notes: |\n   records:\n",
        "records:\n  none: ''\n",
        "records:\n  none:\nnotes: x\n",
    ],
)
def test_a_package_that_names_no_records_is_refused(shelf, step, ready, text):
    _text("site/", text)(shelf)
    assert "doesn't name" in step("finish", refused=True)
    assert ready["draft"]


def test_a_release_without_records_is_published_when_its_package_says_so(shelf, step):
    """A fix may ship with no cycle to record. Its package says why, and the draft holds the source
    alone: a file beside it is one that the package doesn't know of."""
    _text("site/", "tag: v1.2.3\nrecords:\n  none: a fix with no cycle\n")(shelf)
    step("draft")
    shelf.add(RECORDS, THE_RECORDS)
    assert f"has to hold `{SOURCE}`, and it holds" in step("finish", refused=True)
    shelf.releases[0]["assets"].pop()
    assert "without records, as its package says" in step("finish")
    assert shelf.releases[0]["draft"] is False


def test_a_package_that_hasnt_landed_is_named(shelf, step, ready):
    """It lands after the tag, so this is what the owner meets by starting `finish` too early."""
    shelf.texts = {k: v for k, v in shelf.texts.items() if not k.startswith("site/")}
    said = step("finish", refused=True)
    assert "404" in said and f"site/content/releases/{TAG}/package.yaml" in said
    assert ready["draft"]


def test_the_draft_holds_the_two_files_and_no_other(shelf, step, ready):
    shelf.add("install.sh", b"")
    assert "`install.sh`" in step("finish", refused=True)
    shelf.releases[0]["assets"] = []
    assert "it holds nothing" in step("finish", refused=True)
    assert ready["draft"]


def test_there_has_to_be_one_draft(shelf, step, ready):
    shelf.releases.append(ready | {"id": 2})
    assert "one draft" in step("finish", refused=True)
    shelf.releases[:] = []
    assert "one draft" in step("finish", refused=True)


def test_a_release_that_is_published_isnt_touched_again(shelf, step, ready):
    step("finish")
    ready["body"] = "The owner's later words."
    assert "one draft" in step("finish", refused=True)
    assert ready["body"] == "The owner's later words."


def test_a_release_whose_files_can_still_change_is_said_to_be(shelf, step, ready):
    shelf.immutable = False
    assert "can still be changed" in step("finish", refused=True)


def test_a_file_swapped_while_it_was_checked_is_said(shelf, step, ready):
    def swap():
        ready["assets"][1]["digest"] = "sha256:" + "0" * 64

    shelf.on_publish = swap
    assert "isn't the one that was checked" in step("finish", refused=True)


def test_the_list_is_read_as_the_owner_wrote_it(hub, shelf, step, tmp_path):
    """The page that is listed doesn't stop a release, and an unreadable list does."""
    NOT_THIS_COMMIT["an unlisted page is up"][0](shelf)
    listed = tmp_path / "releases.json"
    assert (
        releases.main(
            ["--policy", str(tmp_path / "policy.toml"), "--list", str(listed), "--write"],
            api=hub.api,
        )
        == 0
    )
    step("draft")
    Path(listed).write_text("{")
    assert "failed" in step("finish", refused=True)


def test_a_file_that_isnt_the_one_that_was_read_isnt_published(shelf, step, ready):
    """A tag that was published once can never be used again, so this is seen before, not after."""
    ready["assets"][1]["digest"] = "sha256:" + "0" * 64
    assert "another file" in step("finish", refused=True)
    assert ready["draft"]


# The releases that the guarded repository published before there was a place for them


def published(shelf, tag, records=None, package=None):
    """One of them: its page, and its package on main."""
    number = len(shelf.hub.releases) + 1
    name, files = f"widget-{tag[1:]}-records.tar.gz", []
    if records is not None:
        shelf.page_files[number] = records
        digest = f"sha256:{hashlib.sha256(records).hexdigest()}"
        files = [{"id": number, "name": name, "size": len(records), "digest": digest}]
        text = f"tag: {tag}\nrecords:\n  asset: {name}\n  sha256: {digest[7:]}\n"
    shelf.older[tag] = True
    path = f"site/content/releases/{tag}/package.yaml?ref=main"
    shelf.texts[path] = package or (text if files else f"tag: {tag}\ncycles: []\n")
    row = {
        "id": number,
        "tag_name": tag,
        "name": f"{tag} — its name",
        "body": f"What {tag} was.",
        "draft": False,
        "prerelease": False,
        "assets": files,
        "html_url": f"https://example.org/widget/{tag}",
        "published_at": "2025-03-04T05:06:07Z",
    }
    shelf.hub.releases.insert(0, row)
    return row


@pytest.fixture
def older(hub, shelf, step, tmp_path, monkeypatch):
    """Four of them, newest first as GitHub gives them, and the owner's list of the four. The second
    was published without records."""
    monkeypatch.setattr(publish, "BETWEEN", 0)
    tags = ("v1.0.0", "v1.2.0", "v1.10.0", "v1.11.0")
    rows = [published(shelf, t, None if t == "v1.2.0" else t.encode()) for t in tags]

    def listed():
        asked = ["--policy", str(tmp_path / "policy.toml"), "--write"]
        assert releases.main([*asked, "--list", str(tmp_path / "releases.json")], api=hub.api) == 0

    listed()
    shelf.listed = listed
    return {row["tag_name"]: row for row in rows}


def test_the_older_ones_are_copied_oldest_first_up_to_the_tag(shelf, step, older):
    assert "3 copied" in step("copy", tag="v1.10.0")
    assert [r["tag_name"] for r in shelf.releases] == ["v1.0.0", "v1.2.0", "v1.10.0"]
    for copy in shelf.releases:
        page = older[copy["tag_name"]]
        first, words = copy["body"].split("\n\n", 1)
        assert not copy["draft"] and copy["name"] == page["name"] and words == page["body"]
        assert "2025-03-04" in first and page["html_url"] in first and HEAD in first
        source = f"widget-{copy['tag_name'][1:]}-source.tar.gz"
        assert [a["name"] for a in copy["assets"]] == [source, *(a["name"] for a in page["assets"])]
        assert shelf.assets[copy["assets"][0]["id"]]["data"] == shelf.source
    assert shelf.assets[shelf.releases[0]["assets"][1]["id"]]["data"] == b"v1.0.0"


def test_a_run_that_stopped_is_started_again(shelf, step, older):
    step("copy", tag="v1.2.0")
    first = [dict(row) for row in shelf.releases]
    assert "1 copied" in step("copy", tag="v1.10.0")
    assert shelf.releases[:2] == first and shelf.releases[2]["tag_name"] == "v1.10.0"


def test_a_draft_that_a_stopped_run_left_is_named(shelf, step, older):
    shelf.releases.append({"id": 1, "tag_name": "v1.2.0", "draft": True, "assets": []})
    assert "a draft for `v1.2.0`" in step("copy", refused=True, tag="v1.10.0")
    assert len(shelf.releases) == 1


def test_the_last_one_to_copy_has_to_be_there(shelf, step, older):
    """A mistyped tag would leave some out, and say that all are there."""
    assert "has to have v1.3.0" in step("copy", refused=True, tag="v1.3.0")
    assert shelf.releases == []


def _page(tag, **changed):
    """Change the page, and have the owner list it so."""

    def change(shelf, older):
        older[tag] |= changed
        shelf.listed()

    return change


def _package(tag, text):
    path = f"site/content/releases/{tag}/package.yaml?ref=main"
    return lambda shelf, older: shelf.texts.update({path: text})


def _files(tag, data):
    return lambda shelf, older: shelf.page_files.update({older[tag]["assets"][0]["id"]: data})


NOT_THIS_COPY = {
    "its words aren't the ones the owner listed": (
        lambda shelf, older: older["v1.0.0"].update(body="Get it here."),
        "has changed",
    ),
    "its file isn't the package's": (_files("v1.0.0", b"others"), "isn't the file"),
    "the package names no file, and the page has one": (
        _package("v1.0.0", "x: 1\n"),
        "not no file",
    ),
    "the package names a file, and the page has none": (
        _page("v1.0.0", assets=[]),
        "holds no file",
    ),
    "the package names a file by half": (
        _package("v1.0.0", "records:\n  asset: x.tgz\n"),
        "doesn't name",
    ),
    "the package isn't on main": (lambda shelf, older: shelf.texts.clear(), "404"),
    "the source isn't the commit's": (
        lambda shelf, older: setattr(shelf, "source", archive(ANOTHER["a changed file"])),
        "source archive isn't",
    ),
    "the commit isn't on main": (lambda shelf, older: setattr(shelf, "base", OLD), "isn't on main"),
    "the tag is gone": (lambda shelf, older: shelf.older.pop("v1.0.0"), "404"),
    "a page is a draft": (_page("v1.0.0", draft=True), "no draft"),
    "a page is a trial release": (_page("v1.0.0", prerelease=True), "no draft"),
    "a page isn't a release's": (_page("v1.11.0", tag_name="nightly"), "`nightly`"),
}


@pytest.mark.parametrize("why", NOT_THIS_COPY)
def test_one_that_isnt_what_was_published_isnt_copied(shelf, step, older, why):
    change, said = NOT_THIS_COPY[why]
    change(shelf, older)
    assert said in step("copy", refused=True, tag="v1.10.0")
    assert shelf.releases == []
