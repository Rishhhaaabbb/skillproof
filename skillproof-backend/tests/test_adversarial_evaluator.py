"""Tests for services/adversarial_evaluator.py

Covers:
- All three LLM passes are called (skeptic, advocate, judge)
- Skeptic/advocate failures return fallback strings, not exceptions
- Judge JSON parsing fallback when LLM returns invalid JSON
- save_verdict persists correct fields to DB
- run_evaluation with save=False does not call save_verdict
- Evidence block contains expected fields from analysis dict
"""
import pytest
from unittest.mock import MagicMock, patch, call
from services.adversarial_evaluator import AdversarialEvaluator


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_evaluator(
    skeptic_text="Skeptic case text.",
    advocate_text="Advocate case text.",
    judge_data=None,
    skeptic_ok=True,
    advocate_ok=True,
    judge_ok=True,
):
    """Build an AdversarialEvaluator with all LLM calls mocked."""
    if judge_data is None:
        judge_data = {
            "final_verdict": "Balanced verdict.",
            "confidence": 65,
            "surviving_skeptic_points": ["concern 1"],
            "surviving_advocate_points": ["strength 1"],
        }

    evaluator = AdversarialEvaluator.__new__(AdversarialEvaluator)
    mock_llm = MagicMock()

    # generate() is used for skeptic and advocate
    def _generate(prompt, system_instruction=None):
        r = MagicMock()
        if "skeptic" in (system_instruction or "").lower() or "skeptic" in prompt.lower():
            r.success = skeptic_ok
            r.text = skeptic_text if skeptic_ok else ""
            r.error_type = None if skeptic_ok else "unavailable"
            r.error_message = None if skeptic_ok else "mock error"
        else:
            r.success = advocate_ok
            r.text = advocate_text if advocate_ok else ""
            r.error_type = None if advocate_ok else "unavailable"
            r.error_message = None if advocate_ok else "mock error"
        return r

    def _generate_json(prompt, system_instruction=None):
        r = MagicMock()
        r.success = judge_ok
        r.data = judge_data if judge_ok else None
        r.error_message = None if judge_ok else "invalid json"
        r.error_type = None if judge_ok else "invalid_json"
        return r

    mock_llm.generate.side_effect = _generate
    mock_llm.generate_json.side_effect = _generate_json
    evaluator.llm = mock_llm
    return evaluator


def _analysis():
    return {
        "tpr_score": 45.0,
        "confidence_level": "medium",
        "breakdown": {
            "commit_quality": {"raw_score": 50.0},
            "pr_collaboration": {"raw_score": 30.0},
            "code_review": {"raw_score": 0.0},
            "consistency": {"raw_score": 25.0},
            "repo_depth": {"raw_score": 40.0},
        },
        "flags": {
            "green_flags": ["Multi-language experience"],
            "red_flags": ["No code reviews found"],
        },
    }


def _mock_db():
    db = MagicMock()
    db.add = MagicMock()
    db.commit = MagicMock()
    return db


# ---------------------------------------------------------------------------
# All three passes called
# ---------------------------------------------------------------------------

class TestAllThreePassesCalled:
    def test_generate_called_twice_for_skeptic_and_advocate(self):
        evaluator = _make_evaluator()
        evaluator.run_evaluation(
            db=_mock_db(),
            user_id=1,
            target_role_id=1,
            analysis=_analysis(),
            jd_text="Python developer",
            save=False,
        )
        assert evaluator.llm.generate.call_count == 2

    def test_generate_json_called_once_for_judge(self):
        evaluator = _make_evaluator()
        evaluator.run_evaluation(
            db=_mock_db(),
            user_id=1,
            target_role_id=1,
            analysis=_analysis(),
            jd_text="Python developer",
            save=False,
        )
        assert evaluator.llm.generate_json.call_count == 1

    def test_result_contains_all_required_keys(self):
        evaluator = _make_evaluator()
        result = evaluator.run_evaluation(
            db=_mock_db(),
            user_id=1,
            target_role_id=1,
            analysis=_analysis(),
            jd_text="Python developer",
            save=False,
        )
        for key in ("skeptic_case", "advocate_case", "final_verdict",
                    "confidence", "surviving_skeptic_points",
                    "surviving_advocate_points"):
            assert key in result, f"Missing key: {key}"


# ---------------------------------------------------------------------------
# Fallback behaviour on LLM failure
# ---------------------------------------------------------------------------

