"""LLM-engine plumbing: prompts, structured outputs and per-call fallback.

A fake chat model stands in for the provider, so these run offline.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.schemas import CandidateProfile, JDProfile, Project, RoadmapStep, Rubric
from app.services.engine import EvaluationDraft, GapDraft, GapInsightDraft, QuestionDraft, ReportNarrative

DATA = Path(__file__).resolve().parents[1] / "data"

FAKES = {
    "CandidateProfile": CandidateProfile(
        name="Ananya Iyer",
        headline="Final-year CSE student",
        skills=["Python", "LangGraph", "ChromaDB", "RAG", "FastAPI", "Docker"],
        projects=[Project(name="Interview Agent", description="RAG interview coach", tech=["LangGraph", "ChromaDB", "FastAPI"])],
    ),
    "JDProfile": JDProfile(role="AI Engineer", company="Nimbus", seniority="entry",
                           required_skills=["Python", "RAG", "Kubernetes"], preferred_skills=["MLflow"]),
    "GapInsightDraft": GapInsightDraft(summary="You are close.", strengths=["Strong RAG project"],
                                       gaps=[GapDraft(skill="Kubernetes", priority="high", why_it_matters="Deploys.", how_to_close="Do the tutorial.")]),
    "QuestionDraft": QuestionDraft(text="How would you evaluate retrieval quality in your agent?", expected_points=["recall@k", "faithfulness"]),
    "EvaluationDraft": EvaluationDraft(score=8.6, rubric=Rubric(correctness=9, depth=8, clarity=8, relevance=9), remark="Crisp and correct",
                                       strengths=["Named recall@k"], improvements=["Mention faithfulness"], missed_points=[],
                                       model_answer="Measure recall@k...", follow_up_needed=False),
    "ReportNarrative": ReportNarrative(summary="Good session.", strengths=["RAG depth"],
                                       roadmap=[RoadmapStep(title="Days 1-3", focus="Kubernetes", tasks=["Basics tutorial"])]),
}


class FakeLLM:
    def __init__(self, fail_on: set[str] | None = None):
        self.fail_on = fail_on or set()
        self.calls: list[str] = []

    def with_structured_output(self, schema):
        outer = self

        class Runnable:
            def invoke(self, messages):
                outer.calls.append(schema.__name__)
                assert messages[0].content and messages[1].content  # system + human prompts are filled
                if schema.__name__ in outer.fail_on:
                    raise RuntimeError("provider timeout")
                return FAKES[schema.__name__].model_dump()  # some providers return dicts

        return Runnable()


@pytest.fixture()
def client_with(tmp_path, monkeypatch):
    def make(fake: FakeLLM):
        monkeypatch.setenv("LLM_PROVIDER", "demo")
        monkeypatch.setenv("EMBEDDING_PROVIDER", "hash")
        monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "chroma"))
        monkeypatch.setenv("SESSIONS_DIR", str(tmp_path / "sessions"))
        from app.config import get_settings

        get_settings.cache_clear()
        import app.services.container as container

        monkeypatch.setattr(container, "build_chat_model", lambda settings: fake)
        from fastapi.testclient import TestClient

        from app.main import app

        return TestClient(app)

    return make


def run_session(c) -> tuple[dict, dict]:
    resume = (DATA / "samples" / "resume_ananya.txt").read_text()
    jd = (DATA / "samples" / "jd_genai_engineer.txt").read_text()
    sid = c.post("/api/sessions", data={"resume_text": resume, "jd_text": jd, "settings": json.dumps({"num_questions": 4})}).json()["id"]
    text = c.get(f"/api/sessions/{sid}/analysis/stream").text
    result = json.loads(text.strip().split("\n\n")[-1].split("data: ", 1)[1])
    state = c.post(f"/api/sessions/{sid}/interview/start").json()
    while state["status"] != "completed":
        state = c.post(f"/api/sessions/{sid}/interview/respond", json={"action": "answer", "text": "Recall at k and faithfulness checks."}).json()
    return result, state


def test_llm_engine_end_to_end(client_with):
    fake = FakeLLM()
    with client_with(fake) as c:
        result, state = run_session(c)
    assert result["candidate"]["name"] == "Ananya Iyer"
    assert result["jd"]["role"] == "AI Engineer"
    kube = next(g for g in result["insight"]["gaps"] if g["skill"] == "Kubernetes")
    assert kube["resources"], "curated resources are attached to LLM gaps"
    assert state["turns"][0]["question"]["text"].startswith("How would you evaluate")
    assert state["turns"][0]["evaluation"]["score"] == 8.6
    assert state["turns"][0]["difficulty_after"] == state["turns"][0]["difficulty_before"] + 1
    assert state["report"]["summary"] == "Good session."
    assert {"CandidateProfile", "JDProfile", "GapInsightDraft", "QuestionDraft", "EvaluationDraft", "ReportNarrative"} <= set(fake.calls)


def test_llm_failures_fall_back_to_heuristics(client_with):
    fake = FakeLLM(fail_on={"EvaluationDraft", "QuestionDraft", "JDProfile"})
    with client_with(fake) as c:
        result, state = run_session(c)
        health = c.get("/api/health").json()
    assert result["jd"]["required_skills"], "heuristic JD parsing took over"
    assert all(0 <= t["evaluation"]["score"] <= 10 for t in state["turns"])
    assert state["report"] is not None
    assert health["llm"]["fallbacks"] > 0
