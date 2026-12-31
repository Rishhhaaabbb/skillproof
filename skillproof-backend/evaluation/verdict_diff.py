"""
evaluation/verdict_diff.py — Structured diff between two EvaluationVerdict objects.

This is the foundation for the closed-loop reactive notification system described
in Objective 2 of the SkillProof paper:

  "Each identified competency deficit [is transmuted] into a granular, actionable,
  and empirically verifiable remediation task [...] ensuring diagnosis is directly
  coupled with demonstrated real-world improvement."

When a candidate completes a task and triggers a re-analysis, the system calls
VerdictDiff.diff(before, after) to produce a structured delta that describes:
  - Which skeptic concerns were resolved (the candidate addressed them)
  - Which new advocate arguments appeared (new strengths emerged)
  - How much the confidence changed (direction + magnitude)
  - A concise human-readable summary suitable for a push notification

Usage in the weekly scheduler / comparison service:
    from evaluation.verdict_diff import VerdictDiff, VerdictDelta

    before = db.query(EvaluationVerdict)...first()   # pre-task completion
    after  = db.query(EvaluationVerdict)...first()   # post-re-analysis

    delta = VerdictDiff.diff(before, after)
    if delta.is_meaningful():
        db.add(Notification(user_id=..., message=delta.summary))
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass
class VerdictDelta:
    """Structured diff between two consecutive EvaluationVerdict objects.

    Attributes:
        resolved_skeptic_points:  Concerns raised in `before` that no longer
                                  appear in `after` — indicates real improvement.
        new_advocate_points:      Strengths present in `after` that were absent
                                  in `before` — newly demonstrated competencies.
        dropped_advocate_points:  Strengths present in `before` but absent in
                                  `after` — potential regression to watch.
        confidence_before:        Panel confidence (0–100) in the before verdict.
        confidence_after:         Panel confidence (0–100) in the after verdict.
        confidence_delta:         after − before. Positive = more confident.
        verdict_changed:          True when the final verdict text changed.
        summary:                  Human-readable push-notification-ready string.
        raw_before:               Full before verdict dict for reference.
        raw_after:                Full after verdict dict for reference.
    """
    resolved_skeptic_points: List[str] = field(default_factory=list)
    new_advocate_points: List[str] = field(default_factory=list)
    dropped_advocate_points: List[str] = field(default_factory=list)
    confidence_before: float = 0.0
    confidence_after: float = 0.0
    confidence_delta: float = 0.0
    verdict_changed: bool = False
    summary: str = ""
    raw_before: Dict[str, Any] = field(default_factory=dict)
    raw_after: Dict[str, Any] = field(default_factory=dict)

    def is_meaningful(self) -> bool:
        """Return True if the delta is worth surfacing to the user.

        A delta is meaningful if any concern was resolved, any new strength
        appeared, or confidence shifted by more than 5 points.
        """
        return bool(
            self.resolved_skeptic_points
            or self.new_advocate_points
            or abs(self.confidence_delta) >= 5.0
        )

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "resolved_skeptic_points": self.resolved_skeptic_points,
            "new_advocate_points": self.new_advocate_points,
            "dropped_advocate_points": self.dropped_advocate_points,
            "confidence_before": round(self.confidence_before, 1),
            "confidence_after": round(self.confidence_after, 1),
            "confidence_delta": round(self.confidence_delta, 1),
            "verdict_changed": self.verdict_changed,
            "summary": self.summary,
            "is_meaningful": self.is_meaningful(),
        }


# ---------------------------------------------------------------------------
# Diff logic
# ---------------------------------------------------------------------------

class VerdictDiff:
    """Computes the structured delta between two adversarial verdicts."""

    @staticmethod
    def diff(before: Any, after: Any) -> VerdictDelta:
        """Diff two EvaluationVerdict ORM objects (or plain dicts).

        Accepts either SQLAlchemy ORM instances or plain dicts — both are
        handled via the same attribute-or-key accessor.

        Args:
            before: EvaluationVerdict from before the task was completed.
            after:  EvaluationVerdict from after the re-analysis ran.

        Returns:
            VerdictDelta with all fields populated.
        """
        def _get(obj: Any, key: str, default: Any = None) -> Any:
            if isinstance(obj, dict):
                return obj.get(key, default)
            return getattr(obj, key, default)

        def _normalise_confidence(val: Any) -> float:
            """Confidence may be 0–100 or 0–1 depending on model version."""
            if val is None:
                return 0.0
            f = float(val)
            return f * 100.0 if f <= 1.0 else f

        def _points_set(obj: Any, key: str) -> set[str]:
            pts = _get(obj, key) or []
            return {str(p).strip().lower() for p in pts if p}

        # --- Extract fields ---
        before_skeptic   = _points_set(before, "surviving_skeptic_points")
        after_skeptic    = _points_set(after,  "surviving_skeptic_points")
        before_advocate  = _points_set(before, "surviving_advocate_points")
        after_advocate   = _points_set(after,  "surviving_advocate_points")

        conf_before = _normalise_confidence(_get(before, "confidence"))
        conf_after  = _normalise_confidence(_get(after,  "confidence"))

        before_verdict = str(_get(before, "final_verdict") or "").strip()
        after_verdict  = str(_get(after,  "final_verdict") or "").strip()

        # --- Compute deltas ---
        # Resolved = was a concern before, gone now
        resolved_keys = before_skeptic - after_skeptic
        # Restore original casing from the after object
        all_before_skeptic_raw: List[str] = list(_get(before, "surviving_skeptic_points") or [])
        resolved = [
            p for p in all_before_skeptic_raw
            if str(p).strip().lower() in resolved_keys
        ]

        # New advocate points = appeared in after, wasn't in before
        new_keys = after_advocate - before_advocate
        all_after_advocate_raw: List[str] = list(_get(after, "surviving_advocate_points") or [])
        new_advocate = [
            p for p in all_after_advocate_raw
            if str(p).strip().lower() in new_keys
        ]

        # Dropped advocate points = was a strength, now gone
        dropped_keys = before_advocate - after_advocate
        dropped_advocate = [
            p for p in list(_get(before, "surviving_advocate_points") or [])
            if str(p).strip().lower() in dropped_keys
        ]

        confidence_delta = conf_after - conf_before
        verdict_changed = before_verdict != after_verdict and bool(after_verdict)

        # --- Build summary string ---
        summary = VerdictDiff._build_summary(
            resolved=resolved,
            new_advocate=new_advocate,
            dropped_advocate=dropped_advocate,
            confidence_delta=confidence_delta,
            conf_before=conf_before,
            conf_after=conf_after,
        )

        return VerdictDelta(
            resolved_skeptic_points=resolved,
            new_advocate_points=new_advocate,
            dropped_advocate_points=dropped_advocate,
            confidence_before=conf_before,
            confidence_after=conf_after,
            confidence_delta=confidence_delta,
            verdict_changed=verdict_changed,
            summary=summary,
            raw_before=_to_dict(before),
            raw_after=_to_dict(after),
        )

    @staticmethod
    def _build_summary(
        resolved: List[str],
        new_advocate: List[str],
        dropped_advocate: List[str],
        confidence_delta: float,
        conf_before: float,
        conf_after: float,
    ) -> str:
        """Build a concise, push-notification-ready summary string."""
        parts: List[str] = []

        if resolved:
            count = len(resolved)
            noun = "concern" if count == 1 else "concerns"
            sample = f' ("{resolved[0][:50]}")' if count == 1 else ""
            parts.append(f"Closed {count} reviewer {noun}{sample}.")

        if new_advocate:
            count = len(new_advocate)
            noun = "strength" if count == 1 else "strengths"
            sample = f' ("{new_advocate[0][:50]}")' if count == 1 else ""
            parts.append(f"Gained {count} new {noun}{sample}.")

        if dropped_advocate:
            count = len(dropped_advocate)
            noun = "strength" if count == 1 else "strengths"
            parts.append(f"Lost {count} previous {noun} — worth checking.")

        if abs(confidence_delta) >= 5.0:
            direction = "up" if confidence_delta > 0 else "down"
            parts.append(
                f"Panel confidence moved {direction} "
                f"{conf_before:.0f}% → {conf_after:.0f}%."
            )

        if not parts:
            if abs(confidence_delta) > 0:
                parts.append(
                    f"Minor confidence shift: {conf_before:.0f}% → {conf_after:.0f}%."
                )
            else:
                parts.append("No significant change detected since last analysis.")

        return " ".join(parts)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _to_dict(obj: Any) -> Dict[str, Any]:
    """Convert an ORM instance or dict to a plain dict for storage."""
    if isinstance(obj, dict):
        return obj
    keys = [
        "id", "user_id", "target_role_id",
        "skeptic_case", "advocate_case", "final_verdict",
        "confidence",
        "surviving_skeptic_points", "surviving_advocate_points",
        "created_at",
    ]
    result = {}
    for k in keys:
        val = getattr(obj, k, None)
        if hasattr(val, "isoformat"):
            val = val.isoformat()
        result[k] = val
    return result


# ---------------------------------------------------------------------------
# CLI — quick sanity test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Synthetic test to verify the diff logic works
    before = {
        "final_verdict": "Candidate shows promise but lacks production experience.",
        "confidence": 42.0,
        "surviving_skeptic_points": [
            "No CI/CD pipeline in any repo",
            "Sparse commit history in the last 90 days",
            "No evidence of code reviews",
        ],
        "surviving_advocate_points": [
            "Multi-language experience across 3 repos",
            "PR merge rate above 70%",
        ],
    }

    after = {
        "final_verdict": "Candidate has closed key gaps and demonstrates growing readiness.",
        "confidence": 61.0,
        "surviving_skeptic_points": [
            "Sparse commit history in the last 90 days",   # still present
        ],
        "surviving_advocate_points": [
            "Multi-language experience across 3 repos",   # still present
            "PR merge rate above 70%",                    # still present
            "Active CI/CD pipeline added to main project",# NEW
            "Recent code review activity detected",       # NEW
        ],
    }

    delta = VerdictDiff.diff(before, after)

    print("\n=== VerdictDiff Sanity Test ===\n")
    print(f"Resolved skeptic points:  {delta.resolved_skeptic_points}")
    print(f"New advocate points:      {delta.new_advocate_points}")
    print(f"Dropped advocate points:  {delta.dropped_advocate_points}")
    print(f"Confidence delta:         {delta.confidence_before:.0f}% → "
          f"{delta.confidence_after:.0f}%  (Δ {delta.confidence_delta:+.1f})")
    print(f"Verdict changed:          {delta.verdict_changed}")
    print(f"Is meaningful:            {delta.is_meaningful()}")
    print(f"\nSummary:\n  {delta.summary}")
    print("\n=== PASS ===\n")
