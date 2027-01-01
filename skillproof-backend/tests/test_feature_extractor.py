"""Tests for services/feature_extractor.py

Covers:
- _commit_features: all-time counting (total_commits_365d = all fetched)
- _commit_features: 90d filter correctly separates recent from old
- _commit_features: message quality features (body, conventional)
- _commit_features: edge cases (empty list, None dates, naive datetimes)
- extract_all_features: returns all 28 feature keys
- extract_all_features: all values are floats
- extract_all_features: gracefully handles empty github_data
"""
import pytest
from datetime import datetime, timedelta, timezone
from services.feature_extractor import FeatureExtractor
from ml.feature_schema import FEATURE_NAMES


@pytest.fixture
def extractor():
    return FeatureExtractor()


def _now():
    return datetime.now(timezone.utc)


def _commit(days_ago: float, message: str = "feat: do something") -> dict:
    return {
        "date": _now() - timedelta(days=days_ago),
        "message": message,
        "repo": "test-repo",
        "sha": "abc123",
        "additions": 10,
        "deletions": 2,
        "files": [],
        "files_changed": 0,
    }


def _naive_commit(days_ago: float) -> dict:
    """Commit with a timezone-naive datetime (edge case)."""
    return {
        "date": datetime.utcnow() - timedelta(days=days_ago),
        "message": "fix: naive datetime",
        "repo": "test-repo",
        "sha": "def456",
        "additions": 1,
        "deletions": 0,
        "files": [],
        "files_changed": 0,
    }


def _empty_github_data() -> dict:
    return {
        "commits": [],
        "pull_requests": [],
        "code_reviews": [],
        "repos": [],
        "heatmap": {},
    }


# ---------------------------------------------------------------------------
# All-time commit counting
# ---------------------------------------------------------------------------

class TestAllTimeCommitCounting:
    def test_commits_beyond_365_days_are_counted(self, extractor):
        """total_commits_365d now holds all-time count — old commits must be included."""
        commits = [
            _commit(800),  # ~2.2 years ago
            _commit(600),
            _commit(400),
            _commit(100),
            _commit(10),
        ]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["total_commits_365d"] == 5.0

    def test_all_time_commits_equals_total_fetched(self, extractor):
        commits = [_commit(d) for d in [5, 30, 180, 400, 800, 1200]]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["total_commits_365d"] == 6.0


# ---------------------------------------------------------------------------
# 90-day filter
# ---------------------------------------------------------------------------

class TestNinetyDayFilter:
    def test_recent_commits_counted_in_90d(self, extractor):
        commits = [_commit(10), _commit(50), _commit(89)]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["total_commits_90d"] == 3.0

    def test_old_commits_excluded_from_90d(self, extractor):
        commits = [_commit(91), _commit(200), _commit(365)]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["total_commits_90d"] == 0.0

    def test_mixed_commits_correctly_split(self, extractor):
        commits = [_commit(10), _commit(50), _commit(91), _commit(200)]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["total_commits_90d"] == 2.0
        assert feats["total_commits_365d"] == 4.0  # all-time

    def test_boundary_exactly_90_days(self, extractor):
        """A commit 89 days ago is within the 90-day cutoff window."""
        commits = [_commit(89)]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["total_commits_90d"] == 1.0


# ---------------------------------------------------------------------------
# Message quality features
# ---------------------------------------------------------------------------

class TestMessageQualityFeatures:
    def test_conventional_format_detected(self, extractor):
        commits = [
            _commit(10, "feat: add login page"),
            _commit(20, "fix(auth): correct token expiry"),
            _commit(30, "random commit message"),  # not conventional
        ]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert abs(feats["pct_commits_conventional_format"] - 2/3) < 0.01

    def test_body_detection_requires_newline(self, extractor):
        commits = [
            _commit(10, "feat: with body\n\nThis explains the change"),
            _commit(20, "fix: no body here"),
        ]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["pct_commits_with_body"] == 0.5

    def test_avg_message_length_computed_correctly(self, extractor):
        commits = [
            _commit(10, "ab"),    # len 2
            _commit(20, "abcd"),  # len 4
        ]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["avg_commit_message_length"] == 3.0

    def test_all_conventional_gives_1_0(self, extractor):
        commits = [
            _commit(5, "feat: a"),
            _commit(10, "fix: b"),
            _commit(15, "docs: c"),
        ]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["pct_commits_conventional_format"] == 1.0


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:
    def test_empty_commits_returns_zero_features(self, extractor):
        feats = extractor.extract_all_features(_empty_github_data())
        assert feats["total_commits_365d"] == 0.0
        assert feats["total_commits_90d"] == 0.0
        assert feats["avg_commit_message_length"] == 0.0

    def test_none_date_commit_is_skipped(self, extractor):
        commits = [
            {"date": None, "message": "feat: null date", "repo": "r",
             "sha": "x", "additions": 0, "deletions": 0,
             "files": [], "files_changed": 0},
            _commit(10),
        ]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        # None date is skipped — only 1 commit counted for active days
        assert feats["active_days_365d"] == 1.0

    def test_naive_datetime_handled(self, extractor):
        commits = [_naive_commit(5), _naive_commit(50)]
        data = {**_empty_github_data(), "commits": commits}
        feats = extractor.extract_all_features(data)
        assert feats["total_commits_365d"] == 2.0

    def test_missing_date_key_skipped(self, extractor):
        commits = [
            {"message": "no date key", "repo": "r", "sha": "y",
             "additions": 0, "deletions": 0,
             "files": [], "files_changed": 0},
            _commit(10),
        ]
        data = {**_empty_github_data(), "commits": commits}
        # Should not raise
        feats = extractor.extract_all_features(data)
        assert feats["total_commits_90d"] == 1.0


# ---------------------------------------------------------------------------
# Full feature vector completeness
# ---------------------------------------------------------------------------

class TestFeatureVectorCompleteness:
    def test_extract_all_features_returns_all_28_keys(self, extractor):
        feats = extractor.extract_all_features(_empty_github_data())
        for name in FEATURE_NAMES:
            assert name in feats, f"Missing feature: {name}"

    def test_all_feature_values_are_floats(self, extractor):
        feats = extractor.extract_all_features(_empty_github_data())
        for name, val in feats.items():
            assert isinstance(val, float), f"{name} is {type(val)}, expected float"

    def test_feature_count_matches_schema(self, extractor):
        feats = extractor.extract_all_features(_empty_github_data())
        assert len(feats) == len(FEATURE_NAMES)

    def test_avg_commits_per_active_day_no_division_by_zero(self, extractor):
        """When there are no active days, avg should be 0 not ZeroDivisionError."""
        feats = extractor.extract_all_features(_empty_github_data())
        assert feats["avg_commits_per_active_day"] == 0.0
