"""Reasoning engines used by the LangGraph nodes.

``LLMEngine`` calls a chat model with structured (Pydantic) outputs.
``HeuristicEngine`` implements the same interface with deterministic rules over
the knowledge base, so the whole product runs offline in demo mode, and the
LLM engine falls back to it per call if the provider errors or times out.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.rag.chunking import RESUME_SECTIONS, JD_SECTIONS, BULLET, split_sections
from app.rag.vectorstore import Hit
from app.schemas import (
    CandidateProfile,
    Evaluation,
    FocusArea,
    GapInsight,
    GapItem,
    JDProfile,
    PlanItem,
    Priority,
    Project,
    Question,
    RoadmapStep,
    Rubric,
    SkillAssessment,
    TopicScore,
    Turn,
)
from app.services import prompts
from app.services.skills import SkillEntry, SkillTaxonomy
from app.services.text import content_tokens, coverage, sentences, truncate

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Contexts passed in by the graph nodes
# ---------------------------------------------------------------------------
@dataclass
class GapContext:
    candidate: CandidateProfile
    jd: JDProfile
    assessments: list[SkillAssessment]
    kb_notes: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class QuestionContext:
    item: PlanItem
    difficulty: int
    role: str
    candidate: CandidateProfile
    kb_entry: SkillEntry | None
    kb_hits: list[Hit]
    resume_hits: list[Hit]
    asked: list[str]
    follow_up_of: Turn | None = None


@dataclass
class EvaluationContext:
    question: Question
    answer: str
    role: str
    kb_hits: list[Hit]


@dataclass
class ReportContext:
    candidate: CandidateProfile
    jd: JDProfile
    turns: list[Turn]
    topic_scores: list[TopicScore]
    focus_areas: list[FocusArea]
    overall: int
    analysis_strengths: list[str]
    concepts: dict[str, list[str]]


# ---------------------------------------------------------------------------
# Structured-output schemas for LLM calls
# ---------------------------------------------------------------------------
class QuestionDraft(BaseModel):
    text: str = Field(description="The interview question, under 60 words")
    expected_points: list[str] = Field(description="3-5 points a strong answer covers")


class GapDraft(BaseModel):
    skill: str
    priority: Priority
    why_it_matters: str
    how_to_close: str


class GapInsightDraft(BaseModel):
    summary: str
    strengths: list[str]
    gaps: list[GapDraft]


class EvaluationDraft(BaseModel):
    score: float = Field(description="Overall score 0-10")
    rubric: Rubric
    remark: str = Field(description="Examiner's margin note, max 8 words")
    strengths: list[str]
    improvements: list[str]
    missed_points: list[str]
    model_answer: str
    follow_up_needed: bool
    follow_up_hint: str | None = None


class ReportNarrative(BaseModel):
    summary: str
    strengths: list[str]
    roadmap: list[RoadmapStep]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def readiness_label(overall: int) -> str:
    if overall >= 80:
        return "Interview ready"
    if overall >= 65:
        return "Almost there"
    if overall >= 45:
        return "Needs focused practice"
    return "Build the foundations"


def _clamp(value: float, low: float = 0, high: float = 10) -> float:
    return max(low, min(high, value))


def _fmt_hits(hits: list[Hit], limit: int = 4, chars: int = 500) -> str:
    if not hits:
        return "(none)"
    return "\n".join(
        f"- [{h.metadata.get('section') or h.metadata.get('skill', 'kb')}] {truncate(h.text, chars)}" for h in hits[:limit]
    )


# ===========================================================================
# Heuristic engine (offline demo + fallback)
# ===========================================================================
class HeuristicEngine:
    name = "heuristic"

    def __init__(self, taxonomy: SkillTaxonomy):
        self.tax = taxonomy

    # ---------------------------------------------------------------- parsing
    def extract_candidate(self, resume_text: str) -> CandidateProfile:
        lines = [l.strip() for l in resume_text.splitlines() if l.strip()]
        sections = split_sections(resume_text, RESUME_SECTIONS, default="header")
        by_section: dict[str, list[str]] = {}
        for name, sec_lines in sections:
            by_section.setdefault(name, []).extend(sec_lines)

        name = "Candidate"
        if lines and len(lines[0].split()) <= 5 and not re.search(r"[@\d|]", lines[0]):
            name = lines[0].title() if lines[0].isupper() else lines[0]
        headline = ""
        for line in by_section.get("summary", [])[:1] + lines[1:3]:
            if not re.search(r"@|https?:|www\.|\+?\d[\d\s-]{7,}", line) and 15 < len(line) < 160:
                headline = BULLET.sub("", line)
                break

        mentions = self.tax.find_in_text(resume_text)
        skills = [self.tax.get(sid).name for sid, _ in mentions.most_common() if self.tax.get(sid).category != "Behavioral"]

        projects: list[Project] = []
        for line in by_section.get("projects", []):
            if BULLET.match(line):
                if projects:
                    bullet = BULLET.sub("", line)
                    projects[-1].description = (projects[-1].description + " " + bullet).strip()
                    projects[-1].tech = _merge(projects[-1].tech, self._skill_names(bullet))
                continue
            title = re.split(r"\s+[|–—-]\s+|:\s", line, maxsplit=1)[0].strip()
            projects.append(Project(name=truncate(title, 80), description="", tech=self._skill_names(line)))
        for p in projects:
            p.description = truncate(p.description, 240)

        experience = [truncate(l, 120) for l in by_section.get("experience", []) if not BULLET.match(l)][:5]
        education = [truncate(BULLET.sub("", l), 120) for l in by_section.get("education", [])][:3]
        achievements = [truncate(BULLET.sub("", l), 140) for l in by_section.get("achievements", [])][:5]

        years = [float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\+?\s*(?:years|yrs)", resume_text, re.I)]
        exp_years = max(years) if years else (0.5 if experience else 0.0)

        return CandidateProfile(
            name=name,
            headline=truncate(headline, 140),
            education=education,
            experience_years=min(exp_years, 30),
            skills=skills[:30],
            projects=projects[:6],
            experience=experience,
            achievements=achievements,
        )

    def extract_jd(self, jd_text: str) -> JDProfile:
        lines = [l.strip() for l in jd_text.splitlines() if l.strip()]
        role = None
        for line in lines[:12]:
            m = re.match(r"^(?:job title|role|position|title|designation)\s*[:\-–]\s*(.+)$", line, re.I)
            if m:
                role = m.group(1)
                break
        if not role and lines:
            role = re.split(r"\s+[|–—-]\s+|\s+at\s+|,", lines[0])[0]
        company = None
        m = re.search(r"(?:company|organisation|organization|employer)\s*[:\-–]\s*([^\n]+)", jd_text, re.I)
        if m:
            company = truncate(m.group(1).strip(), 60)
        elif lines:
            m = re.search(r"\bat\s+([A-Z][\w&.]*(?:\s+[A-Z][\w&.]*){0,2})", lines[0])
            company = m.group(1) if m else None

        low = jd_text.lower()
        if re.search(r"\bintern(ship)?\b", low):
            seniority = "intern"
        elif re.search(r"\bfreshers?\b|graduate program|new grad|entry[- ]level|\b0\s*(?:-|–|to)\s*[12]\s*(?:years|yrs)", low):
            seniority = "entry"
        elif re.search(r"\b(senior|lead|staff|principal)\b|\b[5-9]\+?\s*years", low):
            seniority = "senior"
        elif re.search(r"\b[2-4]\s*(?:\+|-\s*\d)?\s*years|\bmid[- ]level", low):
            seniority = "mid"
        else:
            seniority = "entry"

        required: list[str] = []
        preferred: list[str] = []
        for section, sec_lines in split_sections(jd_text, JD_SECTIONS, default="about"):
            if section == "benefits":
                continue
            for line in sec_lines:
                is_pref = section == "preferred" or bool(
                    re.search(r"nice to have|good to have|preferred|bonus|\bplus\b|added advantage", line, re.I)
                )
                for name in self._skill_names(line):
                    target = preferred if is_pref else required
                    if name not in required and name not in target:
                        target.append(name)
        preferred = [p for p in preferred if p not in required]

        responsibilities = []
        for section, sec_lines in split_sections(jd_text, JD_SECTIONS, default="about"):
            if section == "responsibilities":
                responsibilities.extend(BULLET.sub("", l) for l in sec_lines)
        return JDProfile(
            role=truncate((role or "Software Engineer").strip(), 70),
            company=company,
            seniority=seniority,
            required_skills=required,
            preferred_skills=preferred,
            responsibilities=[truncate(r, 140) for r in responsibilities[:6]],
        )

    def _skill_names(self, text: str) -> list[str]:
        return [self.tax.get(sid).name for sid in self.tax.find_in_text(text)]

    # ----------------------------------------------------------- gap analysis
    def explain_gaps(self, ctx: GapContext) -> GapInsight:
        req = [a for a in ctx.assessments if a.importance == "required"]
        matched = [a for a in req if a.status == "matched"]
        partial = [a for a in req if a.status == "partial"]
        missing = [a for a in req if a.status == "missing"]
        role = ctx.jd.role
        summary = (
            f"For the {role} role, your resume shows working evidence for {len(matched)} of {len(req)} required skills"
            + (f", lists {len(partial)} more without project proof" if partial else "")
            + (f", and doesn't cover {len(missing)}." if missing else ".")
        )
        if missing:
            summary += f" Start with {', '.join(a.skill for a in missing[:2])}: interviewers will probe these first."
        elif partial:
            summary += f" Be ready to prove depth in {', '.join(a.skill for a in partial[:2])} with concrete examples."

        strengths = []
        for a in sorted(matched, key=lambda x: -x.confidence)[:4]:
            where = f" in your {a.evidence_section}" if a.evidence_section else ""
            strengths.append(f"{a.skill}, shown{where}: {truncate(a.evidence or '', 90)}")
        if ctx.candidate.projects and len(strengths) < 5:
            strengths.append(f"{len(ctx.candidate.projects)} projects you can use as interview stories")

        gaps: list[GapItem] = []
        ordered = (
            [(a, "high") for a in missing]
            + [(a, "medium") for a in partial]
            + [(a, "low") for a in ctx.assessments if a.importance == "preferred" and a.status != "matched"]
        )
        ordered = [(a, p) for a, p in ordered if a.skill_id != "behavioral"]
        for a, priority in ordered[:6]:
            concepts = ctx.kb_notes.get(a.skill, [])[:2]
            if a.status == "missing":
                why = f"{a.skill} is listed as {'a must-have' if a.importance == 'required' else 'a plus'} for this role and isn't on your resume yet."
            else:
                why = f"You list {a.skill}, but no project or role shows how you used it, so expect probing questions."
            how = (
                f"Revise {' and '.join(concepts)}, then build a small project with {a.skill} you can talk through."
                if concepts
                else f"Build a small project with {a.skill} and add it to your resume with a measurable result."
            )
            gaps.append(GapItem(skill=a.skill, priority=priority, why_it_matters=why, how_to_close=how))
        return GapInsight(summary=summary, strengths=strengths, gaps=gaps)

    # ------------------------------------------------------------- questions
    def generate_question(self, ctx: QuestionContext) -> QuestionDraft:
        item, target = ctx.item, ctx.difficulty
        if ctx.follow_up_of is not None:
            prev = ctx.follow_up_of
            missed = prev.evaluation.missed_points or prev.question.expected_points
            focus = missed[0].rstrip(".") if missed else "the part you skipped"
            return QuestionDraft(
                text=f"Let's go one level deeper on something your answer left out: \u201c{focus}\u201d. Walk me through it with a specific example.",
                expected_points=missed[:3] or ["clear explanation", "a concrete example", "why it matters"],
            )

        if item.kind == "project":
            return self._project_question(ctx, target)

        entry = ctx.kb_entry
        if entry and entry.questions:
            pool = [q for q in entry.questions if q.q not in ctx.asked] or entry.questions
            chosen = min(pool, key=lambda q: (abs(q.difficulty - target), q.difficulty))
            text = chosen.q.replace("this role", f"the {ctx.role} role")
            prefix = ""
            if item.kind == "technical":
                if "missing" in item.rationale.lower() or "isn't on your resume" in item.rationale:
                    prefix = f"This role asks for {entry.name}, which isn't on your resume yet, so let's check the fundamentals. "
                elif ctx.resume_hits and self.tax.mentions(entry, ctx.resume_hits[0].text):
                    section = ctx.resume_hits[0].metadata.get("section", "resume")
                    if section not in ("header", "other"):
                        prefix = f"Your {section} section mentions {entry.name}. "
            return QuestionDraft(text=prefix + text, expected_points=chosen.points)

        skill = item.skill
        templates = {
            1: f"What is {skill}, and where have you used it or seen it used?",
            2: f"Explain the core ideas behind {skill} and a typical problem it solves.",
            3: f"What trade-offs would you weigh when choosing {skill} over its alternatives?",
        }
        text = templates.get(target, f"Describe how you would design or debug a production system that depends on {skill}. What could go wrong?")
        return QuestionDraft(
            text=text,
            expected_points=[f"clear definition of {skill}", "how it works under the hood", "a concrete example or use case", "trade-offs or limitations"],
        )

    def _project_question(self, ctx: QuestionContext, target: int) -> QuestionDraft:
        project = next((p for p in ctx.candidate.projects if p.name == ctx.item.topic), None)
        name = project.name if project else ctx.item.topic
        tech = ctx.item.skill if ctx.item.skill and ctx.item.skill != "Project deep-dive" else (project.tech[0] if project and project.tech else "your main technology")
        if target <= 2:
            return QuestionDraft(
                text=f"Walk me through {name}. What problem did it solve, what did you build yourself, and how did it turn out?",
                expected_points=["the problem and who it was for", "your specific role and contributions", "the architecture or main components", "the outcome or impact, ideally measured"],
            )
        if target == 3:
            return QuestionDraft(
                text=f"In {name}, why did you choose {tech}? What alternatives did you consider, and what would you change today?",
                expected_points=["the requirement that drove the choice", "at least one alternative considered", "trade-offs of the chosen approach", "what you would change now"],
            )
        return QuestionDraft(
            text=f"Suppose {name} had to serve 100 times more users tomorrow. What breaks first, and how would you redesign it?",
            expected_points=["identify the bottleneck such as compute, database or model latency", "scaling strategy such as caching, queues or horizontal scaling", "how you would measure and monitor", "cost and reliability trade-offs"],
        )

    # ------------------------------------------------------------ evaluation
    def evaluate_answer(self, ctx: EvaluationContext) -> Evaluation:
        answer = ctx.answer.strip()
        points = ctx.question.expected_points
        words = len(answer.split())
        if words < 3 or re.fullmatch(r"(?i)\s*(i\s*don'?t\s*know|no idea|not sure|skip|pass)\W*", answer):
            return Evaluation(
                score=0.5,
                rubric=Rubric(correctness=0, depth=0, clarity=2, relevance=1),
                remark="No real attempt yet",
                improvements=["Even a partial answer earns credit: define the term, then reason out loud."],
                missed_points=points,
                model_answer=_model_answer(points),
            )

        tokens = content_tokens(answer)
        def hit(point: str) -> bool:
            # Short points need one or two key terms; longer ones need a larger share.
            need = 0.3 if len(content_tokens(point)) <= 3 else 0.4
            return coverage(point, tokens) >= need

        covered = [p for p in points if hit(p)]
        missed = [p for p in points if p not in covered]
        cov = len(covered) / len(points) if points else 0.5
        behavioral = ctx.question.kind == "behavioral"
        length_factor = min(1.0, words / (90 if behavioral else 60))
        has_example = bool(re.search(r"for example|for instance|e\.g\.|such as|in my project|i built|we built|i used|we used|in my internship", answer, re.I))
        has_structure = bool(re.search(r"\b(first|second|finally|because|therefore|however|trade-?off|on the other hand|result)\b", answer, re.I))

        correctness = _clamp(2 + 8 * cov) * (0.5 if words < 12 else 1)
        depth = _clamp(10 * (0.6 * cov + 0.4 * length_factor) + (1 if has_example else 0))
        sents = sentences(answer)
        avg = words / max(1, len(sents))
        clarity = 8.0 if 8 <= avg <= 28 else 6.0
        if words < 15:
            clarity = 4.0
        clarity = _clamp(clarity + (1 if has_structure else 0))
        q_tokens = content_tokens(ctx.question.text + " " + " ".join(points))
        rel = len(tokens & q_tokens) / max(1, min(len(q_tokens), 12))
        relevance = _clamp(10 * min(1.0, rel * 1.6))

        score = round(_clamp(0.4 * correctness + 0.25 * depth + 0.15 * clarity + 0.2 * relevance), 1)
        rubric = Rubric(correctness=round(correctness, 1), depth=round(depth, 1), clarity=round(clarity, 1), relevance=round(relevance, 1))

        strengths = [f"Covered {p.rstrip('.')}" for p in covered[:2]]
        if has_example:
            strengths.append("Backed the answer with a concrete example")
        if has_structure and len(strengths) < 3:
            strengths.append("Reasoned step by step instead of listing facts")
        improvements = [f"Address {p.rstrip('.')}" for p in missed[:2]]
        if not has_example:
            improvements.append("Anchor the answer in an example from your own projects")
        if words < 35 and len(improvements) < 3:
            improvements.append("Go one level deeper: definition, how it works, trade-off, example")

        return Evaluation(
            score=score,
            rubric=rubric,
            remark=_remark(score),
            strengths=strengths[:3] or ["Stayed on topic"],
            improvements=improvements[:3],
            missed_points=missed,
            model_answer=_model_answer(points),
            follow_up_needed=bool(missed) and 3 <= score < 7.5,
            follow_up_hint=missed[0] if missed else None,
        )

    # ---------------------------------------------------------------- report
    def write_report(self, ctx: ReportContext) -> ReportNarrative:
        scored = [t for t in ctx.topic_scores if t.questions]
        if not scored:
            return ReportNarrative(
                summary="The interview ended before any answers were graded. Retake it to get a full debrief.",
                strengths=ctx.analysis_strengths[:3],
                roadmap=[RoadmapStep(title="Next session", focus="Complete a full mock interview", tasks=["Answer at least five questions", "Speak your answers out loud and time them"])],
            )
        best = max(scored, key=lambda t: t.score)
        worst = min(scored, key=lambda t: t.score)
        summary = f"You scored {ctx.overall}/100 across {sum(t.questions for t in scored)} questions for the {ctx.jd.role} role. "
        summary += f"Your strongest topic was {best.topic} ({best.score:.1f}/10)"
        summary += f", while {worst.topic} ({worst.score:.1f}/10) needs the most work. " if worst.topic != best.topic and worst.score < best.score else ". "
        if ctx.focus_areas:
            summary += f"Spend the next week on {', '.join(f.skill for f in ctx.focus_areas[:2])}, then retake the interview at a higher difficulty."
        else:
            summary += "Raise the starting difficulty next time to stretch yourself."

        strengths = [f"Confident on {t.topic} ({t.score:.1f}/10)" for t in sorted(scored, key=lambda t: -t.score) if t.score >= 7][:3]
        strengths += ctx.analysis_strengths[: max(0, 4 - len(strengths))]

        roadmap: list[RoadmapStep] = []
        day = 1
        for fa in ctx.focus_areas[:3]:
            concepts = ctx.concepts.get(fa.skill, [])
            tasks = [f"Revise {c}" for c in concepts[:2]]
            tasks.append(f"Answer three {fa.skill} questions out loud, two minutes each")
            if fa.resources:
                tasks.append(f"Work through {fa.resources[0].title}")
            roadmap.append(RoadmapStep(title=f"Days {day}-{day + 2}", focus=fa.skill, tasks=tasks))
            day += 3
        roadmap.append(
            RoadmapStep(
                title=f"Day {day}",
                focus="Full rehearsal",
                tasks=[
                    "Retake this mock interview one level harder",
                    "Structure each answer as definition, mechanism, trade-off, example",
                    "Rewrite two resume bullets with measurable outcomes",
                ],
            )
        )
        return ReportNarrative(summary=summary, strengths=strengths or ["Completed a full mock interview"], roadmap=roadmap)


def _remark(score: float) -> str:
    if score >= 8.5:
        return "Excellent, interview ready"
    if score >= 7:
        return "Solid answer, small gaps"
    if score >= 5:
        return "Right track, needs more depth"
    if score >= 3:
        return "Partial, revisit the basics"
    return "Not there yet, study this"


def _model_answer(points: list[str]) -> str:
    if not points:
        return ""
    cleaned = [p.rstrip(".") for p in points]
    return "A strong answer would cover: " + "; ".join(cleaned) + "."


def _merge(a: list[str], b: list[str]) -> list[str]:
    return a + [x for x in b if x not in a]


# ===========================================================================
# LLM engine
# ===========================================================================
class LLMEngine:
    def __init__(self, llm, fallback: HeuristicEngine, label: str):
        self.llm = llm
        self.fallback = fallback
        self.name = label
        self.fallback_count = 0
        self._runnables: dict[type, object] = {}

    def _call(self, schema: type[BaseModel], system: str, human: str):
        runnable = self._runnables.get(schema)
        if runnable is None:
            runnable = self.llm.with_structured_output(schema)
            self._runnables[schema] = runnable
        result = runnable.invoke([SystemMessage(content=system), HumanMessage(content=human)])
        if isinstance(result, dict):
            result = schema(**result)
        if result is None:
            raise ValueError("Model returned no structured output")
        return result

    def _safe(self, label: str, primary, fallback):
        try:
            return primary()
        except Exception as exc:
            self.fallback_count += 1
            log.warning("LLM call '%s' failed, using heuristic fallback: %s", label, exc)
            return fallback()

    # ---------------------------------------------------------------- parsing
    def extract_candidate(self, resume_text: str) -> CandidateProfile:
        return self._safe(
            "extract_candidate",
            lambda: self._call(CandidateProfile, prompts.EXTRACT_CANDIDATE, f"RESUME:\n{resume_text[:12000]}"),
            lambda: self.fallback.extract_candidate(resume_text),
        )

    def extract_jd(self, jd_text: str) -> JDProfile:
        return self._safe(
            "extract_jd",
            lambda: self._call(JDProfile, prompts.EXTRACT_JD, f"JOB DESCRIPTION:\n{jd_text[:8000]}"),
            lambda: self.fallback.extract_jd(jd_text),
        )

    # ----------------------------------------------------------- gap analysis
    def explain_gaps(self, ctx: GapContext) -> GapInsight:
        table = "\n".join(
            f"- {a.skill} [{a.importance}] status={a.status} confidence={a.confidence:.2f}"
            + (f" evidence({a.evidence_section}): {truncate(a.evidence or '', 160)}" if a.evidence else "")
            for a in ctx.assessments
        )
        notes = "\n".join(f"- {skill}: {', '.join(c[:4])}" for skill, c in ctx.kb_notes.items())
        human = (
            f"ROLE: {ctx.jd.role} ({ctx.jd.seniority}) at {ctx.jd.company or 'the company'}\n"
            f"CANDIDATE: {ctx.candidate.name}, {ctx.candidate.headline}\n"
            f"PROJECTS: {json.dumps([p.model_dump() for p in ctx.candidate.projects])[:2500]}\n\n"
            f"SKILL ASSESSMENT:\n{table}\n\nKNOWLEDGE BASE NOTES:\n{notes or '(none)'}"
        )

        def primary() -> GapInsight:
            draft: GapInsightDraft = self._call(GapInsightDraft, prompts.GAP_ANALYSIS, human)
            return GapInsight(
                summary=draft.summary,
                strengths=draft.strengths[:5],
                gaps=[GapItem(**g.model_dump()) for g in draft.gaps[:6]],
            )

        return self._safe("explain_gaps", primary, lambda: self.fallback.explain_gaps(ctx))

    # ------------------------------------------------------------- questions
    def generate_question(self, ctx: QuestionContext) -> QuestionDraft:
        item = ctx.item
        follow = ""
        if ctx.follow_up_of is not None:
            t = ctx.follow_up_of
            follow = (
                "\nTHIS IS A FOLLOW-UP to the previous question.\n"
                f"Previous question: {t.question.text}\nCandidate's answer: {truncate(t.answer, 1200)}\n"
                f"Missed points: {'; '.join(t.evaluation.missed_points) or 'n/a'}\n"
                f"What to probe: {t.evaluation.follow_up_hint or 'the weakest part of the answer'}\n"
            )
        project = next((p for p in ctx.candidate.projects if p.name == item.topic), None)
        human = (
            f"QUESTION TYPE: {item.kind}\nTOPIC: {item.topic}\nSKILL: {item.skill}\n"
            f"WHY THIS TOPIC: {item.rationale}\nTARGET DIFFICULTY: {ctx.difficulty}/5\n"
            f"CANDIDATE: {ctx.candidate.name}; {ctx.candidate.headline}; experience {ctx.candidate.experience_years} years\n"
            + (f"PROJECT DETAILS: {project.model_dump_json()}\n" if project else "")
            + f"\nRESUME EVIDENCE:\n{_fmt_hits(ctx.resume_hits, 3)}\n"
            f"\nKNOWLEDGE BASE REFERENCE:\n{_fmt_hits(ctx.kb_hits, 4)}\n"
            f"\nPREVIOUS QUESTIONS:\n" + ("\n".join(f"- {q}" for q in ctx.asked) or "(none)") + follow
        )
        return self._safe(
            "generate_question",
            lambda: self._call(QuestionDraft, prompts.GENERATE_QUESTION.format(role=ctx.role), human),
            lambda: self.fallback.generate_question(ctx),
        )

    # ------------------------------------------------------------ evaluation
    def evaluate_answer(self, ctx: EvaluationContext) -> Evaluation:
        q = ctx.question
        human = (
            f"ROLE: {ctx.role}\nQUESTION ({q.kind}, difficulty {q.difficulty}/5): {q.text}\n"
            f"EXPECTED POINTS:\n" + "\n".join(f"- {p}" for p in q.expected_points)
            + f"\n\nREFERENCE MATERIAL:\n{_fmt_hits(ctx.kb_hits, 3)}\n\nCANDIDATE ANSWER:\n{ctx.answer[:6000]}"
        )

        def primary() -> Evaluation:
            d: EvaluationDraft = self._call(EvaluationDraft, prompts.EVALUATE_ANSWER, human)
            r = d.rubric
            return Evaluation(
                score=round(_clamp(d.score), 1),
                rubric=Rubric(
                    correctness=_clamp(r.correctness), depth=_clamp(r.depth), clarity=_clamp(r.clarity), relevance=_clamp(r.relevance)
                ),
                remark=truncate(d.remark, 60),
                strengths=d.strengths[:3],
                improvements=d.improvements[:3],
                missed_points=d.missed_points[:5],
                model_answer=d.model_answer,
                follow_up_needed=d.follow_up_needed,
                follow_up_hint=d.follow_up_hint,
            )

        return self._safe("evaluate_answer", primary, lambda: self.fallback.evaluate_answer(ctx))

    # ---------------------------------------------------------------- report
    def write_report(self, ctx: ReportContext) -> ReportNarrative:
        if not any(t.questions for t in ctx.topic_scores):
            return self.fallback.write_report(ctx)
        transcript = "\n".join(
            f"- [{t.question.topic}, d{t.question.difficulty}] score {t.evaluation.score}/10, remark: {t.evaluation.remark}; "
            f"missed: {'; '.join(t.evaluation.missed_points[:2]) or 'none'}"
            for t in ctx.turns
        )
        human = (
            f"ROLE: {ctx.jd.role} ({ctx.jd.seniority})\nCANDIDATE: {ctx.candidate.name}\nOVERALL: {ctx.overall}/100\n\n"
            f"TOPIC SCORES:\n" + "\n".join(f"- {t.topic}: {t.score:.1f}/10 over {t.questions} question(s)" for t in ctx.topic_scores)
            + "\n\nFOCUS AREAS:\n" + "\n".join(f"- {f.skill} ({f.priority}): {f.reason}" for f in ctx.focus_areas)
            + f"\n\nRESUME STRENGTHS:\n" + "\n".join(f"- {s}" for s in ctx.analysis_strengths)
            + f"\n\nPER-QUESTION LOG:\n{transcript}"
        )
        return self._safe(
            "write_report",
            lambda: self._call(ReportNarrative, prompts.FINAL_REPORT, human),
            lambda: self.fallback.write_report(ctx),
        )


Engine = HeuristicEngine | LLMEngine
