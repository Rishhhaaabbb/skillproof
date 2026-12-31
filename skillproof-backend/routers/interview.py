# Interview router — exposes the InterviewAgent as HTTP endpoints
"""
Three endpoints:

  POST /api/interview/generate
    Requires ?target_role_id= query param (optional — works without a role too).
    Fetches the user's latest analysis + top repos from DB, calls
    InterviewAgent.generate_scenario(), persists to VerificationSession,
    and returns the scenario JSON.

  POST /api/interview/{session_id}/evaluate
    Body: {"candidate_answer": "..."}
    Calls InterviewAgent.evaluate_answer(), persists the result to the session
    row, and returns quality_score, reasoning, pass_fail.

  GET /api/interview/sessions
    Returns the authenticated user's last 10 VerificationSession rows,
    newest first.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user, get_db
from models.database import Analysis, TargetRole, User, VerificationSession
from models.schemas import VerificationSessionOut

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/interview", tags=["interview"])


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------

class EvaluateRequest(BaseModel):
    candidate_answer: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_latest_analysis(db: Session, user_id: int) -> Optional[Dict[str, Any]]:
    """Return a lightweight analysis context dict from the most recent Analysis row."""
    analysis = (
        db.query(Analysis)
        .filter(Analysis.user_id == user_id)
        .order_by(Analysis.created_at.desc())
        .first()
    )
    if not analysis:
        return None
    return {
        "tpr_score": analysis.tpr_score,
        "confidence_level": analysis.confidence_level,
        "breakdown": analysis.breakdown or {},
        "flags": analysis.flags or {},
        "features": analysis.features or {},
    }


def _get_top_repos(db: Session, user_id: int) -> List[Dict[str, Any]]:
    """Return top repos from the GitHub cache via the fetcher (TTL-cached)."""
    # Pull from the user's latest stored analysis features; repos are not stored
    # directly but we can retrieve them live from the TTL cache cheaply.
    # Fall back to [] if no GitHub username is linked.
    user = db.get(User, user_id)
    if not user or not user.github_username:
        return []
    try:
        from services.github_fetcher import GitHubFetcher
        data = GitHubFetcher().get_user_data(user.github_username)
        return data.get("repos", [])[:5]
    except Exception as exc:
        logger.warning("Could not fetch repos for interview scenario: %s", exc)
        return []


# ---------------------------------------------------------------------------
# POST /api/interview/generate
# ---------------------------------------------------------------------------

@router.post("/generate", status_code=201)
def generate_scenario(
    target_role_id: Optional[int] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Generate a personalised technical interview scenario.

    Uses the authenticated user's latest analysis and GitHub repos to build
    a scenario grounded in their actual work — not generic algorithm questions.
    Optionally scoped to a target role's JD.

    Returns the scenario dict plus the session_id needed to submit an answer.
    """
    from services.interview_agent import InterviewAgent

    # Validate target_role_id ownership
    jd_text = ""
    if target_role_id is not None:
        role = db.query(TargetRole).filter(
            TargetRole.id == target_role_id,
            TargetRole.user_id == user.id,
        ).first()
        if not role:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target role not found.",
            )
        jd_text = role.jd_text

    # Fetch context
    analysis = _get_latest_analysis(db, user.id)
    if not analysis:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No analysis found. Run a GitHub analysis first.",
        )

    top_repos = _get_top_repos(db, user.id)

    agent = InterviewAgent()
    scenario = agent.generate_scenario(
        db=db,
        user_id=user.id,
        target_role_id=target_role_id,
        analysis=analysis,
        top_repos=top_repos,
        jd_text=jd_text,
    )

    session_id = agent.save_session(
        db=db,
        user_id=user.id,
        target_role_id=target_role_id,
        scenario=scenario,
    )

    return {
        "session_id": session_id,
        "scenario": scenario,
    }


# ---------------------------------------------------------------------------
# POST /api/interview/{session_id}/evaluate
# ---------------------------------------------------------------------------

@router.post("/{session_id}/evaluate")
def evaluate_answer(
    session_id: int,
    payload: EvaluateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Submit a candidate answer and receive an AI evaluation.

    Returns quality_score (0–100), reasoning (1–2 sentences), and pass_fail.
    The result is persisted to the VerificationSession row.
    """
    from services.interview_agent import InterviewAgent

    # Ownership check
    session = db.get(VerificationSession, session_id)
    if not session or session.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )

    if session.quality_score is not None:
        # Already evaluated — return existing result without re-calling LLM
        return {
            "session_id": session_id,
            "quality_score": session.quality_score,
            "reasoning": session.reasoning,
            "pass_fail": "pass" if (session.quality_score or 0) >= 60 else "fail",
            "already_evaluated": True,
        }

    agent = InterviewAgent()
    result = agent.evaluate_answer(
        db=db,
        session_id=session_id,
        candidate_answer=payload.candidate_answer,
    )

    return {
        "session_id": session_id,
        **result,
        "already_evaluated": False,
    }


# ---------------------------------------------------------------------------
# GET /api/interview/sessions
# ---------------------------------------------------------------------------

@router.get("/sessions", response_model=List[VerificationSessionOut])
def list_sessions(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    limit: int = Query(default=10, ge=1, le=50),
) -> List[VerificationSession]:
    """Return the user's most recent interview sessions, newest first."""
    return (
        db.query(VerificationSession)
        .filter(VerificationSession.user_id == user.id)
        .order_by(VerificationSession.created_at.desc())
        .limit(limit)
        .all()
    )
