"""End-to-end tests in offline demo mode (no API keys, hashing embeddings)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("placeready")
    os.environ.update(
        LLM_PROVIDER="demo",
        EMBEDDING_PROVIDER="hash",
        CHROMA_DIR=str(tmp / "chroma"),
        SESSIONS_DIR=str(tmp / "sessions"),
    )
    from app.config import get_settings

    get_settings.cache_clear()
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


def read_sse(response) -> list[tuple[str, dict]]:
    events = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def create_session(client, jd_file="jd_genai_engineer.txt", **settings) -> str:
    resume = (DATA / "samples" / "resume_ananya.txt").read_text()
    jd = (DATA / "samples" / jd_file).read_text()
    res = client.post(
        "/api/sessions",
        data={"resume_text": resume, "jd_text": jd, "settings": json.dumps({"num_questions": 6, **settings})},
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_health_and_samples(client):
    health = client.get("/api/health").json()
    assert health["llm"]["mode"] == "demo"
    assert health["knowledge_base"]["skills"] >= 40
    samples = client.get("/api/samples").json()
    assert {s["kind"] for s in samples} == {"resume", "jd"}


def test_rejects_short_inputs(client):
    res = client.post("/api/sessions", data={"resume_text": "too short", "jd_text": "x" * 100})
    assert res.status_code == 422


def test_full_flow(client):
    sid = create_session(client)

    with client.stream("GET", f"/api/sessions/{sid}/analysis/stream") as res:
        res.read()
        events = read_sse(res)
    names = [e for e, _ in events]
    assert names[0] == "start" and names[-1] == "result", names
    nodes = [d["node"] for e, d in events if e == "node"]
    assert set(nodes) == {"ingest", "parse_resume", "parse_jd", "match_skills", "analyze_gaps", "plan_interview"}

    result = events[-1][1]
    assert 0 <= result["fit_score"] <= 100
    statuses = {a["skill"]: a["status"] for a in result["assessments"]}
    assert statuses["Retrieval-Augmented Generation"] == "matched"
    assert statuses["Python"] == "matched"
    assert statuses["Kubernetes"] == "missing"
    assert result["plan"][0]["kind"] == "project"
    assert any(g["resources"] for g in result["insight"]["gaps"])

    state = client.post(f"/api/sessions/{sid}/interview/start").json()
    assert state["status"] == "in_progress"
    first = state["question"]
    assert first and first["text"] and first["sources"]

    # Re-calling start is idempotent while the interview is running.
    again = client.post(f"/api/sessions/{sid}/interview/start").json()
    assert again["question"]["id"] == first["id"]

    strong = (
        "I built the RAG pipeline myself: we load and chunk documents, embed chunks and store them in a vector "
        "database (ChromaDB), embed the query and retrieve the top-k similar chunks, then insert the retrieved "
        "context into the prompt for the LLM. For example in my project the architecture had a LangGraph workflow, "
        "my role was the retrieval layer, and the outcome was a 60% faster lookup because of better chunking."
    )
    seen = 0
    while state["status"] != "completed":
        seen += 1
        assert seen <= 12, "interview did not terminate"
        action = "skip" if seen == 3 else "answer"
        state = client.post(
            f"/api/sessions/{sid}/interview/respond",
            json={"action": action, "text": strong if seen % 2 else "Not sure, maybe caching?", "time_taken": 42},
        ).json()
        assert state["last_turn"] is not None
        evaluation = state["last_turn"]["evaluation"]
        assert 0 <= evaluation["score"] <= 10

    assert seen <= 6
    report = client.get(f"/api/sessions/{sid}/report").json()["report"]
    assert 0 <= report["overall_score"] <= 100
    assert report["roadmap"] and report["topic_scores"]
    assert report["skipped"] == 1
    assert len(report["difficulty_trace"]) == seen


def test_end_early_and_restart(client):
    sid = create_session(client, jd_file="jd_fullstack.txt", mode="technical")
    with client.stream("GET", f"/api/sessions/{sid}/analysis/stream") as res:
        res.read()
    client.post(f"/api/sessions/{sid}/interview/start")
    client.post(f"/api/sessions/{sid}/interview/respond", json={"action": "answer", "text": "A closure captures variables from its lexical scope, for example a counter function."})
    state = client.post(f"/api/sessions/{sid}/interview/respond", json={"action": "end"}).json()
    assert state["status"] == "completed"
    assert state["report"]["answered"] == 1

    restarted = client.post(f"/api/sessions/{sid}/interview/start?restart=true").json()
    assert restarted["status"] == "in_progress" and restarted["progress"]["asked"] == 1


def test_parsing_and_taxonomy():
    from app.services.skills import SkillTaxonomy

    tax = SkillTaxonomy(DATA / "knowledge_base" / "skills.json")
    assert tax.normalize("ReactJS").id == "react"
    assert tax.normalize("Pinecone").id == "vector_databases"
    found = tax.find_in_text("Java and JavaScript with node.js and C++")
    assert {"java", "javascript", "nodejs", "cpp"} <= set(found)
    assert "data_visualization" not in tax.find_in_text("Excellent SQL skills")
