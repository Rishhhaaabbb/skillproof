"""Tests for services/jd_analyzer.py

Covers:
- Valid citation passes validation and stays in matched_requirements
- Hallucinated citation (not a real repo/tag) moves to missing_requirements
- hallucination_rate calculated correctly
- 100% hallucination → all matched move to missing
- 0% hallucination → none move
- Empty LLM response falls back gracefully
- readiness_estimate falls back to tpr_score when LLM fails
"""
import pytest
from unittest.mock import MagicMock, patch
from services.jd_analyzer import JDAnalyzer


def _make_analyzer_with_mock(mock_data: dict | None, success: bool = True):
    """Return a JDAnalyzer with LLMGenerator patched to return mock_data."""
    analyzer = JDAnalyzer.__new__(JDAnalyzer)

    mock_result = MagicMock()
    mock_result.success = success
    mock_result.data = mock_data
    mock_result.error_message = "mock error" if not success else None
    mock_result.error_type = "unavailable" if not success else None

    mock_llm = MagicMock()
    mock_llm.generate_json.return_value = mock_result
    analyzer.llm = mock_llm
    return analyzer


def _analysis_ctx(tpr_score=50):
    return {
        "tpr_score": tpr_score,
        "flags": {"green_flags": [], "red_flags": []},
        "breakdown": {},
        "features": {},
    }


def _top_repos():
    return [
        {"name": "my-python-app", "description": "main project", "language": "Python"},
        {"name": "data-pipeline",  "description": "etl tool",     "language": "Python"},
    ]


def _skill_tags():
    return [
        {"tag": "Python", "confidence": 1.0},
        {"tag": "docker", "confidence": 0.6},
    ]


# ---------------------------------------------------------------------------
# Citation validation — valid citations
# ---------------------------------------------------------------------------

