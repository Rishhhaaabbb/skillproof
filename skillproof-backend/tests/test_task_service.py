"""Tests for services/task_service.py

Covers:
- check_completion: matching commit satisfies task
- check_completion: wrong repo → no match
- check_completion: wrong keyword → no match
- check_completion: file pattern mismatch → no match
- check_completion: fnmatch glob patterns work (*.py, test_*.py, etc.)
- check_completion: None / missing verification_signal → False
- check_completion: multiple commits, only one needs to match
- expire_old_tasks: marks old tasks as expired
- expire_old_tasks: does not expire recent tasks
- generate_task: returns required keys (mocked LLM)
- generate_task: handles LLM failure gracefully
"""
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from services.task_service import TaskService


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_service(llm_data=None, llm_ok=True):
    svc = TaskService.__new__(TaskService)
    mock_result = MagicMock()
    mock_result.success = llm_ok
    mock_result.data = llm_data
    mock_result.error_message = "mock error" if not llm_ok else None
    mock_llm = MagicMock()
    mock_llm.generate_json.return_value = mock_result
    svc.llm = mock_llm
    return svc


def _task(repo="my-repo", keyword="test", file_pattern="test_*.py"):
    t = MagicMock()
    t.verification_signal = {
        "repo": repo,
        "keyword": keyword,
        "file_pattern": file_pattern,
    }
    t.target_repo = repo
    t.status = "assigned"
    t.created_at = datetime.now(timezone.utc) - timedelta(days=5)
    return t


def _commit(repo, message, files):
    return {"repo": repo, "message": message, "files": files}


def _github_data(commits):
    return {"commits": commits}


# ---------------------------------------------------------------------------
# check_completion — matching cases
# ---------------------------------------------------------------------------

class TestCheckCompletionMatches:
    def test_exact_match_returns_true(self):
        svc = _make_service()
        task = _task(repo="my-repo", keyword="test", file_pattern="test_*.py")
        commits = [_commit("my-repo", "test: add unit tests", ["test_login.py"])]
        assert svc.check_completion(task, _github_data(commits)) is True

    def test_keyword_case_insensitive(self):
        svc = _make_service()
        task = _task(repo="my-repo", keyword="test", file_pattern="*.py")
        commits = [_commit("my-repo", "TEST: add coverage", ["main.py"])]
        assert svc.check_completion(task, _github_data(commits)) is True

    def test_file_pattern_wildcard_matches_any_file(self):
        svc = _make_service()
        task = _task(repo="my-repo", keyword="feat", file_pattern="*")
        commits = [_commit("my-repo", "feat: update README", ["anything.md"])]
        assert svc.check_completion(task, _github_data(commits)) is True

    def test_only_one_matching_commit_needed(self):
        """Multiple commits present — only one needs to satisfy both conditions."""
        svc = _make_service()
        task = _task(repo="my-repo", keyword="ci", file_pattern="*.yml")
        commits = [
            _commit("my-repo", "fix: unrelated", ["main.py"]),
            _commit("my-repo", "ci: add pipeline", [".github/workflows/ci.yml"]),
            _commit("my-repo", "docs: update", ["README.md"]),
        ]
        assert svc.check_completion(task, _github_data(commits)) is True

    def test_deeply_nested_file_path_matched_on_basename(self):
        """Matching uses the filename only (last segment), not the full path."""
        svc = _make_service()
        task = _task(repo="my-repo", keyword="test", file_pattern="test_*.py")
        commits = [_commit("my-repo", "test: add tests",
                           ["src/tests/test_utils.py"])]
        assert svc.check_completion(task, _github_data(commits)) is True


# ---------------------------------------------------------------------------
# check_completion — non-matching cases
# ---------------------------------------------------------------------------

class TestCheckCompletionNoMatch:
    def test_wrong_repo_returns_false(self):
        svc = _make_service()
        task = _task(repo="my-repo", keyword="test", file_pattern="*.py")
        commits = [_commit("other-repo", "test: stuff", ["test_a.py"])]
        assert svc.check_completion(task, _github_data(commits)) is False

    def test_missing_keyword_returns_false(self):
        svc = _make_service()
        task = _task(repo="my-repo", keyword="cicd", file_pattern="*.yml")
        commits = [_commit("my-repo", "feat: add pipeline", ["ci.yml"])]
        assert svc.check_completion(task, _github_data(commits)) is False

    def test_file_pattern_mismatch_returns_false(self):
        svc = _make_service()
        task = _task(repo="my-repo", keyword="test", file_pattern="test_*.py")
        commits = [_commit("my-repo", "test: stuff", ["main.js"])]
        assert svc.check_completion(task, _github_data(commits)) is False

    def test_both_conditions_must_be_true(self):
        """Correct keyword but wrong file pattern → False."""
        svc = _make_service()
        task = _task(repo="my-repo", keyword="docs", file_pattern="*.md")
        commits = [_commit("my-repo", "docs: update", ["main.py"])]  # .md not matched
        assert svc.check_completion(task, _github_data(commits)) is False

    def test_empty_commits_returns_false(self):
        svc = _make_service()
        task = _task()
        assert svc.check_completion(task, _github_data([])) is False

    def test_none_verification_signal_returns_false(self):
        svc = _make_service()
        task = MagicMock()
        task.verification_signal = None
        task.target_repo = "my-repo"
        commits = [_commit("my-repo", "test: stuff", ["test_a.py"])]
        assert svc.check_completion(task, _github_data(commits)) is False

    def test_empty_verification_signal_returns_false(self):
        svc = _make_service()
        task = MagicMock()
        task.verification_signal = {}
        task.target_repo = "my-repo"
        assert svc.check_completion(task, _github_data([])) is False


