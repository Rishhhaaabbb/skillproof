"""Tests for services/tpr_scorer.py

Covers:
- All 5 sub-dimension scorers with boundary values
- Overall score tiers: strong >= 65, developing 35-64, early stage < 35
- Score clamped to [0, 100]
- Confidence level thresholds
- generate_flags: green flag conditions
- generate_flags: red flag conditions
- Breakdown dict structure
"""
import pytest
from services.tpr_scorer import TPRScorer

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def scorer():
    return TPRScorer()


def _empty_features():
    """All features at zero — worst case."""
    return {f: 0.0 for f in [
        "total_commits_90d", "total_commits_365d", "active_days_90d",
        "active_days_365d", "avg_commits_per_active_day",
        "avg_commit_message_length", "pct_commits_with_body",
        "pct_commits_conventional_format",
        "total_prs_90d", "total_prs_365d", "pr_merge_rate",
        "avg_pr_size_lines", "avg_pr_review_comments",
        "total_reviews_given_90d", "total_reviews_given_365d",
        "pct_reviews_requesting_changes", "review_to_pr_ratio",
        "distinct_languages_count", "avg_repo_stars",
        "pct_repos_with_readme", "pct_repos_with_topics", "has_pinned_repos",
        "longest_commit_streak_days", "weeks_with_activity_52w",
        "pct_weeks_active_52w",
        "total_issues_opened_365d", "total_issues_closed_365d", "issue_close_rate",
    ]}


def _strong_features():
    """Synthetic features representing a genuinely strong developer."""
    f = _empty_features()
    f.update({
        "total_commits_365d": 220,
        "total_commits_90d": 45,
        "active_days_365d": 120,
        "active_days_90d": 30,
        "avg_commits_per_active_day": 1.8,
        "avg_commit_message_length": 55,
        "pct_commits_with_body": 0.45,
        "pct_commits_conventional_format": 0.5,
        "total_prs_365d": 18,
        "total_prs_90d": 5,
        "pr_merge_rate": 0.85,
        "avg_pr_size_lines": 220,
        "avg_pr_review_comments": 2.5,
        "total_reviews_given_365d": 15,
        "total_reviews_given_90d": 15,
        "review_to_pr_ratio": 0.8,
        "distinct_languages_count": 5,
        "pct_repos_with_readme": 0.9,
        "pct_repos_with_topics": 0.7,
        "weeks_with_activity_52w": 38,
        "pct_weeks_active_52w": 0.73,
        "longest_commit_streak_days": 98,
    })
    return f


def _mid_features():
    """Synthetic features representing a mid-tier developer."""
    f = _empty_features()
    f.update({
        "total_commits_365d": 70,
        "total_commits_90d": 12,
        "active_days_365d": 45,
        "active_days_90d": 10,
        "avg_commits_per_active_day": 1.5,
        "avg_commit_message_length": 28,
        "pct_commits_with_body": 0.15,
        "pct_commits_conventional_format": 0.1,
        "total_prs_365d": 2,
        "pr_merge_rate": 0.5,
        "avg_pr_size_lines": 60,
        "distinct_languages_count": 2,
        "pct_repos_with_readme": 0.4,
        "pct_repos_with_topics": 0.2,
        "weeks_with_activity_52w": 14,
        "pct_weeks_active_52w": 0.27,
        "longest_commit_streak_days": 21,
    })
    return f


def _weak_features():
    """Synthetic features representing a beginner developer."""
    f = _empty_features()
    f.update({
        "total_commits_365d": 5,
        "total_commits_90d": 1,
        "avg_commit_message_length": 8,
        "distinct_languages_count": 1,
        "weeks_with_activity_52w": 3,
        "pct_weeks_active_52w": 0.06,
    })
    return f


# ---------------------------------------------------------------------------
# Tier classification tests
# ---------------------------------------------------------------------------

class TestTierClassification:
    def test_strong_features_score_at_least_65(self, scorer):
        tpr, _, _ = scorer.score(_strong_features())
        assert tpr >= 65, f"Expected strong >= 65, got {tpr}"

    def test_mid_features_score_between_35_and_64(self, scorer):
        tpr, _, _ = scorer.score(_mid_features())
        assert 35 <= tpr <= 64, f"Expected mid 35-64, got {tpr}"

    def test_weak_features_score_below_35(self, scorer):
        tpr, _, _ = scorer.score(_weak_features())
        assert tpr < 35, f"Expected weak < 35, got {tpr}"

    def test_all_zero_features_score_zero(self, scorer):
        tpr, _, _ = scorer.score(_empty_features())
        assert tpr == 0.0

    def test_score_clamped_to_100(self, scorer):
        """Artificially perfect features must not exceed 100."""
        f = _empty_features()
        f.update({
            "total_commits_365d": 9999,
            "total_commits_90d": 9999,
            "avg_commits_per_active_day": 99,
            "avg_commit_message_length": 999,
            "pct_commits_with_body": 1.0,
            "pct_commits_conventional_format": 1.0,
            "total_prs_365d": 999,
            "pr_merge_rate": 1.0,
            "avg_pr_size_lines": 300,
            "avg_pr_review_comments": 10,
            "total_reviews_given_365d": 999,
            "review_to_pr_ratio": 2.0,
            "distinct_languages_count": 99,
            "pct_repos_with_readme": 1.0,
            "pct_repos_with_topics": 1.0,
            "weeks_with_activity_52w": 52,
            "pct_weeks_active_52w": 1.0,
            "longest_commit_streak_days": 999,
        })
        tpr, _, _ = scorer.score(f)
        assert tpr <= 100.0

    def test_score_never_negative(self, scorer):
        tpr, _, _ = scorer.score(_empty_features())
        assert tpr >= 0.0


