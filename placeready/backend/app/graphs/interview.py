"""Adaptive interview graph with human-in-the-loop.

    START -> ask -> wait_for_answer -> grade ─┬─> ask        (next topic or follow-up)
                                              └─> report -> END

``wait_for_answer`` calls LangGraph's ``interrupt()``: the run pauses, its state
is checkpointed under the session's thread id, and the HTTP layer resumes it
with ``Command(resume=<answer>)`` when the candidate responds.

Adaptivity:
* difficulty goes up after a score >= 8 and down after a score <= 4 (or a skip)
* a partially-correct answer earns one probing follow-up if spare slots remain
* every question is grounded in retrieved resume chunks + knowledge-base notes
"""

from __future__ import annotations

import operator
import uuid
from collections import defaultdict
from typing import TYPE_CHECKING, Annotated, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.schemas import (
    CandidateProfile,
    Evaluation,
    FocusArea,
    GapItem,
    JDProfile,
    PlanItem,
    Question,
    Report,
    Rubric,
    Source,
    TopicScore,
    Turn,
)
from app.services.engine import EvaluationContext, QuestionContext, ReportContext, readiness_label
from app.services.text import truncate

if TYPE_CHECKING:
    from app.services.container import Services


class InterviewGraphState(TypedDict, total=False):
    session_id: str
    candidate: dict
    jd: dict
    plan: list[dict]
    gaps: list[dict]
    analysis_strengths: list[str]
    max_questions: int
    base_difficulty: int
    difficulty: int
    plan_index: int
    current_question: dict | None
    pending: dict | None
    follow_up_for: dict | None
    turns: Annotated[list[dict], operator.add]
    status: str
    report: dict | None


def build_interview_graph(services: "Services"):
    tax, store, engine = services.taxonomy, services.store, services.engine

    # ------------------------------------------------------------------ nodes
    def ask(state: InterviewGraphState) -> dict:
        plan = [PlanItem(**p) for p in state["plan"]]
        item = plan[state["plan_index"]]
        follow_turn = Turn(**state["follow_up_for"]) if state.get("follow_up_for") else None
        candidate = CandidateProfile(**state["candidate"])
        role = state["jd"]["role"]
        entry = tax.get(item.skill_id) or tax.normalize(item.skill)

        if follow_turn:
            difficulty = follow_turn.question.difficulty
        else:
            offset = item.difficulty - state["base_difficulty"]
            difficulty = max(1, min(5, state["difficulty"] + offset))

        query = f"{item.topic} {item.skill}"
        kb_hits = store.search_kb(query, k=4, skill_id=entry.id if entry else None)
        resume_hits = store.search_session(state["session_id"], query, k=3, source="resume")
        asked = [t["question"]["text"] for t in state.get("turns", [])]

        draft = engine.generate_question(
            QuestionContext(
                item=item,
                difficulty=difficulty,
                role=role,
                candidate=candidate,
                kb_entry=entry,
                kb_hits=kb_hits,
                resume_hits=resume_hits,
                asked=asked,
                follow_up_of=follow_turn,
            )
        )
        sources = [
            Source(type="resume", title=f"Your resume: {h.metadata.get('section', 'section')}", snippet=truncate(h.text, 220), score=h.score)
            for h in resume_hits[:2]
            if h.score > 0.05
        ] + [
            Source(type="knowledge_base", title=f"Knowledge base: {h.metadata.get('skill', 'topic')}", snippet=truncate(h.text, 220), score=h.score)
            for h in kb_hits[:2]
        ]
        question = Question(
            id=uuid.uuid4().hex[:10],
            plan_id=item.id,
            text=draft.text.strip(),
            topic=item.topic,
            skill=item.skill,
            kind=item.kind,
            difficulty=difficulty,
            is_follow_up=follow_turn is not None,
            expected_points=draft.expected_points[:5],
            sources=sources,
        )
        return {"current_question": question.model_dump(), "follow_up_for": None, "status": "in_progress"}

    def wait_for_answer(state: InterviewGraphState) -> dict:
        payload = interrupt({"question": state["current_question"]})
        return {"pending": payload}

    def grade(state: InterviewGraphState) -> dict:
        pending = state.get("pending") or {}
        action = pending.get("action", "answer")
        if action == "end":
            return {"status": "finishing", "pending": None}

        question = Question(**state["current_question"])
        answer = (pending.get("text") or "").strip()
        d_before = state["difficulty"]

        if action == "skip" or not answer:
            action = "skip"
            evaluation = Evaluation(
                score=0,
                rubric=Rubric(),
                remark="Skipped",
                improvements=["Attempt it next time; partial reasoning still earns credit."],
                missed_points=question.expected_points,
                model_answer="A strong answer would cover: " + "; ".join(p.rstrip(".") for p in question.expected_points) + ".",
            )
        else:
            kb_hits = store.search_kb(f"{question.text} {question.skill}", k=3)
            evaluation = engine.evaluate_answer(
                EvaluationContext(question=question, answer=answer, role=state["jd"]["role"], kb_hits=kb_hits)
            )

        if action == "skip" or evaluation.score <= 4:
            d_after = max(1, d_before - 1)
        elif evaluation.score >= 8:
            d_after = min(5, d_before + 1)
        else:
            d_after = d_before

        turn = Turn(
            question=question,
            answer=answer,
            action=action,
            time_taken=int(pending.get("time_taken") or 0),
            evaluation=evaluation,
            difficulty_before=d_before,
            difficulty_after=d_after,
        )

        asked = len(state.get("turns", [])) + 1
        plan_len = len(state["plan"])
        index = state["plan_index"]
        remaining_slots = state["max_questions"] - asked
        remaining_items = plan_len - (index + 1)
        wants_follow_up = (
            action == "answer"
            and evaluation.follow_up_needed
            and not question.is_follow_up
            and remaining_slots > remaining_items
        )
        update: dict = {"turns": [turn.model_dump()], "difficulty": d_after, "pending": None, "current_question": None}
        if wants_follow_up:
            update["follow_up_for"] = turn.model_dump()
        else:
            index += 1
            update["plan_index"] = index
        if remaining_slots <= 0 or (not wants_follow_up and index >= plan_len):
            update["status"] = "finishing"
        return update

    def route(state: InterviewGraphState) -> str:
        return "report" if state.get("status") == "finishing" else "ask"

    def report(state: InterviewGraphState) -> dict:
        turns = [Turn(**t) for t in state.get("turns", [])]
        candidate = CandidateProfile(**state["candidate"])
        jd = JDProfile(**state["jd"])
        gaps = [GapItem(**g) for g in state.get("gaps", [])]
        built = build_report(turns, candidate, jd, gaps, state.get("analysis_strengths", []), tax, engine)
        return {"report": built.model_dump(), "status": "completed"}

    # ------------------------------------------------------------------ graph
    graph = StateGraph(InterviewGraphState)
    graph.add_node("ask", ask)
    graph.add_node("wait_for_answer", wait_for_answer)
    graph.add_node("grade", grade)
    graph.add_node("report", report)
    graph.add_edge(START, "ask")
    graph.add_edge("ask", "wait_for_answer")
    graph.add_edge("wait_for_answer", "grade")
    graph.add_conditional_edges("grade", route, {"ask": "ask", "report": "report"})
    graph.add_edge("report", END)
    return graph.compile(checkpointer=InMemorySaver())


