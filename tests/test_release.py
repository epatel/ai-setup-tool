import importlib.util
from pathlib import Path

from conftest import commit, git

spec = importlib.util.spec_from_file_location("release", Path(__file__).parent.parent / "dev" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def test_notes_list_the_commits_since_the_last_release(tmp_path):
    repo = tmp_path / "repo"
    commit(repo, {"a": "1"})
    git(repo, "commit", "-q", "--allow-empty", "-m", "Release v0.1.0")
    git(repo, "tag", "-a", "v0.1.0", "-m", "ast 0.1.0")
    commit(repo, {"a": "2"})
    git(repo, "commit", "-q", "--amend", "-m", "Fix the lock")
    git(repo, "checkout", "-q", "-b", "side")
    git(repo, "commit", "-q", "--allow-empty", "-m", "Add a feature")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "Merge branch 'side'", "side")

    text = release.notes(repo)
    assert text.startswith("## Changes since v0.1.0\n\n")
    assert "- Add a feature (" in text and "- Fix the lock (" in text
    assert "Merge" not in text and "Release v0.1.0" not in text


def test_notes_are_empty_with_nothing_new(tmp_path):
    repo = tmp_path / "repo"
    commit(repo, {"a": "1"})
    git(repo, "tag", "-a", "v0.1.0", "-m", "ast 0.1.0")
    assert release.notes(repo) == ""
