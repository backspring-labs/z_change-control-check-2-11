# Change control

Decides which changes may go into the main branch of one guarded repository, compares its Releases
page with a list, and publishes its official releases. **Only the owner can write here,** so nothing
that is judged can change what judges it.

- **The check, `change control`,** reads a pull request from GitHub and posts one result: it may go
  in, or every reason why not. It takes nothing from the pull request but its number.
- **The comparison** opens an issue here when a release page appears, changes or goes in the guarded
  repository. Anyone who can push a branch there can also write such a page, and GitHub has no
  setting that separates the two.
- **`publish`** makes an official release in a third repository, from a tagged commit that is on main
  and passed its checks. When that repository is new, it also copies the releases published until then.
- **`merge`** merges routine changes under the owner's grant. It is off until `policy.toml` holds one.

It is standard-library Python. What holds a key runs no code but its own.

| folder | what is in it |
|---|---|
| `change_control/` | The check (`rules.py` holds the rules), the comparison, `publish` and `merge` |
| `policy.toml`, `releases.json` | Who may do what, and the release pages the owner knows of |
| `.github/workflows/` | What runs here |
| `guarded/` | The workflows that the guarded repository holds: triggers, and nothing else |
| `official/` | The one workflow of the releases' repository |
| `demonstration/` | Every rule tried for real on scratch repositories |

## The policy

`policy.toml` names accounts by their numeric ids, since a name can be changed or taken over. Each
identity is a lane, an implementer or a reviewer. An implementer has a branch prefix, the paths it may
touch (or those it may not), and who reviews it. `[releases]` names the checks a released commit must
have passed. `tests/hub.py` holds a whole one.

A policy that can't be read blocks every change. So try one before it is committed. This reads a pull
request, says what the check would decide, and posts nothing:

    GITHUB_TOKEN=$(gh auth token) python3 -m change_control show 123 --policy new.toml

A commit to main here judges every open pull request again.

## Set it up

The owner does this once. `demonstration/place.py` does the same to scratch repositories.

1. **Two GitHub Apps, with no webhook.**
   - The check: checks, read and write; contents and pull requests, read. Installed on the guarded
     repository alone.
   - The trigger: actions, read and write. Installed on this repository alone.
2. **This repository:** public, with nobody given access and no other App installed. GitHub offers
   the next step's rule to public repositories only, on the free plan. Under Actions, a workflow's
   token gets read access and can't approve.
3. **An environment named `judge`** that admits the branch `main` alone. It holds the secret
   `CHECK_KEY`, the check App's private key. The repository's variables are `CHECK_CLIENT_ID` and
   `GUARDED`, the guarded repository's name with no owner.
4. **`policy.toml`,** and `releases.json` by `python3 -m change_control.releases --write`.
5. **The guarded repository:** `change-control.yml` and `change-control-review.yml` of `guarded/` on its
   main, the variables `CHANGE_CONTROL_REPOSITORY` (this one's name with no owner) and
   `CHANGE_CONTROL_CLIENT_ID`, and the secret `CHANGE_CONTROL_KEY`, both of the trigger App.
   Then, under Actions, a policy that lets `change-control.yml` start on `pull_request_target`,
   `workflow_run` and `workflow_dispatch`. GitHub blocks the first in a public repository by default,
   and then no pull request starts the check: nothing merges, and nothing says why.
6. **When its results have been read for a while,** main's protection there: `change control`
   required from the check's App, administrators held to the rules, and merges restricted to the
   accounts that may. Then a ruleset for tags: nobody but the owner creates, moves or deletes one.
7. **The releases' repository:** public, with nobody given access and no App installed. It holds the
   workflow of `official/` and the variable `CHECK`, this repository's full name. Immutable releases
   are on, and a ruleset lets nobody move or delete a tag. **Try nothing in it.** GitHub never lets
   the tag of a published release be used again, in a new repository of the same name either.
8. **The releases published until now,** once the daily comparison here has run by itself:
   - in the releases' repository, start `publish` with the step `copy` and the newest one's tag. It
     compares each with its commit and its package, and copies the oldest first. If it stops, start it
     again: it goes on with those that are missing;
   - then lead each page of the guarded repository to its copy, and list the pages as they are now.
     Commit the list at once, since the comparison reports every page that isn't as it says:

         GITHUB_TOKEN=$(gh auth token) python3 -m change_control.releases --lead OWNER/RELEASES --write

GitHub can also sign a workflow in as an App with no stored key. That was a public preview in December
2026, so the keys are stored. When it is final, it can take the place of both.

## Let a program merge routine changes

With no grant, the owner merges every change of an implementer. The owner can name the paths where a
reviewer's approval is enough, and a program then merges those changes. It takes one only when the
check's own rules pass it at that moment, the grant covers all of its paths, and every required check
passed on its last commit. Each merged commit says who wrote it, who approved it, how the checks
ended and which policy allowed it.

1. **A third GitHub App:** checks and pull requests, read; contents, read and write. Installed on the
   guarded repository alone.
2. **An environment here named `merge`** that admits the branch `main` alone, with the secret
   `MERGE_KEY`. Its client id is this repository's variable `MERGE_CLIENT_ID`.
3. **In the guarded repository,** the workflow `change-control-merge.yml` of `guarded/`, and a label
   named `merge`. Putting the label on asks for the merge, and decides nothing.
4. **The grant, last:** this in `policy.toml`, and the App on the list of those that may update main.

       [grant]
       routine = ["docs/**", "src/**"]

**Taking the `[grant]` out ends it at once.** A change to a protected path still needs the owner, and so
does one that the owner asked for changes on. The App's key can push to a branch other than main,
since GitHub gives that with the permission to merge. The program has no way to ask for it.

## Publish a release

1. Tag the commit in the guarded repository, and push the tag.
2. In the releases' repository, start `publish` with the step `draft` and the tag. It refuses a commit
   that isn't on main or didn't pass its checks, and makes a draft with the notes and the source.
3. Add the release's records to the draft. Their name and sha256 are in the release's package, which
   has to be on the guarded repository's main by now. A release without records says so there
   (`records:`, then `none: <why>`), and nothing is added.
4. Start `publish` again with the step `finish`. It compares every file, and publishes only what
   matches. After that nobody can change a file or the tag.

## A release page is reported

The issue names the page. If it isn't yours, take it down there. If it is, run
`python3 -m change_control.releases --write` and commit the list. The issue stays open until you close
it, and comes back while the page differs.

GitHub stops a schedule after 60 days with no commit here. `publish` then refuses and says so. Turn
the workflow `releases` on again, and start it once.

## Tests

    python3 -m pytest tests
