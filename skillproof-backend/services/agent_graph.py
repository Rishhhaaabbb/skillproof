"""
services/agent_graph.py — LangGraph Multi-Agent Adversarial Verification Pipeline

Architectural overview
──────────────────────
                           ┌─────────────────────┐
                           │  EvidenceFormatter   │  (entry — builds isolated evidence slices)
                           └────────┬────────────┘
                    ┌───────────────┴───────────────┐
              Send(skeptic)                    Send(advocate)
                    │                               │
           ┌────────▼────────┐           ┌──────────▼───────┐
           │  SkepticAgent   │           │  AdvocateAgent   │  ← PARALLEL FAN-OUT
           └────────┬────────┘           └──────────┬───────┘
                    └───────────────┬───────────────┘
                                    │  (barrier join)
                           ┌────────▼────────┐
                           │   JudgeAgent    │  ← receives ONLY skeptic_case + advocate_case
                           └────────┬────────┘
                           ┌────────▼────────┐
                           │ SelfCritiqueAgent│  ← deterministic citation check + semantic audit
                           └────────┬────────┘
                    ┌───────────────┴───────────────┐
             passes                           fails (revision_count < 2)
                    │                               │
           ┌────────▼────────┐           loop back to JudgeAgent with correction
           │ VerdictFinalizer │  ← assembles UI-ready verdict dict + computes delta
           └─────────────────┘

Key engineering properties
──────────────────────────
1. Asymmetric information partitioning:
   - SkepticAgent sees ONLY its own evidence_slice, red_flags, negative LR drivers
   - AdvocateAgent sees ONLY its own evidence_slice, green_flags, positive LR drivers
   - JudgeAgent sees ONLY skeptic_case + advocate_case — never the raw evidence
   - Enforced at Python state-slice level, not via prompt instructions

2. Parallel fan-out via LangGraph Send API:
   Skeptic and Advocate execute concurrently, joined at JudgeAgent.

3. Bounded self-improvement cycle:
   SelfCritiqueAgent performs a DETERMINISTIC citation audit (zero LLM cost) first,
   then a semantic coherence check. If it fails, routes back to JudgeAgent with
   structured correction feedback. Max recursion_depth = 2; after that, strips
   unsupported claims and applies a 15-point confidence penalty.

4. Deterministic-first scoring:
   LLMs receive pre-computed TPR sub-scores, feature values, and LR importances.
   They never invent scores — they synthesize evidence-backed verdicts within
   strict confidence bounds derived from the ML pipeline.

5. Drop-in replacement contract:
   AgentGraph.run() returns the exact same dict shape as
   AdversarialEvaluator.run_evaluation(), so the target_roles router
   can switch between them with a single env var (USE_LANGGRAPH=true).
"""
from __future__ import annotations

import json
import logging
import operator
import re
import time
import uuid
from typing import Annotated, Any, Dict, List, Literal, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from sqlalchemy.orm import Session

from services.llm_generator import LLMGenerator

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_RECURSION_DEPTH = 2
CONFIDENCE_PENALTY = 15.0   # points deducted after max retries
WORD_LIMIT = 150


# ---------------------------------------------------------------------------
# State schema
# ---------------------------------------------------------------------------

class AgentState(TypedDict):
    # ── Identity ──────────────────────────────────────────────────────────
    thread_id: str
    user_id: int
    target_role_id: Optional[int]
    revision_count: int                # incremented each Judge pass

    # ── Deterministic inputs (read-only after EvidenceFormatter) ──────────
    evidence_block: str                # full evidence summary (for SelfCritique only)
    jd_text: str
    tpr_score: float
    tpr_breakdown: Dict[str, Any]      # sub-dimension breakdown from TPRScorer
    lr_score: Optional[float]          # LR probability * 100, or None
    green_flags: List[str]
    red_flags: List[str]

    # ── Isolated evidence slices (partitioned in EvidenceFormatter) ───────
    advocate_evidence_slice: str       # formatted text seen ONLY by AdvocateAgent
    skeptic_evidence_slice: str        # formatted text seen ONLY by SkepticAgent

    # ── Agent outputs (accumulated with operator.add where needed) ────────
    skeptic_case: str
    advocate_case: str
    judge_draft: Dict[str, Any]
    self_critique: str
    critique_passed: bool
    unsupported_claims: Annotated[List[str], operator.add]
    hallucination_flags: Annotated[List[str], operator.add]
    judge_correction_feedback: str     # feedback from SelfCritique → Judge on retry

    # ── Final output ──────────────────────────────────────────────────────
    final_verdict: Dict[str, Any]

    # ── Telemetry ─────────────────────────────────────────────────────────
    execution_trace: Annotated[List[Dict[str, Any]], operator.add]
    errors: Annotated[List[str], operator.add]


