# The demonstration

Every rule of the check, and every setting around it, tried for real on scratch repositories before
the real one changes. Each case is done as the identity it names, and GitHub's own answer is kept.

It makes four public repositories: one that is guarded, the check's, the releases', and a fork. Seven
test Apps stand for the identities. The owner's account does what the owner does.

## Run it

Use a machine where `gh` and `git` are signed in as the owner.

1. `python3 -m demonstration place` makes the repositories and puts in their content.
2. `python3 -m demonstration page --at ADDRESS:PORT` serves a page with one button for each test App.
   **The owner** presses it, then installs the App on the repositories it names. GitHub lets nobody
   else make an App. Then `place` again: it adds the keys and the settings.
3. `python3 -m demonstration run --in FOLDER` runs the cases. The cases on the
   releases wait for a comparison that GitHub starts by itself, which can take most of a day. The
   others take under an hour. Name a case to run only that one.
4. **The owner** takes the guarded repository off the vendor's test App, and
   `python3 -m demonstration run --in FOLDER left_out` runs the last case.
5. **Somebody who didn't build the program that merges routine changes** runs
   `python3 -m demonstration run --in FOLDER the_merge_program`, after the others. It shows the
   program off, then gives it a grant, and takes that away again. About twenty minutes.
6. `python3 -m demonstration record --in FOLDER` writes the record.

Keep the four repositories until the last run. GitHub never lets the tag of a published release be
used again, so a releases' repository made anew under the same name can't take the old page's copy.

The keys of the test Apps are in `~/.config/change-control-demonstration`, readable by that account
alone. When it is over, the owner deletes the seven Apps, and their keys are worth nothing.