# ---------------------------------------------------------------------------
# Confidence level tests
# ---------------------------------------------------------------------------

class TestConfidenceLevel:
    def test_high_confidence_with_50_plus_data_points(self, scorer):
        f = _empty_features()
        f["total_commits_365d"] = 50.0
        _, conf, _ = scorer.score(f)
        assert conf == "high"

    def test_medium_confidence_between_15_and_49(self, scorer):
        f = _empty_features()
        f["total_commits_365d"] = 20.0
        _, conf, _ = scorer.score(f)
        assert conf == "medium"

    def test_low_confidence_below_15(self, scorer):
        f = _empty_features()
        f["total_commits_365d"] = 5.0
        _, conf, _ = scorer.score(f)
        assert conf == "low"

    def test_confidence_uses_commits_plus_prs_plus_reviews(self, scorer):
        f = _empty_features()
        # 20 commits + 20 prs + 20 reviews = 60 total → high
        f["total_commits_365d"] = 20.0
        f["total_prs_365d"] = 20.0
        f["total_reviews_given_365d"] = 20.0
        _, conf, _ = scorer.score(f)
        assert conf == "high"


# ---------------------------------------------------------------------------
# Breakdown structure tests
# ---------------------------------------------------------------------------

class TestBreakdownStructure:
    def test_breakdown_has_all_five_dimensions(self, scorer):
        _, _, bd = scorer.score(_strong_features())
        for dim in ("commit_quality", "pr_collaboration", "code_review",
                    "consistency", "repo_depth"):
            assert dim in bd, f"Missing dimension: {dim}"

    def test_breakdown_dim_has_raw_weight_weighted(self, scorer):
        _, _, bd = scorer.score(_strong_features())
        for dim in ("commit_quality", "consistency"):
            assert "raw_score" in bd[dim]
            assert "weight" in bd[dim]
            assert "weighted" in bd[dim]

    def test_weighted_equals_raw_times_weight(self, scorer):
        _, _, bd = scorer.score(_strong_features())
        for dim in ("commit_quality", "pr_collaboration", "code_review",
                    "consistency", "repo_depth"):
            expected = round(bd[dim]["raw_score"] * bd[dim]["weight"], 2)
            # Allow tolerance of 0.03 — rounding order (round intermediate vs
            # round product) can cause up to ~0.02 difference
            assert abs(bd[dim]["weighted"] - expected) < 0.03

    def test_breakdown_contains_data_points(self, scorer):
        _, _, bd = scorer.score(_strong_features())
        assert "data_points" in bd


# ---------------------------------------------------------------------------
# Sub-dimension scorer boundary tests
# ---------------------------------------------------------------------------

class TestCommitQualityScorer:
    def test_200_plus_commits_gives_max_volume_points(self, scorer):
        f = _empty_features()
        f["total_commits_365d"] = 200.0
        score = scorer._score_commit_quality(f)
        assert score >= 40  # max volume band

    def test_zero_commits_gives_zero_volume(self, scorer):
        f = _empty_features()
        score = scorer._score_commit_quality(f)
        assert score == 0.0

    def test_conventional_commits_add_points(self, scorer):
        base = _empty_features()
        base["total_commits_365d"] = 50.0
        with_conventional = dict(base)
        with_conventional["pct_commits_conventional_format"] = 0.8
        s_base = scorer._score_commit_quality(base)
        s_conv = scorer._score_commit_quality(with_conventional)
        assert s_conv > s_base

    def test_long_messages_add_points(self, scorer):
        f = _empty_features()
        f["avg_commit_message_length"] = 60.0
        with_short = _empty_features()
        with_short["avg_commit_message_length"] = 5.0
        assert scorer._score_commit_quality(f) > scorer._score_commit_quality(with_short)


class TestConsistencyScorer:
    def test_40_plus_weeks_gives_50_base_points(self, scorer):
        f = _empty_features()
        f["weeks_with_activity_52w"] = 40.0
        f["pct_weeks_active_52w"] = 0.77
        score = scorer._score_consistency(f)
        assert score >= 50

    def test_zero_weeks_gives_zero(self, scorer):
        assert scorer._score_consistency(_empty_features()) == 0.0

    def test_long_streak_adds_points(self, scorer):
        base = _empty_features()
        base["weeks_with_activity_52w"] = 20.0
        streaky = dict(base)
        streaky["longest_commit_streak_days"] = 90.0
        assert scorer._score_consistency(streaky) > scorer._score_consistency(base)


