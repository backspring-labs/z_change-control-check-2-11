"""A policy that doesn't say what it means is refused, so a slip in it never opens main."""

import pytest
from hub import DEV, LANE, OWNER, POLICY, REVIEWER

from change_control.policy import PolicyError, matches, parse


def with_(old: str, new: str) -> str:
    assert old in POLICY, old
    return POLICY.replace(old, new, 1)


DEV_LINES = f"reviewers = [{REVIEWER}]\n[[identity]]\nid = 21"
WRONG = {
    "a key it doesn't know": (
        with_("schema = 1", "schema = 1\nnote = 'x'"),
        "doesn't know ['note']",
    ),
    "an identity's key it doesn't know": (
        with_('role = "lane"', 'role = "lane"\nreviewers = [30]'),
        "doesn't know ['reviewers']",
    ),
    "a repository's key it doesn't know": (
        with_('base = "main"', 'base = "main"\nbranch = "x"'),
        "repository: this check doesn't know ['branch']",
    ),
    "an owner's key it doesn't know": (
        with_(f"[owner]\nid = {OWNER}", f"[owner]\nid = {OWNER}\nname = 'x'"),
        "owner: this check doesn't know ['name']",
    ),
    "a releases key it doesn't know": (
        with_("[releases]\n", "[releases]\nmake_latest = 'x'\n"),
        "releases: this check doesn't know ['make_latest']",
    ),
    "a grant that names no path": (f"{POLICY}[grant]\n", "grant has no `routine`"),
    "a grant of nothing": (f"{POLICY}[grant]\nroutine = []\n", "`routine` is empty"),
    "a grant with a key it doesn't know": (
        f"{POLICY}[grant]\nroutine = ['docs/**']\nuntil = 'x'\n",
        "grant: this check doesn't know ['until']",
    ),
    "a grant that isn't a table": (with_("schema = 1", "schema = 1\ngrant = true"), "isn't a dict"),
    "a granted path that matches nothing": (
        f"{POLICY}[grant]\nroutine = ['docs/']\n",
        "matches no path",
    ),
    "no word on releases": (
        with_('[releases]\nchecks = ["tests", "integration"]\n', ""),
        "no `releases`",
    ),
    "a release that needs no check": (with_('["tests", "integration"]', "[]"), "`checks` is empty"),
    "a check that isn't a name": (
        with_('["tests", "integration"]', '["tests", 7]'),
        "isn't a name",
    ),
    "another schema": (with_("schema = 1", "schema = 2"), "schema isn't 1"),
    "no protected paths": (
        with_('protected = ["src/auth/**", "compose*.yml", "scripts/deploy.sh"]', ""),
        "no `protected`",
    ),
    "an empty protected list": (
        with_('["src/auth/**", "compose*.yml", "scripts/deploy.sh"]', "[]"),
        "`protected` is empty",
    ),
    "a directory written with a slash, which matches nothing": (
        with_("src/auth/**", "src/auth/"),
        "matches no path",
    ),
    "a path from the root, which matches nothing": (
        with_("src/auth/**", "/src/auth/**"),
        "matches no path",
    ),
    "a path that climbs": (with_("src/auth/**", "src/../auth/**"), "matches no path"),
    "a pattern that isn't text": (with_('"src/auth/**"', "7"), "matches no path"),
    "no owner": (with_(f"[owner]\nid = {OWNER}", ""), "no `owner`"),
    "an owner that is no account": (
        with_(f"[owner]\nid = {OWNER}", "[owner]\nid = 0"),
        "isn't an account's id",
    ),
    "an id given as a yes": (with_(f"[owner]\nid = {OWNER}", "[owner]\nid = true"), "isn't a int"),
    "the owner named as a lane": (
        with_(f"id = {LANE}\n", f"id = {OWNER}\n"),
        "also named as an identity",
    ),
    "one account named twice": (with_(f"id = {LANE}\n", f"id = {REVIEWER}\n"), "named twice"),
    "a role it doesn't have": (with_('role = "lane"', 'role = "admin"'), "no role 'admin'"),
    "an implementer with no reviewer": (
        with_(DEV_LINES, "[[identity]]\nid = 21"),
        "no `reviewers`",
    ),
    "a reviewer who writes": (
        with_(DEV_LINES, f"reviewers = [{LANE}]\n[[identity]]\nid = 21"),
        "isn't one the policy names",
    ),
    "a reviewer nobody named": (
        with_(DEV_LINES, "reviewers = [32]\n[[identity]]\nid = 21"),
        "isn't one the policy names",
    ),
    "an implementer with no list of paths": (
        with_('forbidden = ["src/core/**"]\n', ""),
        "one list",
    ),
    "an implementer with both lists": (
        with_('forbidden = ["src/core/**"]', 'forbidden = ["src/core/**"]\nallowed = ["docs/**"]'),
        "one list",
    ),
    "an implementer with no branch": (with_('branch = "role/dev/"\n', ""), "no `branch`"),
    "a refresh by nobody the policy names": (
        with_(f'branch = "deps/refresh-"\nauthor = {DEV}', 'branch = "deps/refresh-"\nauthor = 77'),
        "isn't an implementer",
    ),
    "a refresh by a lane": (
        with_(
            f'branch = "deps/refresh-"\nauthor = {DEV}',
            f'branch = "deps/refresh-"\nauthor = {LANE}',
        ),
        "isn't an implementer",
    ),
    "a refresh pushed by an identity": (
        with_("pusher = 40", f"pusher = {LANE}"),
        "the workflow's account",
    ),
}


@pytest.mark.parametrize(("text", "why"), WRONG.values(), ids=WRONG.keys())
def test_it_is_refused_and_says_why(text, why):
    with pytest.raises(PolicyError) as error:
        parse(text)
    assert why in str(error.value)


def test_what_starts_the_check_is_protected_though_the_policy_leaves_it_out():
    assert ".github" not in POLICY
    assert matches(parse(POLICY).protected, ".github/workflows/x.yml", any_case=True)


def test_the_refresh_can_be_left_out():
    assert parse(POLICY.partition("[refresh]")[0]).refresh is None


@pytest.mark.parametrize(
    ("pattern", "path", "covered"),
    [
        ("src/auth/**", "src/auth/a/b.py", True),
        ("src/auth/**", "src/auth", True),
        ("src/auth/**", "src/authority.py", False),
        ("src/auth/**", "other/src/auth/a.py", False),
        ("compose*.yml", "compose.dev.yml", True),
        ("compose*.yml", "compose/x.yml", False),
        ("docs/*.md", "docs/a/b.md", False),
        ("**/conftest.py", "conftest.py", True),
        ("**/conftest.py", "tests/unit/conftest.py", True),
        ("**/conftest.py", "tests/myconftest.py", False),
        ("scripts/deploy.sh", "scripts/deployXsh", False),
        ("scripts/deploy.sh", "scripts/deploy.sh/x", False),
        ("a?c", "a/c", False),
        ("src/**", "src/a\nb", True),
    ],
)
def test_what_a_pattern_covers(pattern, path, covered):
    assert matches([pattern], path, any_case=False) is covered


def test_what_forbids_reads_any_letters_and_what_allows_reads_them_exactly():
    assert matches(["src/auth/**"], "SRC/Auth/x", any_case=True)
    assert not matches(["docs/**"], "Docs/x", any_case=False)
