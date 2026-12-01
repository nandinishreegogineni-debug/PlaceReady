"""Analysis graph: resume + JD -> skill-gap report + personalised interview plan.

    START -> ingest -> parse_resume ┐
                    -> parse_jd     ┴-> match_skills -> analyze_gaps -> plan_interview -> END

``parse_resume`` and ``parse_jd`` run in parallel (same super-step).
``match_skills`` is retrieval-driven: for every skill in the JD it searches the
candidate's resume chunks in ChromaDB and grades the evidence it finds.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, TypedDict

from langgraph.graph import END, START, StateGraph

from app.core.embeddings import cosine
from app.rag.chunking import best_line, chunk_document
from app.schemas import (
    CandidateProfile,
    CategoryCoverage,
    GapInsight,
    JDProfile,
    PlanItem,
    SessionSettings,
    SkillAssessment,
)
from app.services.engine import GapContext

if TYPE_CHECKING:
    from app.services.container import Services

NODE_ORDER = ["ingest", "parse_resume", "parse_jd", "match_skills", "analyze_gaps", "plan_interview"]
PRACTICAL_SECTIONS = {"projects", "experience", "achievements"}
SEMANTIC_THRESHOLD = 0.55
BEHAVIORAL_ID = "behavioral"


class AnalysisState(TypedDict, total=False):
    session_id: str
    resume_text: str
    jd_text: str
    settings: dict
    resume_chunks: list[dict]
    stats: dict
    candidate: dict
    jd: dict
    assessments: list[dict]
    fit_score: int
    semantic_alignment: float
    categories: list[dict]
    insight: dict
    plan: list[dict]


def build_analysis_graph(services: "Services"):
    tax, store, engine = services.taxonomy, services.store, services.engine

    # ------------------------------------------------------------------ nodes
    def ingest(state: AnalysisState) -> dict:
        sid = state["session_id"]
        store.delete_session(sid)
        resume_chunks = chunk_document(state["resume_text"], "resume")
        jd_chunks = chunk_document(state["jd_text"], "jd")
        store.add_session_chunks(sid, "resume", resume_chunks)
        store.add_session_chunks(sid, "jd", jd_chunks)
        return {
            "resume_chunks": [{"text": c.text, "section": c.section} for c in resume_chunks],
            "stats": {"resume_chunks": len(resume_chunks), "jd_chunks": len(jd_chunks)},
        }

    def parse_resume(state: AnalysisState) -> dict:
        return {"candidate": engine.extract_candidate(state["resume_text"]).model_dump()}

    def parse_jd(state: AnalysisState) -> dict:
        jd = engine.extract_jd(state["jd_text"])
        if not jd.required_skills and not jd.preferred_skills:
            # Model returned nothing usable: recover skills lexically.
            jd_fallback = services.heuristic.extract_jd(state["jd_text"])
            jd.required_skills, jd.preferred_skills = jd_fallback.required_skills, jd_fallback.preferred_skills
        return {"jd": jd.model_dump()}

    def match_skills(state: AnalysisState) -> dict:
        sid = state["session_id"]
        candidate = CandidateProfile(**state["candidate"])
        jd = JDProfile(**state["jd"])
        resume_text = state["resume_text"]
        mentions = tax.find_in_text(resume_text)
        claimed = {e.id for e in (tax.normalize(s) for s in candidate.skills) if e}
        chunks = state.get("resume_chunks", [])

        assessments: list[SkillAssessment] = []
        seen: set[str] = set()
        for importance, skills in (("required", jd.required_skills), ("preferred", jd.preferred_skills)):
            for raw in skills:
                entry = tax.normalize(raw)
                key = entry.id if entry else raw.strip().lower()
                if not key or key in seen:
                    continue
                seen.add(key)
                name = entry.name if entry else raw.strip()
                query = f"{name}: {', '.join(entry.concepts[:3])}" if entry else raw
                hits = store.search_session(sid, query, k=3, source="resume")
                best_sem = hits[0].score if hits else 0.0

                # Lexical evidence: which resume chunks actually mention the skill?
                if entry:
                    mention_chunks = [c for c in chunks if tax.mentions(entry, c["text"])]
                else:
                    mention_chunks = [c for c in chunks if raw.lower() in c["text"].lower()]
                practical = [c for c in mention_chunks if c["section"] in PRACTICAL_SECTIONS]
                n_mentions = (mentions.get(entry.id, 0) if entry else 0) or len(mention_chunks)
                listed = n_mentions > 0 or (entry is not None and entry.id in claimed)
                pattern = entry.pattern if entry else None
                note: str | None = None

                # Skills implied by stronger evidence (FastAPI work implies REST APIs).
                implied_by = [tax.get(i) for i in (entry.implied_by if entry else []) if i in mentions]
                implied_chunk = next(
                    (c for e in implied_by for c in chunks if c["section"] in PRACTICAL_SECTIONS and tax.mentions(e, c["text"])),
                    None,
                )

                if listed and practical:
                    status, conf = "matched", min(1.0, 0.7 + 0.08 * n_mentions + 0.15 * best_sem)
                    src = practical[0]
                elif implied_chunk is not None:
                    status, conf, src = "partial", 0.55, implied_chunk
                    pattern = next(e.pattern for e in implied_by if tax.mentions(e, implied_chunk["text"]))
                    note = f"Implied by your {', '.join(e.name for e in implied_by[:2])} work: "
                elif listed:
                    status, conf = "partial", 0.5
                    src = mention_chunks[0] if mention_chunks else None
                    note = "Listed, but no project or role shows it: " if src else None
                elif best_sem >= SEMANTIC_THRESHOLD:
                    # Resume talks about it without naming it (semantic match only).
                    status, conf = "partial", 0.35
                    src = {"text": hits[0].text, "section": hits[0].metadata.get("section")} if hits else None
                else:
                    status, conf, src = "missing", round(min(best_sem, 0.5) * 0.4, 2), None

                evidence = best_line(src["text"], pattern) if src else None
                if evidence and note:
                    evidence = note + evidence
                if entry and entry.id == BEHAVIORAL_ID and status == "missing":
                    status, conf = "partial", 0.4
                    evidence = "Soft skill: assessed in the behavioral round"
                elif status == "missing" and entry and (rel := [tax.get(r).name for r in entry.related if r in mentions]):
                    # Not on the resume, but a closely related skill is: a useful bridge.
                    evidence = f"Not on your resume. Closest experience: {', '.join(rel)}"
                    conf = 0.25
                assessments.append(
                    SkillAssessment(
                        skill=name,
                        skill_id=entry.id if entry else None,
                        category=entry.category if entry else "Other",
                        importance=importance,
                        status=status,
                        confidence=round(conf, 2),
                        evidence=evidence,
                        evidence_section=src.get("section") if src else None,
                    )
                )

        weights = {"required": 1.0, "preferred": 0.5}
        values = {"matched": 1.0, "partial": 0.5, "missing": 0.0}
        res_vec = store.embedder.embed_query(resume_text[:4000])
        jd_vec = store.embedder.embed_query(state["jd_text"][:4000])
        semantic = max(0.0, cosine(res_vec, jd_vec))
        if assessments:
            total = sum(weights[a.importance] for a in assessments)
            fit = round(100 * sum(weights[a.importance] * values[a.status] for a in assessments) / total)
        else:
            fit = round(semantic * 100)

        groups: dict[str, list[SkillAssessment]] = defaultdict(list)
        for a in assessments:
            groups[a.category].append(a)
        categories = []
        for cat, items in groups.items():
            w = sum(weights[a.importance] for a in items)
            cov = 100 * sum(weights[a.importance] * values[a.status] for a in items) / w
            categories.append(
                CategoryCoverage(
                    category=cat,
                    coverage=round(cov),
                    required=sum(1 for a in items if a.importance == "required"),
                    matched=sum(1 for a in items if a.status == "matched"),
                )
            )
        categories.sort(key=lambda c: (-c.required, c.category))
        return {
            "assessments": [a.model_dump() for a in assessments],
            "fit_score": int(fit),
            "semantic_alignment": round(semantic, 3),
            "categories": [c.model_dump() for c in categories],
        }

    def analyze_gaps(state: AnalysisState) -> dict:
        assessments = [SkillAssessment(**a) for a in state["assessments"]]
        kb_notes: dict[str, list[str]] = {}
        for a in [a for a in assessments if a.status != "matched"][:8]:
            entry = tax.get(a.skill_id)
            if entry:
                kb_notes[a.skill] = entry.concepts[:4]
            else:
                hits = store.search_kb(a.skill, k=1, doc_type="overview")
                if hits:
                    kb_notes[a.skill] = [hits[0].text[:200]]
        ctx = GapContext(
            candidate=CandidateProfile(**state["candidate"]),
            jd=JDProfile(**state["jd"]),
            assessments=assessments,
            kb_notes=kb_notes,
        )
        insight = engine.explain_gaps(ctx)
        insight = _complete_gaps(insight, assessments)
        # Attach curated resources (never model-generated, so links can't be hallucinated).
        for gap in insight.gaps:
            entry = tax.normalize(gap.skill)
            if entry:
                gap.resources = entry.resources[:3]
            else:
                hits = store.search_kb(gap.skill, k=1, doc_type="overview")
                if hits and (e := tax.get(hits[0].metadata.get("skill_id"))) and hits[0].score > 0.35:
                    gap.resources = e.resources[:2]
        return {"insight": insight.model_dump()}

    def plan_interview(state: AnalysisState) -> dict:
        settings = SessionSettings(**state.get("settings", {}))
        candidate = CandidateProfile(**state["candidate"])
        jd = JDProfile(**state["jd"])
        assessments = [SkillAssessment(**a) for a in state["assessments"]]
        plan = make_plan(settings, candidate, jd, assessments, tax)
        return {"plan": [p.model_dump() for p in plan]}

    # ------------------------------------------------------------------ graph
    graph = StateGraph(AnalysisState)
    graph.add_node("ingest", ingest)
    graph.add_node("parse_resume", parse_resume)
    graph.add_node("parse_jd", parse_jd)
    graph.add_node("match_skills", match_skills)
    graph.add_node("analyze_gaps", analyze_gaps)
    graph.add_node("plan_interview", plan_interview)
    graph.add_edge(START, "ingest")
    graph.add_edge("ingest", "parse_resume")
    graph.add_edge("ingest", "parse_jd")
    graph.add_edge(["parse_resume", "parse_jd"], "match_skills")
    graph.add_edge("match_skills", "analyze_gaps")
    graph.add_edge("analyze_gaps", "plan_interview")
    graph.add_edge("plan_interview", END)
    return graph.compile()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def start_difficulty(settings: SessionSettings, jd: JDProfile) -> int:
    if settings.start_difficulty != "auto":
        return int(settings.start_difficulty)
    return {"intern": 2, "entry": 2, "mid": 3, "senior": 4}.get(jd.seniority, 2)


def _complete_gaps(insight: GapInsight, assessments: list[SkillAssessment]) -> GapInsight:
    """Make sure every missing required skill appears in the gap list."""
    from app.schemas import GapItem

    present = {g.skill.lower() for g in insight.gaps}
    for a in assessments:
        if (a.importance == "required" and a.status == "missing" and a.skill_id != BEHAVIORAL_ID
                and a.skill.lower() not in present and len(insight.gaps) < 8):
            insight.gaps.append(
                GapItem(
                    skill=a.skill,
                    priority="high",
                    why_it_matters=f"{a.skill} is a must-have for this role and isn't on your resume yet.",
                    how_to_close=f"Learn the fundamentals of {a.skill} and build a small project you can explain.",
                )
            )
    order = {"high": 0, "medium": 1, "low": 2}
    insight.gaps.sort(key=lambda g: order.get(g.priority, 1))
    return insight


def make_plan(
    settings: SessionSettings,
    candidate: CandidateProfile,
    jd: JDProfile,
    assessments: list[SkillAssessment],
    tax,
) -> list[PlanItem]:
    """Build a personalised, ordered interview plan.

    The plan keeps one or more spare slots (``num_questions`` minus plan size)
    that the interview graph spends on adaptive follow-up questions.
    """
    n_items = settings.num_questions - max(1, settings.num_questions // 4)
    base = start_difficulty(settings, jd)
    items: list[PlanItem] = []

    def add(**kwargs) -> None:
        if len(items) < n_items:
            items.append(PlanItem(id=f"p{len(items) + 1}", **kwargs))

    # Most relevant project: the one that overlaps most with the JD's skills.
    jd_ids = {e.id for e in (tax.normalize(s) for s in jd.required_skills + jd.preferred_skills) if e}

    def overlap(p) -> int:
        return len({e.id for e in (tax.normalize(t) for t in p.tech) if e} & jd_ids)

    projects = sorted(candidate.projects, key=overlap, reverse=True)
    behavioral = tax.get(BEHAVIORAL_ID)

    def add_project(p) -> None:
        in_jd = [e for e in (tax.normalize(t) for t in p.tech) if e and e.id in jd_ids]
        in_jd.sort(key=lambda e: e.category in ("Programming Languages", "Behavioral"))  # specific tools first
        tech = in_jd[0].name if in_jd else (p.tech[0] if p.tech else "Project deep-dive")
        add(topic=p.name, skill=tech, category="Projects", kind="project", difficulty=base,
            rationale="Your project most relevant to this role" if overlap(p) else "A project you can talk about in depth")

    def add_behavioral() -> None:
        add(topic="Behavioral", skill=behavioral.name if behavioral else "Communication", skill_id=BEHAVIORAL_ID,
            category="Behavioral", kind="behavioral", difficulty=max(1, base - 1),
            rationale="Every interview loop includes a behavioral round")

    if settings.mode == "behavioral":
        if projects:
            add_project(projects[0])
        for _ in range(n_items):
            add_behavioral()
        return items

    if projects:
        add_project(projects[0])

    req = [a for a in assessments if a.importance == "required" and a.skill_id != BEHAVIORAL_ID]
    pref = [a for a in assessments if a.importance == "preferred" and a.skill_id != BEHAVIORAL_ID]
    partial = sorted([a for a in req if a.status == "partial"], key=lambda a: a.confidence)
    matched = sorted([a for a in req if a.status == "matched"], key=lambda a: a.confidence)
    missing = [a for a in req if a.status == "missing"]
    buckets = [partial, matched, missing]
    ordered: list[SkillAssessment] = []
    while any(buckets):
        for bucket in buckets:
            if bucket:
                ordered.append(bucket.pop(0))
    ordered += sorted(pref, key=lambda a: {"partial": 0, "missing": 1, "matched": 2}[a.status])

    reserve = 1 if settings.mode == "mixed" else 0
    for a in ordered:
        if len(items) >= n_items - reserve:
            break
        if a.status == "missing":
            diff, why = max(1, base - 1), f"Required for the role but missing from your resume, so we check fundamentals"
        elif a.status == "partial":
            diff, why = base, "You list it, but no project shows how you used it"
        else:
            diff, why = base, f"Required for the role; verifying depth beyond your {a.evidence_section or 'resume'} evidence"
        if a.importance == "preferred":
            why = "A nice-to-have for this role that can set you apart"
        add(topic=a.skill, skill=a.skill, skill_id=a.skill_id, category=a.category, kind="technical", difficulty=diff, rationale=why)

    # Not enough skills in the JD? Fill with more projects, then core topics.
    for p in projects[1:]:
        if len(items) >= n_items - reserve:
            break
        add_project(p)
    for fallback_id in ("dsa", "oop", "system_design", "dbms"):
        if len(items) >= n_items - reserve:
            break
        entry = tax.get(fallback_id)
        if entry and all(i.skill_id != fallback_id for i in items):
            add(topic=entry.name, skill=entry.name, skill_id=entry.id, category=entry.category, kind="technical",
                difficulty=base, rationale="Core topic in most technical interviews")
    if reserve:
        add_behavioral()
    return items