class TestRepоDepthScorer:
    def test_five_languages_gives_40_points(self, scorer):
        f = _empty_features()
        f["distinct_languages_count"] = 5.0
        assert scorer._score_repo_depth(f) >= 40

    def test_one_language_gives_10_points(self, scorer):
        f = _empty_features()
        f["distinct_languages_count"] = 1.0
        assert scorer._score_repo_depth(f) == 10.0

    def test_readme_and_topics_add_points(self, scorer):
        f = _empty_features()
        f["pct_repos_with_readme"] = 1.0
        f["pct_repos_with_topics"] = 1.0
        score = scorer._score_repo_depth(f)
        assert score == 60.0  # 0 langs + 30 readme + 30 topics

    def test_stars_do_not_contribute(self, scorer):
        """Stars were removed from repo_depth — high stars must not change score."""
        f = _empty_features()
        f["distinct_languages_count"] = 3.0
        f_with_stars = dict(f)
        f_with_stars["avg_repo_stars"] = 1000.0
        assert scorer._score_repo_depth(f) == scorer._score_repo_depth(f_with_stars)


class TestPRCollaborationScorer:
    def test_20_plus_prs_gives_40_base_points(self, scorer):
        f = _empty_features()
        f["total_prs_365d"] = 20.0
        assert scorer._score_pr_collaboration(f) >= 40

    def test_high_merge_rate_adds_30_points(self, scorer):
        f = _empty_features()
        f["pr_merge_rate"] = 1.0
        score = scorer._score_pr_collaboration(f)
        assert score >= 30

    def test_zero_prs_zero_score(self, scorer):
        assert scorer._score_pr_collaboration(_empty_features()) == 0.0


class TestCodeReviewScorer:
    def test_30_plus_reviews_gives_60_base_points(self, scorer):
        f = _empty_features()
        f["total_reviews_given_365d"] = 30.0
        assert scorer._score_code_review(f) >= 60

    def test_ratio_gte_1_adds_40_points(self, scorer):
        f = _empty_features()
        f["review_to_pr_ratio"] = 1.0
        assert scorer._score_code_review(f) >= 40

    def test_zero_reviews_zero_score(self, scorer):
        assert scorer._score_code_review(_empty_features()) == 0.0


# ---------------------------------------------------------------------------
# generate_flags tests
# ---------------------------------------------------------------------------

class TestGenerateFlags:
    def test_green_flag_conventional_commits(self, scorer):
        f = _empty_features()
        f["pct_commits_conventional_format"] = 0.4  # > 0.3 threshold
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Uses Conventional Commits format" in flags["green_flags"]

    def test_green_flag_not_raised_below_threshold(self, scorer):
        f = _empty_features()
        f["pct_commits_conventional_format"] = 0.2  # <= 0.3
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Uses Conventional Commits format" not in flags["green_flags"]

    def test_green_flag_consistent_contributor(self, scorer):
        f = _empty_features()
        f["weeks_with_activity_52w"] = 35.0  # >= 30 threshold
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Consistent year-round contributor" in flags["green_flags"]

    def test_green_flag_multi_language(self, scorer):
        f = _empty_features()
        f["distinct_languages_count"] = 4.0  # >= 3 threshold
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Multi-language experience" in flags["green_flags"]

    def test_red_flag_low_commits(self, scorer):
        f = _empty_features()
        f["total_commits_365d"] = 5.0  # < 10 threshold
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Very low commit activity in the past year" in flags["red_flags"]

    def test_red_flag_not_raised_when_commits_sufficient(self, scorer):
        f = _empty_features()
        f["total_commits_365d"] = 15.0  # >= 10
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Very low commit activity in the past year" not in flags["red_flags"]

    def test_red_flag_no_pull_requests(self, scorer):
        f = _empty_features()
        # total_prs_365d defaults to 0
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "No pull requests found — limited collaboration evidence" in flags["red_flags"]

    def test_red_flag_short_messages(self, scorer):
        f = _empty_features()
        f["avg_commit_message_length"] = 10.0  # < 15 threshold
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Commit messages lack descriptive text" in flags["red_flags"]

    def test_red_flag_sporadic_contributions(self, scorer):
        f = _empty_features()
        f["weeks_with_activity_52w"] = 5.0  # < 10 threshold
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Sporadic contribution pattern" in flags["red_flags"]

    def test_red_flag_limited_language_diversity(self, scorer):
        f = _empty_features()
        f["distinct_languages_count"] = 1.0  # <= 1 threshold
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert "Limited language diversity" in flags["red_flags"]

    def test_strong_developer_has_no_red_flags(self, scorer):
        f = _strong_features()
        _, _, bd = scorer.score(f)
        flags = scorer.generate_flags(f, bd)
        assert len(flags["red_flags"]) == 0

    def test_flags_dict_has_both_keys(self, scorer):
        _, _, bd = scorer.score(_empty_features())
        flags = scorer.generate_flags(_empty_features(), bd)
        assert "green_flags" in flags
        assert "red_flags" in flags
