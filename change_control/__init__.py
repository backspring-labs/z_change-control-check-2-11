"""One required check on a pull request: may this change go into main?

It reads everything from GitHub, runs nothing of the change it judges, and passes only what the
policy allows. Its code, its policy and its key are in a repository only the owner can write to.
"""

#: The check's name on a commit. Main requires it from this check's own App and no other source.
NAME = "change control"