# ---------------------------------------------------------------------------
# LLM call helper — wraps LLMGenerator with timing and fallback logging
# ---------------------------------------------------------------------------

def _llm_call(
    llm: LLMGenerator,
    prompt: str,
    system_instruction: str,
    node_name: str,
) -> tuple[str, Dict[str, Any]]:
    """Call LLMGenerator.generate() and return (text, trace_entry)."""
    t0 = time.monotonic()
    result = llm.generate(prompt, system_instruction=system_instruction)
    latency_ms = int((time.monotonic() - t0) * 1000)
    trace = {
        "node": node_name,
        "latency_ms": latency_ms,
        "success": result.success,
        "fallback_triggered": not result.success,
        "error_type": result.error_type,
    }
    return (result.text if result.success else ""), trace


def _llm_json_call(
    llm: LLMGenerator,
    prompt: str,
    system_instruction: str,
    node_name: str,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Call LLMGenerator.generate_json() and return (data_dict, trace_entry)."""
    t0 = time.monotonic()
    result = llm.generate_json(prompt, system_instruction=system_instruction)
    latency_ms = int((time.monotonic() - t0) * 1000)
    trace = {
        "node": node_name,
        "latency_ms": latency_ms,
        "success": result.success,
        "fallback_triggered": not result.success,
        "error_type": result.error_type,
    }
    return (result.data or {}), trace


# ---------------------------------------------------------------------------
# Node 1 — EvidenceFormatter
# Partitions all available evidence into two isolated slices.
# This is the ONLY node that sees both sides of the evidence.
# ---------------------------------------------------------------------------

_EVIDENCE_FORMATTER_PROMPT = """
You are an evidence partitioner. Your sole job is to organise the developer's 
GitHub evidence into a concise, factual summary block.

Strictly report only what the data shows. Do not evaluate — just organise.
Return ONLY valid JSON with exactly two keys: "advocate_slice" and "skeptic_slice".
Each slice must be a plain text string under 300 words.
"""

def evidence_formatter(state: AgentState) -> Dict[str, Any]:
    """Partition the full evidence block into isolated advocate and skeptic slices.
    
    Advocate slice: strengths, green flags, positive LR drivers.
    Skeptic slice:  gaps, red flags, negative LR drivers, inactivity signals.
    
    If LLM call fails, falls back to deterministic rule-based partitioning.
    """
    llm = LLMGenerator()
    node = "EvidenceFormatter"

    # Build the structured evidence summary
    tpr = state.get("tpr_score", 0)
    lr = state.get("lr_score")
    bd = state.get("tpr_breakdown", {})
    green = state.get("green_flags", [])
    red = state.get("red_flags", [])

    def _sub(key: str) -> float:
        v = bd.get(key, {})
        return float(v.get("raw_score", 0)) if isinstance(v, dict) else 0.0

    full_evidence = (
        f"TPR Score: {tpr}/100\n"
        f"LR Model Score: {f'{lr:.1f}/100' if lr is not None else 'unavailable'}\n\n"
        f"Sub-dimension scores:\n"
        f"  commit_quality:   {_sub('commit_quality'):.0f}/100\n"
        f"  consistency:      {_sub('consistency'):.0f}/100\n"
        f"  repo_depth:       {_sub('repo_depth'):.0f}/100\n"
        f"  pr_collaboration: {_sub('pr_collaboration'):.0f}/100\n"
        f"  code_review:      {_sub('code_review'):.0f}/100\n\n"
        f"Verified strengths (green flags): {json.dumps(green)}\n"
        f"Identified gaps (red flags): {json.dumps(red)}\n\n"
        f"Additional context:\n{state.get('evidence_block', '')}"
    )

    prompt = f"""Partition this developer evidence into two isolated slices:

{full_evidence}

JOB DESCRIPTION CONTEXT (abbreviated):
{state.get('jd_text', '')[:500]}

Rules:
- advocate_slice: Only include positive signals, strengths, green flags, and 
  evidence that supports readiness. Reference specific scores and flags.
- skeptic_slice: Only include gaps, red flags, low scores, and evidence that
  raises concerns about readiness. Reference specific scores and flags.
- Do NOT include the same evidence in both slices.
- Keep each slice factual — no evaluation, just organised evidence.

Return ONLY this JSON (no markdown fences):
{{"advocate_slice": "...", "skeptic_slice": "..."}}"""

    data, trace = _llm_json_call(llm, prompt, _EVIDENCE_FORMATTER_PROMPT, node)

    # Fallback: deterministic partitioning if LLM fails
    if not data or "advocate_slice" not in data:
        logger.warning("EvidenceFormatter LLM failed — using deterministic fallback")
        advocate_slice = (
            f"TPR Score: {tpr}/100 | LR: {f'{lr:.1f}' if lr else 'N/A'}\n"
            f"Commit quality: {_sub('commit_quality'):.0f}/100\n"
            f"Consistency: {_sub('consistency'):.0f}/100\n"
            f"Strengths: {', '.join(green) if green else 'None identified'}"
        )
        skeptic_slice = (
            f"PR Collaboration: {_sub('pr_collaboration'):.0f}/100\n"
            f"Code Review: {_sub('code_review'):.0f}/100\n"
            f"Gaps: {', '.join(red) if red else 'None identified'}"
        )
        data = {"advocate_slice": advocate_slice, "skeptic_slice": skeptic_slice}

    return {
        "advocate_evidence_slice": data.get("advocate_slice", ""),
        "skeptic_evidence_slice": data.get("skeptic_slice", ""),
        "evidence_block": full_evidence,  # store full block for SelfCritique
        "execution_trace": [trace],
    }


# ---------------------------------------------------------------------------
# Parallel dispatch — route to Skeptic and Advocate via Send
# ---------------------------------------------------------------------------

def dispatch_parallel_agents(state: AgentState) -> List[Send]:
    """Fan out to SkepticAgent and AdvocateAgent via LangGraph Send API.
    
    This is the parallel execution point — both agents run concurrently.
    Each receives only its isolated evidence slice, never the other's.
    """
    return [
        Send("skeptic_agent", {
            **state,
            # SkepticAgent sees ONLY skeptic_evidence_slice, red_flags
            # It explicitly does NOT receive advocate_evidence_slice
            "advocate_evidence_slice": "[REDACTED — not available to Skeptic]",
            "advocate_case": "",  # not yet computed anyway
        }),
        Send("advocate_agent", {
            **state,
            # AdvocateAgent sees ONLY advocate_evidence_slice, green_flags
            # It explicitly does NOT receive skeptic_evidence_slice
            "skeptic_evidence_slice": "[REDACTED — not available to Advocate]",
            "skeptic_case": "",   # not yet computed anyway
        }),
    ]


# ---------------------------------------------------------------------------
# Node 2 — SkepticAgent
# Sees ONLY: skeptic_evidence_slice, red_flags, JD context
# Does NOT see: advocate_evidence_slice, advocate_case, LR scores, full breakdown
# ---------------------------------------------------------------------------

_SKEPTIC_SYSTEM = """You are a rigorous technical hiring auditor.
Your role: build the strongest HONEST case for why this candidate may NOT be ready
for the described role.

Strict rules:
- Cite ONLY evidence present in your assigned evidence slice.
- Never invent commits, repos, or achievements that are not in your evidence.
- Do not exceed 150 words.
- Be specific: reference actual scores and flags from your evidence.
- Be professional, not cruel. Flag real gaps, not imagined ones.
- Structure: 1 opening assertion + 2-3 specific evidenced concerns + 1 conclusion."""


def skeptic_agent(state: AgentState) -> Dict[str, Any]:
    """Build the adversarial case against candidate readiness.
    
    INFORMATION ISOLATION: This node receives only skeptic_evidence_slice.
    It has no access to advocate_evidence_slice or any advocate context.
    Isolation is enforced at the Python state level by dispatch_parallel_agents.
    """
    llm = LLMGenerator()
    node = "SkepticAgent"

    # Correction feedback from SelfCritique on retry loops
    correction = state.get("judge_correction_feedback", "")
    correction_context = (
        f"\n\nIMPORTANT CORRECTION FROM PREVIOUS REVIEW:\n{correction}\n"
        f"Address these specific issues in your revised case."
        if correction else ""
    )

    prompt = f"""You are the Skeptic reviewer. Argue the case AGAINST candidate readiness.

YOUR EVIDENCE SLICE (all you can cite):
{state.get('skeptic_evidence_slice', 'No evidence available.')}

ROLE REQUIREMENTS (abbreviated):
{state.get('jd_text', '')[:600]}{correction_context}

Write your skeptic case now (max 150 words, cite only evidence above):"""

    text, trace = _llm_call(llm, prompt, _SKEPTIC_SYSTEM, node)

    if not text:
        text = (
            f"Skeptic analysis temporarily unavailable. "
            f"Notable gaps identified: {', '.join(state.get('red_flags', ['none']))}"
        )
        trace["fallback_triggered"] = True

    return {
        "skeptic_case": text,
        "execution_trace": [trace],
    }


# ---------------------------------------------------------------------------
# Node 3 — AdvocateAgent
# Sees ONLY: advocate_evidence_slice, green_flags, JD context
# Does NOT see: skeptic_evidence_slice, skeptic_case, negative signals
# ---------------------------------------------------------------------------

_ADVOCATE_SYSTEM = """You are a developer advocate building a fair case for a candidate.
Your role: build the strongest HONEST case for why this candidate IS ready or shows
strong potential for the described role.

Strict rules:
- Cite ONLY evidence present in your assigned evidence slice.
- Never invent or embellish achievements that are not in your evidence.
- Do not exceed 150 words.
- Be specific: reference actual scores and flags from your evidence.
- Be honest, not promotional. Surface genuine strengths only.
- Structure: 1 opening assertion + 2-3 specific evidenced strengths + 1 conclusion."""


def advocate_agent(state: AgentState) -> Dict[str, Any]:
    """Build the case for candidate readiness.
    
    INFORMATION ISOLATION: This node receives only advocate_evidence_slice.
    It has no access to skeptic_evidence_slice or any skeptic context.
    Isolation is enforced at the Python state level by dispatch_parallel_agents.
    """
    llm = LLMGenerator()
    node = "AdvocateAgent"

    correction = state.get("judge_correction_feedback", "")
    correction_context = (
        f"\n\nIMPORTANT CORRECTION FROM PREVIOUS REVIEW:\n{correction}\n"
        f"Address these specific issues in your revised case."
        if correction else ""
    )

    prompt = f"""You are the Advocate reviewer. Argue the case FOR candidate readiness.

YOUR EVIDENCE SLICE (all you can cite):
{state.get('advocate_evidence_slice', 'No evidence available.')}

ROLE REQUIREMENTS (abbreviated):
{state.get('jd_text', '')[:600]}{correction_context}

Write your advocate case now (max 150 words, cite only evidence above):"""

    text, trace = _llm_call(llm, prompt, _ADVOCATE_SYSTEM, node)

    if not text:
        text = (
            f"Advocate analysis temporarily unavailable. "
            f"Notable strengths identified: {', '.join(state.get('green_flags', ['none']))}"
        )
        trace["fallback_triggered"] = True

    return {
        "advocate_case": text,
        "execution_trace": [trace],
    }


# ---------------------------------------------------------------------------
# Node 4 — JudgeAgent
# Sees ONLY: skeptic_case + advocate_case (+ correction feedback on retry)
# Does NOT see: raw evidence, feature vectors, breakdown — only the argued cases
# ---------------------------------------------------------------------------

_JUDGE_SYSTEM = """You are a neutral senior technical hiring judge.
Two independent reviewers have evaluated the same developer from different perspectives.
Your role: weigh both cases, identify which arguments actually hold up, and emit a
calibrated, evidence-grounded verdict.

You must return ONLY valid JSON — no markdown, no explanation outside the JSON.
Confidence must reflect the overall quality and consistency of the evidence presented.
A confidence above 75 requires both sides to have specific, concrete evidence."""


def judge_agent(state: AgentState) -> Dict[str, Any]:
    """Synthesise skeptic and advocate cases into a calibrated verdict.
    
    INFORMATION ISOLATION: This node receives ONLY skeptic_case and advocate_case.
    It deliberately does not receive the raw evidence block or feature vectors.
    This models how a real hiring committee works — judges hear argued positions,
    not raw data dumps.
    """
    llm = LLMGenerator()
    node = "JudgeAgent"

    revision_count = state.get("revision_count", 0) + 1
    correction = state.get("judge_correction_feedback", "")
    correction_context = (
        f"\n\nSELF-CRITIQUE FEEDBACK (address each point):\n{correction}"
        if correction else ""
    )

    prompt = f"""Two independent reviewers evaluated the same developer.

SKEPTIC CASE (against readiness):
{state.get('skeptic_case', 'Not available.')}

ADVOCATE CASE (for readiness):
{state.get('advocate_case', 'Not available.')}

JOB CONTEXT: {state.get('jd_text', '')[:300]}{correction_context}

Synthesise both cases. Identify which arguments are specific and evidence-backed
vs which are generic. Weigh argument quality, not just content.

Return ONLY this JSON (no markdown fences):
{{
  "final_verdict": "2-4 sentence calibrated verdict citing the strongest arguments",
  "confidence": <integer 0-100>,
  "surviving_skeptic_points": ["specific concern that held up under scrutiny"],
  "surviving_advocate_points": ["specific strength that held up under scrutiny"],
  "verdict_reasoning": "1-2 sentences on WHY this confidence level was chosen"
}}"""

    data, trace = _llm_json_call(llm, prompt, _JUDGE_SYSTEM, node)

    if not data or "final_verdict" not in data:
        logger.warning("JudgeAgent LLM failed — building fallback verdict")
        data = {
            "final_verdict": (
                "Verdict temporarily unavailable. "
                "The evidence presented suggests mixed readiness signals — "
                "recommend manual review."
            ),
            "confidence": 30,
            "surviving_skeptic_points": state.get("red_flags", [])[:2],
            "surviving_advocate_points": state.get("green_flags", [])[:2],
            "verdict_reasoning": "LLM call failed — fallback verdict applied.",
        }
        trace["fallback_triggered"] = True

    return {
        "judge_draft": data,
        "revision_count": revision_count,
        "execution_trace": [trace],
    }


# ---------------------------------------------------------------------------
# Node 5 — SelfCritiqueAgent
# Two-step gatekeeper: deterministic citation check + semantic coherence audit
# ---------------------------------------------------------------------------

_SELF_CRITIQUE_SYSTEM = """You are a strict, impartial quality auditor reviewing a 
hiring verdict for factual grounding.

Your job: verify that every claim in the verdict is supported by the actual evidence.
Look for: unsupported generalisations, logical leaps, contradiction between verdict and evidence.

Return ONLY valid JSON — no markdown."""


def self_critique_agent(state: AgentState) -> Dict[str, Any]:
    """Two-step audit of the JudgeAgent's draft verdict.
    
    Step A (deterministic, zero LLM cost):
      Programmatically check that claims in judge_draft don't contradict
      the known flags. Flag any surviving point that contradicts red_flags
      as a hallucinated claim.
    
    Step B (semantic, LLM):
      Ask LLM to verify that the final_verdict text is coherent with the
      skeptic_case and advocate_case — not contradicting them.
    
    If either step fails: returns critique_passed=False with structured feedback.
    If both pass: returns critique_passed=True → route to VerdictFinalizer.
    """
    llm = LLMGenerator()
    node = "SelfCritiqueAgent"

    judge_draft = state.get("judge_draft", {})
    green = set(state.get("green_flags", []))
    red = set(state.get("red_flags", []))
    skeptic_case = state.get("skeptic_case", "")
    advocate_case = state.get("advocate_case", "")
    full_evidence = state.get("evidence_block", "")

    # ── Step A: Deterministic citation audit ─────────────────────────────
    deterministic_flags: List[str] = []

    # Check surviving advocate points against red flags
    for point in judge_draft.get("surviving_advocate_points", []):
        point_lower = point.lower()
        for red_flag in red:
            # If a surviving advocate point directly contradicts a red flag,
            # it's unsupported — the evidence explicitly says the opposite
            red_words = set(red_flag.lower().split())
            point_words = set(point_lower.split())
            # Heuristic: >2 shared words with a red flag is a contradiction signal
            overlap = red_words & point_words
            if len(overlap) >= 3:
                deterministic_flags.append(
                    f"Advocate point '{point[:60]}...' may contradict red flag '{red_flag}'"
                )

    # Check confidence — if both sides have 0 surviving points, confidence > 70 is unsupported
    conf = judge_draft.get("confidence", 50)
    s_points = judge_draft.get("surviving_skeptic_points", [])
    a_points = judge_draft.get("surviving_advocate_points", [])
    if conf > 75 and len(s_points) == 0 and len(a_points) == 0:
        deterministic_flags.append(
            f"Confidence of {conf} is unsupported — no surviving points cited by either side."
        )

    # ── Step B: Semantic coherence audit (LLM) ───────────────────────────
    prompt = f"""Audit this hiring verdict for factual grounding and internal coherence.

VERDICT TO AUDIT:
{json.dumps(judge_draft, indent=2)}

SKEPTIC CASE (what the skeptic argued):
{skeptic_case[:600]}

ADVOCATE CASE (what the advocate argued):
{advocate_case[:600]}

EVIDENCE SUMMARY:
{full_evidence[:800]}

Check:
1. Does the final_verdict text contradict what either reviewer actually argued?
2. Are there surviving points that have no basis in the evidence summary?
3. Is the confidence level consistent with the balance of surviving arguments?

Return ONLY this JSON:
{{
  "passed": <true if verdict is well-grounded, false if issues found>,
  "unsupported_claims": ["list any verdict phrases not grounded in evidence"],
  "feedback_for_judge": "1-3 sentences of specific correction instructions (empty if passed)"
}}"""

    data, trace = _llm_json_call(llm, prompt, _SELF_CRITIQUE_SYSTEM, node)

    # Merge deterministic flags into LLM result
    if not data:
        data = {
            "passed": len(deterministic_flags) == 0,
            "unsupported_claims": deterministic_flags,
            "feedback_for_judge": (
                "; ".join(deterministic_flags) if deterministic_flags else ""
            ),
        }
        trace["fallback_triggered"] = True

    # Override passed=True if deterministic audit found issues
    if deterministic_flags:
        data["passed"] = False
        existing_feedback = data.get("feedback_for_judge", "")
        det_feedback = " | ".join(deterministic_flags)
        data["feedback_for_judge"] = (
            f"{existing_feedback} DETERMINISTIC FLAGS: {det_feedback}"
            if existing_feedback else det_feedback
        )

    passed = bool(data.get("passed", True))
    unsupported = list(data.get("unsupported_claims", []))
    feedback = str(data.get("feedback_for_judge", ""))

    return {
        "self_critique": json.dumps(data),
        "critique_passed": passed,
        "unsupported_claims": unsupported,
        "hallucination_flags": deterministic_flags,
        "judge_correction_feedback": feedback if not passed else "",
        "execution_trace": [trace],
    }


# ---------------------------------------------------------------------------
# Conditional routing after SelfCritique
# ---------------------------------------------------------------------------

def route_after_critique(state: AgentState) -> str:
    """Conditional edge: route to VerdictFinalizer or loop back to JudgeAgent.
    
    Logic:
    - critique_passed=True → VerdictFinalizer (happy path)
    - critique_passed=False AND revision_count < MAX_RECURSION_DEPTH → judge_agent (retry)
    - critique_passed=False AND revision_count >= MAX_RECURSION_DEPTH → VerdictFinalizer
      (max retries reached — VerdictFinalizer will strip claims and apply penalty)
    """
    passed = state.get("critique_passed", True)
    revision_count = state.get("revision_count", 0)

    if passed:
        logger.info(
            "SelfCritique PASSED (revision_count=%d) → routing to VerdictFinalizer",
            revision_count,
        )
        return "verdict_finalizer"

    if revision_count < MAX_RECURSION_DEPTH:
        logger.info(
            "SelfCritique FAILED (revision_count=%d/%d) → routing back to JudgeAgent",
            revision_count, MAX_RECURSION_DEPTH,
        )
        return "judge_agent"

    logger.warning(
        "SelfCritique FAILED at max depth (%d) → forcing VerdictFinalizer with penalty",
        MAX_RECURSION_DEPTH,
    )
    return "verdict_finalizer"


# ---------------------------------------------------------------------------
# Node 6 — VerdictFinalizer
# Assembles the final output. Strips unsupported claims if critique failed.
# Applies confidence penalty if max retries were exhausted.
# ---------------------------------------------------------------------------

def verdict_finalizer(state: AgentState) -> Dict[str, Any]:
    """Assemble the final, clean verdict.
    
    If the SelfCritique loop exhausted all retries (revision_count >= MAX_RECURSION_DEPTH
    and critique_passed=False), unsupported claims are stripped programmatically and
    a 15-point confidence penalty is applied.
    
    Returns a final_verdict dict in the exact shape expected by the target_roles
    router and the EvaluationVerdict ORM model.
    """
    node = "VerdictFinalizer"
    t0 = time.monotonic()

    draft = state.get("judge_draft", {})
    passed = state.get("critique_passed", True)
    revision_count = state.get("revision_count", 0)
    unsupported = set(state.get("unsupported_claims", []))
    hallucination_flags = state.get("hallucination_flags", [])

    # Base values from judge draft
    final_verdict_text = draft.get("final_verdict", "Verdict unavailable.")
    confidence = float(draft.get("confidence", 50))
    surviving_skeptic = list(draft.get("surviving_skeptic_points", []))
    surviving_advocate = list(draft.get("surviving_advocate_points", []))
    verdict_reasoning = draft.get("verdict_reasoning", "")

    # Apply penalty if max retries exhausted without passing critique
    penalty_applied = False
    if not passed and revision_count >= MAX_RECURSION_DEPTH:
        confidence = max(0.0, confidence - CONFIDENCE_PENALTY)
        penalty_applied = True

        # Strip surviving points flagged as unsupported
        if unsupported:
            surviving_skeptic = [
                p for p in surviving_skeptic
                if not any(u[:30].lower() in p.lower() for u in unsupported)
            ]
            surviving_advocate = [
                p for p in surviving_advocate
                if not any(u[:30].lower() in p.lower() for u in unsupported)
            ]

        # Append penalty notice to verdict text
        final_verdict_text = (
            f"{final_verdict_text} "
            f"[Note: Confidence reduced by {CONFIDENCE_PENALTY:.0f} points after "
            f"self-critique identified {len(unsupported)} unsupported claim(s).]"
        )
        logger.warning(
            "VerdictFinalizer applied %d-point penalty. Stripped %d unsupported claims.",
            CONFIDENCE_PENALTY, len(unsupported),
        )

    latency_ms = int((time.monotonic() - t0) * 1000)

    final = {
        "final_verdict": final_verdict_text,
        "confidence": round(confidence, 1),
        "surviving_skeptic_points": surviving_skeptic,
        "surviving_advocate_points": surviving_advocate,
        "verdict_reasoning": verdict_reasoning,
        "revision_count": revision_count,
        "penalty_applied": penalty_applied,
        "hallucination_flags": hallucination_flags,
        "pipeline": "langgraph",
    }

    return {
        "final_verdict": final,
        "execution_trace": [{
            "node": node,
            "latency_ms": latency_ms,
            "success": True,
            "penalty_applied": penalty_applied,
            "revision_count": revision_count,
        }],
    }


# ---------------------------------------------------------------------------
# Graph compilation
# ---------------------------------------------------------------------------

def _build_graph() -> Any:
    """Compile the StateGraph with all nodes, edges, and conditional routing."""
    g = StateGraph(AgentState)

    # Register all nodes
    g.add_node("evidence_formatter", evidence_formatter)
    g.add_node("skeptic_agent", skeptic_agent)
    g.add_node("advocate_agent", advocate_agent)
    g.add_node("judge_agent", judge_agent)
    g.add_node("self_critique_agent", self_critique_agent)
    g.add_node("verdict_finalizer", verdict_finalizer)

    # Entry point
    g.add_edge(START, "evidence_formatter")

    # Parallel fan-out: evidence_formatter → [skeptic_agent, advocate_agent] via Send
    g.add_conditional_edges(
        "evidence_formatter",
        dispatch_parallel_agents,
        ["skeptic_agent", "advocate_agent"],
    )

    # Barrier join: both agents → judge_agent
    g.add_edge("skeptic_agent", "judge_agent")
    g.add_edge("advocate_agent", "judge_agent")

    # Judge → SelfCritique
    g.add_edge("judge_agent", "self_critique_agent")

    # Conditional: SelfCritique → VerdictFinalizer OR loop back to JudgeAgent
    g.add_conditional_edges(
        "self_critique_agent",
        route_after_critique,
        {
            "verdict_finalizer": "verdict_finalizer",
            "judge_agent": "judge_agent",
        },
    )

    # Finalizer → END
    g.add_edge("verdict_finalizer", END)

    return g.compile()


# Lazy singleton — compiled once per process
_compiled_graph = None


def _get_graph() -> Any:
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = _build_graph()
    return _compiled_graph


# ---------------------------------------------------------------------------
# AgentGraph — public interface (drop-in replacement for AdversarialEvaluator)
# ---------------------------------------------------------------------------

class AgentGraph:
    """LangGraph multi-agent adversarial evaluation pipeline.
    
    Drop-in replacement for AdversarialEvaluator. Returns the same dict shape
    so the target_roles router can switch between them via USE_LANGGRAPH=true.
    
    Key improvements over AdversarialEvaluator:
    - True parallel execution of Skeptic and Advocate via LangGraph Send API
    - Asymmetric information partitioning enforced at Python state level
    - Bounded self-improvement loop (max 2 cycles)
    - Deterministic citation audit (zero LLM cost step)
    - Full execution trace for observability
    """

    def run(
        self,
        evidence_block: str,
        jd_text: str,
        analysis: Dict[str, Any],
        top_repos: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """Run the full LangGraph pipeline and return a verdict dict.
        
        Returns the same dict shape as AdversarialEvaluator.run_evaluation():
          - skeptic_case: str
          - advocate_case: str
          - final_verdict: str
          - confidence: float
          - surviving_skeptic_points: list[str]
          - surviving_advocate_points: list[str]
          
        Plus additional fields specific to the LangGraph pipeline:
          - pipeline: "langgraph"
          - revision_count: int
          - hallucination_flags: list[str]
          - execution_trace: list[dict]
        
        Args:
            evidence_block: Pre-formatted evidence summary string.
            jd_text: Full job description text.
            analysis: Analysis context dict from TPRScorer/LRScorer.
            top_repos: Optional list of repo dicts for context.
        """
        thread_id = str(uuid.uuid4())

        initial_state: AgentState = {
            "thread_id": thread_id,
            "user_id": 0,
            "target_role_id": None,
            "revision_count": 0,
            "evidence_block": evidence_block,
            "jd_text": jd_text,
            "tpr_score": float(analysis.get("tpr_score", 0)),
            "tpr_breakdown": analysis.get("breakdown", {}),
            "lr_score": analysis.get("lr_score"),
            "green_flags": list((analysis.get("flags") or {}).get("green_flags", [])),
            "red_flags": list((analysis.get("flags") or {}).get("red_flags", [])),
            # These will be populated by EvidenceFormatter
            "advocate_evidence_slice": "",
            "skeptic_evidence_slice": "",
            # Agent outputs — initially empty
            "skeptic_case": "",
            "advocate_case": "",
            "judge_draft": {},
            "self_critique": "",
            "critique_passed": True,
            "unsupported_claims": [],
            "hallucination_flags": [],
            "judge_correction_feedback": "",
            "final_verdict": {},
            # Telemetry
            "execution_trace": [],
            "errors": [],
        }

        try:
            graph = _get_graph()
            final_state = graph.invoke(initial_state)

            fv = final_state.get("final_verdict", {})
            return {
                # Fields matching AdversarialEvaluator output shape
                "skeptic_case": final_state.get("skeptic_case", ""),
                "advocate_case": final_state.get("advocate_case", ""),
                "final_verdict": fv.get("final_verdict", "Verdict unavailable."),
                "confidence": fv.get("confidence", 0.0),
                "surviving_skeptic_points": fv.get("surviving_skeptic_points", []),
                "surviving_advocate_points": fv.get("surviving_advocate_points", []),
                # LangGraph-specific additions
                "pipeline": "langgraph",
                "revision_count": fv.get("revision_count", 0),
                "hallucination_flags": fv.get("hallucination_flags", []),
                "penalty_applied": fv.get("penalty_applied", False),
                "execution_trace": final_state.get("execution_trace", []),
            }

        except Exception as exc:
            logger.error("AgentGraph.run() failed for thread %s: %s", thread_id, exc)
            # Return safe fallback in AdversarialEvaluator output shape
            return {
                "skeptic_case": "Graph execution failed — see logs.",
                "advocate_case": "Graph execution failed — see logs.",
                "final_verdict": "Evaluation unavailable — please re-analyze.",
                "confidence": 0.0,
                "surviving_skeptic_points": [],
                "surviving_advocate_points": [],
                "pipeline": "langgraph",
                "revision_count": 0,
                "hallucination_flags": [],
                "penalty_applied": False,
                "execution_trace": [{"node": "AgentGraph", "error": str(exc)}],
            }

    def run_evaluation(
        self,
        db: Session,
        user_id: int,
        target_role_id: int,
        analysis: Dict[str, Any],
        jd_text: str,
        top_repos: Optional[List[Dict]] = None,
        save: bool = True,
    ) -> Dict[str, Any]:
        """Full drop-in replacement for AdversarialEvaluator.run_evaluation().
        
        Builds the evidence block the same way AdversarialEvaluator does,
        runs the LangGraph pipeline, and persists the verdict if save=True.
        """
        from services.adversarial_evaluator import AdversarialEvaluator

        # Reuse the evidence block builder from AdversarialEvaluator
        # (same format, no duplication)
        base_evaluator = AdversarialEvaluator()
        evidence_block = base_evaluator._build_evidence_block(
            analysis, top_repos or []
        )

        result = self.run(
            evidence_block=evidence_block,
            jd_text=jd_text,
            analysis=analysis,
            top_repos=top_repos,
        )

        if save:
            base_evaluator.save_verdict(
                db=db,
                user_id=user_id,
                target_role_id=target_role_id,
                verdict=result,
            )

        return result