class TestLLMFailureFallback:
    def test_skeptic_failure_returns_fallback_string_not_exception(self):
        evaluator = _make_evaluator(skeptic_ok=False)
        result = evaluator.run_evaluation(
            db=_mock_db(), user_id=1, target_role_id=1,
            analysis=_analysis(), jd_text="test", save=False,
        )
        assert "unavailable" in result["skeptic_case"].lower()

    def test_advocate_failure_returns_fallback_string_not_exception(self):
        evaluator = _make_evaluator(advocate_ok=False)
        result = evaluator.run_evaluation(
            db=_mock_db(), user_id=1, target_role_id=1,
            analysis=_analysis(), jd_text="test", save=False,
        )
        assert "unavailable" in result["advocate_case"].lower()

    def test_judge_json_parse_failure_returns_fallback_verdict(self):
        evaluator = _make_evaluator(judge_ok=False)
        result = evaluator.run_evaluation(
            db=_mock_db(), user_id=1, target_role_id=1,
            analysis=_analysis(), jd_text="test", save=False,
        )
        assert result["final_verdict"] != ""
        assert result["confidence"] == 0.0
        assert result["surviving_skeptic_points"] == []
        assert result["surviving_advocate_points"] == []

    def test_judge_partial_data_uses_defaults(self):
        """Judge returns data but missing some keys — defaults should fill in."""
        evaluator = _make_evaluator(judge_data={"final_verdict": "ok"})
        result = evaluator.run_evaluation(
            db=_mock_db(), user_id=1, target_role_id=1,
            analysis=_analysis(), jd_text="test", save=False,
        )
        assert result["final_verdict"] == "ok"
        assert isinstance(result["surviving_skeptic_points"], list)
        assert isinstance(result["surviving_advocate_points"], list)


# ---------------------------------------------------------------------------
# save=False skips persistence
# ---------------------------------------------------------------------------

class TestSaveFlag:
    def test_save_false_does_not_call_db_add(self):
        evaluator = _make_evaluator()
        db = _mock_db()
        evaluator.run_evaluation(
            db=db, user_id=1, target_role_id=1,
            analysis=_analysis(), jd_text="test", save=False,
        )
        db.add.assert_not_called()

    def test_save_true_calls_db_add(self):
        evaluator = _make_evaluator()
        db = _mock_db()
        evaluator.run_evaluation(
            db=db, user_id=1, target_role_id=1,
            analysis=_analysis(), jd_text="test", save=True,
        )
        db.add.assert_called_once()
        db.commit.assert_called_once()


# ---------------------------------------------------------------------------
# Evidence block content
# ---------------------------------------------------------------------------

class TestEvidenceBlock:
    def test_evidence_block_contains_tpr_score(self):
        evaluator = _make_evaluator()
        evidence = evaluator._build_evidence_block(_analysis(), [])
        assert "45" in evidence  # tpr_score = 45.0

    def test_evidence_block_contains_green_flags(self):
        evaluator = _make_evaluator()
        evidence = evaluator._build_evidence_block(_analysis(), [])
        assert "Multi-language experience" in evidence

    def test_evidence_block_contains_red_flags(self):
        evaluator = _make_evaluator()
        evidence = evaluator._build_evidence_block(_analysis(), [])
        assert "No code reviews found" in evidence

    def test_evidence_block_includes_top_repos(self):
        evaluator = _make_evaluator()
        repos = [{"name": "my-app", "language": "Python", "stars": 2}]
        evidence = evaluator._build_evidence_block(_analysis(), repos)
        assert "my-app" in evidence


# ---------------------------------------------------------------------------
# save_verdict — ORM field mapping
# ---------------------------------------------------------------------------

class TestSaveVerdict:
    def test_save_verdict_creates_evaluation_verdict_row(self):
        from services.adversarial_evaluator import AdversarialEvaluator
        evaluator = AdversarialEvaluator.__new__(AdversarialEvaluator)
        evaluator.llm = MagicMock()

        db = _mock_db()
        verdict = {
            "skeptic_case": "skeptic text",
            "advocate_case": "advocate text",
            "final_verdict": "verdict text",
            "confidence": 72.0,
            "surviving_skeptic_points": ["sp1"],
            "surviving_advocate_points": ["ap1"],
        }
        evaluator.save_verdict(db, user_id=1, target_role_id=2, verdict=verdict)
        db.add.assert_called_once()
        db.commit.assert_called_once()
        added = db.add.call_args[0][0]
        assert added.user_id == 1
        assert added.target_role_id == 2
        assert added.final_verdict == "verdict text"
        assert added.confidence == 72.0