class TestValidCitations:
    def test_exact_repo_name_citation_stays_in_matched(self):
        llm_data = {
            "matched_requirements": [
                {"requirement": "Python development",
                 "evidence_citation": "my-python-app"},
            ],
            "missing_requirements": [],
            "recommended_actions": [],
            "readiness_estimate": 60,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="Python developer needed",
            analysis=_analysis_ctx(),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert len(result["matched_requirements"]) == 1
        assert result["missing_requirements"] == []
        assert result["citation_hallucination_rate"] == 0.0

    def test_skill_tag_citation_is_valid(self):
        llm_data = {
            "matched_requirements": [
                {"requirement": "Docker knowledge", "evidence_citation": "docker"},
            ],
            "missing_requirements": [],
            "recommended_actions": [],
            "readiness_estimate": 55,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="Docker required",
            analysis=_analysis_ctx(),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert len(result["matched_requirements"]) == 1
        assert result["citation_hallucination_rate"] == 0.0

    def test_citation_matching_is_case_insensitive(self):
        llm_data = {
            "matched_requirements": [
                {"requirement": "Python",
                 "evidence_citation": "MY-PYTHON-APP"},  # uppercase
            ],
            "missing_requirements": [],
            "recommended_actions": [],
            "readiness_estimate": 50,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="Python dev",
            analysis=_analysis_ctx(),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert len(result["matched_requirements"]) == 1
        assert result["citation_hallucination_rate"] == 0.0


# ---------------------------------------------------------------------------
# Citation validation — hallucinations
# ---------------------------------------------------------------------------

class TestHallucinatedCitations:
    def test_hallucinated_repo_moves_to_missing(self):
        llm_data = {
            "matched_requirements": [
                {"requirement": "Kubernetes experience",
                 "evidence_citation": "k8s-cluster-repo"},  # doesn't exist
            ],
            "missing_requirements": [],
            "recommended_actions": [],
            "readiness_estimate": 40,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="K8s required",
            analysis=_analysis_ctx(),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert len(result["matched_requirements"]) == 0
        assert "Kubernetes experience" in result["missing_requirements"]
        assert result["citation_hallucination_rate"] == 1.0

    def test_partial_hallucination_rate_calculated_correctly(self):
        llm_data = {
            "matched_requirements": [
                {"requirement": "Python", "evidence_citation": "my-python-app"},  # valid
                {"requirement": "K8s",    "evidence_citation": "invented-repo"},  # hallucinated
                {"requirement": "Docker", "evidence_citation": "docker"},          # valid tag
            ],
            "missing_requirements": [],
            "recommended_actions": [],
            "readiness_estimate": 50,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="Python K8s Docker",
            analysis=_analysis_ctx(),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert len(result["matched_requirements"]) == 2
        assert "K8s" in result["missing_requirements"]
        assert abs(result["citation_hallucination_rate"] - 1/3) < 0.01

    def test_all_hallucinated_gives_rate_1_and_all_move_to_missing(self):
        llm_data = {
            "matched_requirements": [
                {"requirement": "A", "evidence_citation": "fake-repo-1"},
                {"requirement": "B", "evidence_citation": "fake-repo-2"},
            ],
            "missing_requirements": [],
            "recommended_actions": [],
            "readiness_estimate": 30,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="A B",
            analysis=_analysis_ctx(),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert result["matched_requirements"] == []
        assert len(result["missing_requirements"]) == 2
        assert result["citation_hallucination_rate"] == 1.0

    def test_no_matched_requirements_gives_rate_zero(self):
        llm_data = {
            "matched_requirements": [],
            "missing_requirements": ["something missing"],
            "recommended_actions": [],
            "readiness_estimate": 20,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="something",
            analysis=_analysis_ctx(),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert result["citation_hallucination_rate"] == 0.0


# ---------------------------------------------------------------------------
# LLM failure / fallback
# ---------------------------------------------------------------------------

class TestLLMFailureFallback:
    def test_failed_llm_returns_fallback_dict(self):
        analyzer = _make_analyzer_with_mock(None, success=False)
        result = analyzer.analyze(
            jd_text="Python developer needed",
            analysis=_analysis_ctx(tpr_score=42),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert result["matched_requirements"] == []
        assert result["missing_requirements"] == []
        assert result["readiness_estimate"] == 42  # falls back to tpr_score

    def test_none_data_returns_fallback(self):
        mock_result = MagicMock()
        mock_result.success = True
        mock_result.data = None  # success=True but data=None edge case

        mock_llm = MagicMock()
        mock_llm.generate_json.return_value = mock_result

        analyzer = JDAnalyzer.__new__(JDAnalyzer)
        analyzer.llm = mock_llm

        result = analyzer.analyze(
            jd_text="test",
            analysis=_analysis_ctx(tpr_score=35),
            top_repos=[],
            skill_tags=[],
        )
        assert result["readiness_estimate"] == 35


# ---------------------------------------------------------------------------
# existing_missing_requirements preserved
# ---------------------------------------------------------------------------

class TestExistingMissingPreserved:
    def test_llm_missing_requirements_included(self):
        llm_data = {
            "matched_requirements": [],
            "missing_requirements": ["CI/CD experience", "AWS knowledge"],
            "recommended_actions": ["Add GitHub Actions", "Learn S3"],
            "readiness_estimate": 30,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="CI/CD AWS",
            analysis=_analysis_ctx(),
            top_repos=_top_repos(),
            skill_tags=_skill_tags(),
        )
        assert "CI/CD experience" in result["missing_requirements"]
        assert "AWS knowledge" in result["missing_requirements"]

    def test_recommended_actions_passed_through(self):
        llm_data = {
            "matched_requirements": [],
            "missing_requirements": [],
            "recommended_actions": ["action 1", "action 2"],
            "readiness_estimate": 50,
        }
        analyzer = _make_analyzer_with_mock(llm_data)
        result = analyzer.analyze(
            jd_text="test",
            analysis=_analysis_ctx(),
            top_repos=[],
            skill_tags=[],
        )
        assert result["recommended_actions"] == ["action 1", "action 2"]
