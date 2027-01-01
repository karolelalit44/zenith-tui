import subprocess

import pytest

from server.workspace.git import GitOps


def _has_git() -> bool:
    try:
        result = subprocess.run(["git", "--version"], capture_output=True, timeout=5)
        return result.returncode == 0
    except Exception:
        return False


HAS_GIT = _has_git()


class TestGitOps:
    def test_not_git_repo(self, temp_dir):
        git = GitOps(str(temp_dir))
        assert git.find_git_root() is None
        assert git.is_git_repo() is False
        assert git.diff_path("missing.txt") == ""

    @pytest.mark.skipif(not HAS_GIT, reason="git not available")
    def test_git_repo_detection(self, temp_dir):
        subprocess.run(["git", "init"], cwd=str(temp_dir), capture_output=True)
        git = GitOps(str(temp_dir))
        assert git.is_git_repo() is True
        root = git.find_git_root()
        assert root is not None
        assert (root / ".git").exists()


