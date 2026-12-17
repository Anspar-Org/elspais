"""A commit cannot add a file under a path `.gitignore` ignores.

Ignoring a path never untracks what is already committed, and `git add -f`
admits new files under it without complaint, so an ignore rule alone reads as
enforced while it is not. `.githooks/refuse-ignored-additions` closes that gap
for the pre-commit hook: it refuses a staged addition (or a rename or copy
into place) of any path the ignore rules match. These tests drive it in a
throwaway repository and never touch this checkout.
"""

import os
import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
_GUARD = _REPO / ".githooks" / "refuse-ignored-additions"
_PRE_COMMIT = _REPO / ".githooks" / "pre-commit"


def _env() -> dict[str, str]:
    """This environment without git's hook-time variables, so git stays in the temp repo."""
    drop = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}
    return {k: v for k, v in os.environ.items() if k not in drop}


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_env(),
        check=True,
    )


def _guard(cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(_GUARD)],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=_env(),
        timeout=60,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository ignoring everything under `scratch/` but `scratch/keep.md`, with one commit."""
    root = tmp_path / "repo"
    root.mkdir()
    hooks = tmp_path / "no-hooks"
    hooks.mkdir()
    _git(root, "init", "-q", "-b", "work")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "core.hooksPath", str(hooks))
    (root / ".gitignore").write_text("scratch/*\n!scratch/keep.md\n*.log\n")
    (root / "README.md").write_text("readme\n")
    _git(root, "add", ".gitignore", "README.md")
    _git(root, "commit", "-q", "-m", "initial")
    return root


def _write(repo: Path, rel: str, text: str = "x\n") -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class TestRefusesIgnoredAdditions:
    def test_force_added_file_under_ignored_directory_is_refused(self, repo: Path) -> None:
        _write(repo, "scratch/plans/design.md")
        _git(repo, "add", "-f", "scratch/plans/design.md")

        result = _guard(repo)

        assert result.returncode == 1
        assert "scratch/plans/design.md" in result.stdout + result.stderr

    def test_force_added_file_matching_ignored_glob_is_refused(self, repo: Path) -> None:
        _write(repo, "build/run.log")
        _git(repo, "add", "-f", "build/run.log")

        result = _guard(repo)

        assert result.returncode == 1
        assert "build/run.log" in result.stdout + result.stderr

    def test_every_refused_path_is_named(self, repo: Path) -> None:
        _write(repo, "scratch/a.md")
        _write(repo, "scratch/b.md")
        _write(repo, "src/ok.py")
        _git(repo, "add", "-f", "scratch/a.md", "scratch/b.md", "src/ok.py")

        result = _guard(repo)

        out = result.stdout + result.stderr
        assert result.returncode == 1
        assert "scratch/a.md" in out
        assert "scratch/b.md" in out
        assert "src/ok.py" not in out

    def test_rename_into_ignored_path_is_refused(self, repo: Path) -> None:
        _write(repo, "notes.md", "a body long enough to be detected as a rename\n" * 5)
        _git(repo, "add", "notes.md")
        _git(repo, "commit", "-q", "-m", "notes")
        (repo / "scratch").mkdir()
        _git(repo, "mv", "-f", "notes.md", "scratch/notes.md")

        result = _guard(repo)

        assert result.returncode == 1
        assert "scratch/notes.md" in result.stdout + result.stderr


class TestAllowsEverythingElse:
    def test_nothing_staged_passes(self, repo: Path) -> None:
        assert _guard(repo).returncode == 0

    def test_added_file_outside_ignored_paths_passes(self, repo: Path) -> None:
        _write(repo, "src/module.py")
        _git(repo, "add", "src/module.py")

        assert _guard(repo).returncode == 0

    def test_added_file_re_included_by_negation_passes(self, repo: Path) -> None:
        _write(repo, "scratch/keep.md")
        _git(repo, "add", "-f", "scratch/keep.md")

        assert _guard(repo).returncode == 0

    def test_editing_a_file_already_tracked_under_ignored_path_passes(self, repo: Path) -> None:
        # A file committed before its path was ignored is not a new arrival;
        # its disposition is a separate decision, not this guard's.
        _write(repo, "scratch/legacy.md")
        _git(repo, "add", "-f", "scratch/legacy.md")
        _git(repo, "commit", "-q", "-m", "legacy")
        _write(repo, "scratch/legacy.md", "edited\n")
        _git(repo, "add", "-u")

        assert _guard(repo).returncode == 0

    def test_deleting_a_file_under_ignored_path_passes(self, repo: Path) -> None:
        _write(repo, "scratch/legacy.md")
        _git(repo, "add", "-f", "scratch/legacy.md")
        _git(repo, "commit", "-q", "-m", "legacy")
        _git(repo, "rm", "-q", "--cached", "scratch/legacy.md")

        assert _guard(repo).returncode == 0


class TestFailsClosed:
    def test_outside_a_repository_is_an_error_not_a_pass(self, tmp_path: Path) -> None:
        bare_dir = tmp_path / "not-a-repo"
        bare_dir.mkdir()
        env = _env()
        env["GIT_CEILING_DIRECTORIES"] = str(tmp_path)

        result = subprocess.run(
            ["bash", str(_GUARD)],
            cwd=bare_dir,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )

        assert result.returncode not in (0, 1)

    def test_unreadable_index_is_an_error_not_a_pass(self, repo: Path) -> None:
        _write(repo, "scratch/a.md")
        _git(repo, "add", "-f", "scratch/a.md")
        (repo / ".git" / "index").write_bytes(b"not an index")

        result = _guard(repo)

        assert result.returncode not in (0, 1)


def test_pre_commit_hook_runs_the_guard() -> None:
    assert "refuse-ignored-additions" in _PRE_COMMIT.read_text()