# ---------------------------------------------------------------------------
# fnmatch glob patterns
# ---------------------------------------------------------------------------

class TestFnmatchPatterns:
    def test_double_star_not_needed_single_glob_works(self):
        svc = _make_service()
        task = _task(repo="r", keyword="feat", file_pattern="*.ts")
        commits = [_commit("r", "feat: new component", ["Component.ts"])]
        assert svc.check_completion(task, _github_data(commits)) is True

    def test_exact_filename_pattern(self):
        svc = _make_service()
        task = _task(repo="r", keyword="ci", file_pattern="Dockerfile")
        commits = [_commit("r", "ci: add docker", ["Dockerfile"])]
        assert svc.check_completion(task, _github_data(commits)) is True

    def test_exact_filename_pattern_no_match(self):
        svc = _make_service()
        task = _task(repo="r", keyword="ci", file_pattern="Dockerfile")
        commits = [_commit("r", "ci: add docker", ["Dockerfile.prod"])]
        assert svc.check_completion(task, _github_data(commits)) is False

    def test_question_mark_glob(self):
        svc = _make_service()
        task = _task(repo="r", keyword="test", file_pattern="test_?.py")
        commits = [_commit("r", "test: unit", ["test_a.py"])]
        assert svc.check_completion(task, _github_data(commits)) is True


# ---------------------------------------------------------------------------
# expire_old_tasks
# ---------------------------------------------------------------------------

class TestExpireOldTasks:
    def _db_with_tasks(self, tasks):
        db = MagicMock()
        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = tasks
        db.query.return_value = mock_query
        db.add = MagicMock()
        db.commit = MagicMock()
        return db

    def _old_task(self):
        t = MagicMock()
        t.status = "assigned"
        t.target_role_id = 1
        t.missing_requirement = "CI/CD experience"
        t.created_at = datetime.now(timezone.utc) - timedelta(days=25)
        return t

    def _recent_task(self):
        t = MagicMock()
        t.status = "assigned"
        t.target_role_id = 1
        t.missing_requirement = "Docker"
        t.created_at = datetime.now(timezone.utc) - timedelta(days=5)
        return t

    def test_old_task_marked_expired(self):
        svc = _make_service()
        old = self._old_task()
        db = self._db_with_tasks([old])
        count = svc.expire_old_tasks(db, user_id=1, target_role_id=1)
        assert old.status == "expired"
        assert count == 1
        db.commit.assert_called_once()

    def test_expire_returns_count_of_expired(self):
        svc = _make_service()
        tasks = [self._old_task(), self._old_task()]
        db = self._db_with_tasks(tasks)
        count = svc.expire_old_tasks(db, user_id=1, target_role_id=1)
        assert count == 2

    def test_no_old_tasks_returns_zero(self):
        svc = _make_service()
        db = self._db_with_tasks([])
        count = svc.expire_old_tasks(db, user_id=1, target_role_id=1)
        assert count == 0


# ---------------------------------------------------------------------------
# generate_task
# ---------------------------------------------------------------------------

class TestGenerateTask:
    def test_successful_generation_returns_required_keys(self):
        llm_data = {
            "target_repo": "my-repo",
            "task_description": "Add unit tests to the auth module.",
            "verification_signal": {
                "file_pattern": "test_*.py",
                "keyword": "test",
                "repo": "my-repo",
            },
        }
        svc = _make_service(llm_data=llm_data, llm_ok=True)
        result = svc.generate_task(
            "Unit testing experience",
            [{"name": "my-repo", "description": "main", "language": "Python"}],
        )
        assert "target_repo" in result
        assert "task_description" in result
        assert "verification_signal" in result

    def test_llm_failure_returns_fallback_task(self):
        svc = _make_service(llm_ok=False)
        result = svc.generate_task(
            "Docker experience",
            [{"name": "my-app", "description": "app", "language": "Python"}],
        )
        assert "task_description" in result
        assert "verification_signal" in result

    def test_string_verification_signal_converted_to_dict(self):
        """If LLM returns a string verification_signal, it should be normalised to a dict."""
        llm_data = {
            "target_repo": "my-repo",
            "task_description": "Add CI.",
            "verification_signal": "ci",   # malformed — string instead of dict
        }
        svc = _make_service(llm_data=llm_data, llm_ok=True)
        result = svc.generate_task("CI/CD", [{"name": "my-repo"}])
        assert isinstance(result["verification_signal"], dict)
        assert result["verification_signal"]["keyword"] == "ci"

    def test_no_repos_uses_new_repo_fallback(self):
        svc = _make_service(llm_ok=False)
        result = svc.generate_task("Docker experience", [])
        assert result["target_repo"] == "new-repo"