def build_report(turns: list[Turn], candidate: CandidateProfile, jd: JDProfile, gaps: list[GapItem],
                 analysis_strengths: list[str], tax, engine) -> Report:
    # Topic scores (follow-ups count toward their topic, with less weight).
    buckets: dict[tuple[str, str, str], list[tuple[float, float]]] = defaultdict(list)
    for t in turns:
        weight = 0.7 if t.question.is_follow_up else 1.0
        buckets[(t.question.topic, t.question.skill, t.question.kind)].append((t.evaluation.score, weight))
    topic_scores = [
        TopicScore(topic=topic, skill=skill, kind=kind, score=round(sum(s * w for s, w in v) / sum(w for _, w in v), 1),
                   questions=len(v))
        for (topic, skill, kind), v in buckets.items()
    ]

    # Overall: harder questions count a little more.
    if turns:
        weights = [(0.8 + 0.1 * t.question.difficulty) * (0.7 if t.question.is_follow_up else 1.0) for t in turns]
        overall = round(10 * sum(t.evaluation.score * w for t, w in zip(turns, weights)) / sum(weights))
    else:
        overall = 0

    # Focus areas: weak interview topics first, then high-priority resume gaps.
    focus: list[FocusArea] = []
    seen: set[str] = set()
    for ts in sorted(topic_scores, key=lambda t: t.score):
        if ts.score >= 6.5 or ts.kind == "project":
            continue
        name = ts.skill if ts.kind != "behavioral" else "Behavioral answers (STAR)"
        entry = tax.normalize(ts.skill)
        key = (entry.id if entry else name).lower()
        if key in seen:
            continue
        seen.add(key)
        focus.append(FocusArea(
            skill=name,
            priority="high" if ts.score < 4 else "medium",
            reason=f"Scored {ts.score:.1f}/10 in the interview",
            resources=entry.resources[:3] if entry else [],
        ))
    for gap in gaps:
        entry = tax.normalize(gap.skill)
        key = (entry.id if entry else gap.skill).lower()
        if key in seen or gap.priority == "low":
            continue
        seen.add(key)
        focus.append(FocusArea(skill=gap.skill, priority=gap.priority, reason=gap.why_it_matters, resources=gap.resources[:3]))
    focus = focus[:5]

    concepts = {}
    for fa in focus:
        entry = tax.normalize(fa.skill) or (tax.get("behavioral") if "STAR" in fa.skill else None)
        if entry:
            concepts[fa.skill] = entry.concepts

    narrative = engine.write_report(ReportContext(
        candidate=candidate, jd=jd, turns=turns, topic_scores=topic_scores, focus_areas=focus,
        overall=overall, analysis_strengths=analysis_strengths, concepts=concepts,
    ))
    answered = [t for t in turns if t.action == "answer"]
    return Report(
        overall_score=overall,
        readiness=readiness_label(overall),
        summary=narrative.summary,
        strengths=narrative.strengths[:5],
        focus_areas=focus,
        topic_scores=topic_scores,
        roadmap=narrative.roadmap[:6],
        difficulty_trace=[t.question.difficulty for t in turns],
        score_trace=[t.evaluation.score for t in turns],
        answered=len(answered),
        skipped=len(turns) - len(answered),
        avg_time_seconds=round(sum(t.time_taken for t in answered) / len(answered)) if answered else 0,
    )
