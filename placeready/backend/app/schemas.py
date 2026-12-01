"""Domain and API models shared by the graphs, the engines and the HTTP layer."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Importance = Literal["required", "preferred"]
MatchStatus = Literal["matched", "partial", "missing"]
QuestionKind = Literal["technical", "project", "behavioral"]
Priority = Literal["high", "medium", "low"]
InterviewMode = Literal["technical", "mixed", "behavioral"]


# --------------------------------------------------------------------------
# Profiles extracted from documents
# --------------------------------------------------------------------------
class Project(BaseModel):
    name: str
    description: str = ""
    tech: list[str] = Field(default_factory=list)


class CandidateProfile(BaseModel):
    name: str = "Candidate"
    headline: str = ""
    education: list[str] = Field(default_factory=list)
    experience_years: float = 0
    skills: list[str] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    experience: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)


class JDProfile(BaseModel):
    role: str = "Software Engineer"
    company: str | None = None
    seniority: Literal["intern", "entry", "mid", "senior"] = "entry"
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Retrieval
# --------------------------------------------------------------------------
class Source(BaseModel):
    type: Literal["resume", "jd", "knowledge_base"]
    title: str
    snippet: str
    score: float = 0.0


class Resource(BaseModel):
    title: str
    url: str | None = None
    type: str = "docs"


# --------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------
class SkillAssessment(BaseModel):
    skill: str
    skill_id: str | None = None
    category: str = "Other"
    importance: Importance = "required"
    status: MatchStatus = "missing"
    confidence: float = 0.0
    evidence: str | None = None
    evidence_section: str | None = None


class GapItem(BaseModel):
    skill: str
    priority: Priority = "medium"
    why_it_matters: str = ""
    how_to_close: str = ""
    resources: list[Resource] = Field(default_factory=list)


class GapInsight(BaseModel):
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    gaps: list[GapItem] = Field(default_factory=list)


class CategoryCoverage(BaseModel):
    category: str
    coverage: float  # 0..100
    required: int
    matched: int


class PlanItem(BaseModel):
    id: str
    topic: str
    skill: str
    skill_id: str | None = None
    category: str = "Other"
    kind: QuestionKind = "technical"
    difficulty: int = 2
    rationale: str = ""


class AnalysisResult(BaseModel):
    candidate: CandidateProfile
    jd: JDProfile
    assessments: list[SkillAssessment]
    fit_score: int
    semantic_alignment: float
    categories: list[CategoryCoverage]
    insight: GapInsight
    plan: list[PlanItem]
    engine: str


# --------------------------------------------------------------------------
# Interview
# --------------------------------------------------------------------------
class Question(BaseModel):
    id: str
    plan_id: str
    text: str
    topic: str
    skill: str
    kind: QuestionKind = "technical"
    difficulty: int = 2
    is_follow_up: bool = False
    expected_points: list[str] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)


class Rubric(BaseModel):
    correctness: float = 0
    depth: float = 0
    clarity: float = 0
    relevance: float = 0


class Evaluation(BaseModel):
    score: float = Field(0, ge=0, le=10)
    rubric: Rubric = Field(default_factory=Rubric)
    remark: str = ""  # a short examiner-style margin note
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    missed_points: list[str] = Field(default_factory=list)
    model_answer: str = ""
    follow_up_needed: bool = False
    follow_up_hint: str | None = None


class Turn(BaseModel):
    question: Question
    answer: str
    action: Literal["answer", "skip"] = "answer"
    time_taken: int = 0
    evaluation: Evaluation
    difficulty_before: int
    difficulty_after: int


class TopicScore(BaseModel):
    topic: str
    skill: str
    kind: QuestionKind
    score: float
    questions: int


class RoadmapStep(BaseModel):
    title: str
    focus: str
    tasks: list[str] = Field(default_factory=list)


class FocusArea(BaseModel):
    skill: str
    priority: Priority
    reason: str
    resources: list[Resource] = Field(default_factory=list)


class Report(BaseModel):
    overall_score: int  # 0..100
    readiness: str
    summary: str
    strengths: list[str]
    focus_areas: list[FocusArea]
    topic_scores: list[TopicScore]
    roadmap: list[RoadmapStep]
    difficulty_trace: list[int]
    score_trace: list[float]
    answered: int
    skipped: int
    avg_time_seconds: int


# --------------------------------------------------------------------------
# API payloads
# --------------------------------------------------------------------------
class SessionSettings(BaseModel):
    num_questions: int = Field(6, ge=3, le=12)
    mode: InterviewMode = "mixed"
    start_difficulty: Literal["auto", "1", "2", "3", "4", "5"] = "auto"


class RespondRequest(BaseModel):
    action: Literal["answer", "skip", "end"] = "answer"
    text: str = ""
    time_taken: int = 0


class InterviewProgress(BaseModel):
    asked: int
    total: int
    difficulty: int


class InterviewState(BaseModel):
    status: Literal["not_started", "in_progress", "completed"]
    question: Question | None = None
    last_turn: Turn | None = None
    progress: InterviewProgress
    turns: list[Turn] = Field(default_factory=list)
    report: Report | None = None
