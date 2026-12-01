# PlaceReady: AI Placement Preparation & Adaptive Interview Agent

PlaceReady reads your resume against a specific job description, works out which requirements your resume
actually proves, and then runs an adaptive mock interview on exactly those topics. Every answer is marked
against a rubric, the difficulty moves with your performance, and you finish with a debrief and a day-by-day
preparation plan.

It is built as a LangGraph multi-step agent over a ChromaDB RAG layer, served by FastAPI and a React frontend.

| Fit analysis | Marked answer | Debrief |
|---|---|---|
| ![Fit analysis](docs/screenshots/fit-analysis.png) | ![Marked answer](docs/screenshots/marked-answer.png) | ![Debrief](docs/screenshots/debrief.png) |

---

## What it does

- **Resume and JD parsing**: PDF, DOCX or TXT resumes. An LLM extracts a structured profile (skills, projects,
  experience) and splits the JD into must-have and nice-to-have skills.
- **Evidence-based skill matching (RAG)**: the resume is chunked *by section* and embedded into ChromaDB. For
  every skill the JD asks for, the agent retrieves the strongest resume evidence and grades it:
  - **Proven**: used inside a project, internship or achievement
  - **Partly shown**: only listed under Skills, or implied by a stronger skill (FastAPI work implies REST APIs)
  - **Missing**: not on the resume (with the closest related experience, if any)
- **Fit score and gap analysis**: a weighted fit score, coverage by area, prioritised gaps with curated
  learning resources (resources come from the knowledge base, never from the model, so links can't be hallucinated).
- **Personalised interview plan**: a deep-dive on your most relevant project, then partly shown skills, proven
  skills (to verify depth), missing must-haves (fundamentals only) and a behavioral round.
- **Adaptive interview (human-in-the-loop)**: the LangGraph run pauses with `interrupt()` while you answer and
  resumes with `Command(resume=...)`.
  - Score 8+ moves you up a level, 4 or below moves you down.
  - Half-right answers earn one probing follow-up (spare slots are reserved for this).
  - Every question is grounded in retrieved resume chunks and knowledge-base notes, shown under *Why this question*.
- **Rubric evaluation**: correctness, depth, clarity and relevance, plus strengths, improvements, missed points and
  a model answer.
- **Debrief**: overall score, score by question and topic, focus areas, a day-by-day roadmap, the full transcript,
  PDF and Markdown export, and one-click retake.
- **Voice answers**: dictate answers with the browser's speech recognition (Chrome, Edge, Safari).
- **Runs anywhere**: Groq, Gemini, OpenAI, Claude or a local Ollama model. With no API key it runs in **demo mode**
  with a deterministic engine, and in LLM mode every call falls back to that engine if the provider fails.

---

## Architecture

```mermaid
flowchart LR
  subgraph Frontend [React + Vite + Tailwind]
    UI[Setup / Fit analysis / Interview / Debrief]
  end

  subgraph Backend [FastAPI]
    API[REST + Server-Sent Events]
    AG[Analysis graph<br/>LangGraph]
    IG[Interview graph<br/>LangGraph + checkpointer]
    ENG[Engine<br/>LLM with structured output<br/>heuristic fallback]
  end

  subgraph RAG [ChromaDB]
    KB[(Knowledge base<br/>46 skills, 188 docs)]
    DOCS[(Resume + JD chunks<br/>per session)]
  end

  LLM{{Groq / Gemini / OpenAI / Claude / Ollama}}

  UI -- upload, answers --> API
  API -- SSE progress --> UI
  API --> AG & IG
  AG & IG --> ENG --> LLM
  AG & IG <--> KB & DOCS
```

### Analysis graph

```mermaid
flowchart LR
  S((start)) --> ingest
  ingest --> parse_resume & parse_jd
  parse_resume & parse_jd --> match_skills
  match_skills --> analyze_gaps --> plan_interview --> E((end))
```

`parse_resume` and `parse_jd` run in parallel. Each node's completion is streamed to the browser over SSE, which
drives the live pipeline view.

### Interview graph

```mermaid
flowchart LR
  S((start)) --> ask --> wait_for_answer --> grade
  grade -- next topic or follow-up --> ask
  grade -- done or ended early --> report --> E((end))
```

`wait_for_answer` calls `interrupt()`. State is checkpointed per session (`thread_id`), so the HTTP layer can
resume the same run when the answer arrives.

### Where RAG is used

| Step | Query | Collection | Purpose |
|---|---|---|---|
| Skill matching | skill name + key concepts | resume chunks | find and grade evidence per JD skill |
| Gap analysis | missing or partial skill | knowledge base | concepts and curated resources |
| Question generation | plan topic + skill | resume chunks + knowledge base | ground questions in your projects and accurate material |
| Evaluation | question + skill | knowledge base | reference material for marking |

---

## Quick start

### 1. Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp ../.env.example ../.env                            # add one API key, or leave empty for demo mode
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite proxies `/api` to the backend.

### Docker

```bash
cp .env.example .env    # add a key (optional)
docker compose up --build
```

Open http://localhost:8080.

### Single-port deployment

`npm run build` in `frontend/`, then start the backend: if `frontend/dist` exists, FastAPI serves the app too
(handy for Render, Railway or a VM).

---

## Configuration

All settings are environment variables (see `.env.example`).

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `auto` | `auto` picks the first key it finds; `demo` forces the offline engine |
| `GROQ_API_KEY`, `GROQ_MODEL` | `openai/gpt-oss-120b` | free tier, very fast |
| `GOOGLE_API_KEY`, `GOOGLE_MODEL` | `gemini-3.5-flash` | free tier |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL` | `gpt-5-mini` | any OpenAI-compatible endpoint works |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | `claude-haiku-5-5` | |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | `llama3.1` | fully local |
| `LLM_TEMPERATURE` | provider default | leave unset for reasoning models that only allow the default |
| `EMBEDDING_PROVIDER` | `auto` | `local` (MiniLM ONNX on CPU), `openai`, `google`, `ollama`, `hash` |

Model names change often. If a provider rejects a model, set the current model id in `.env`.

Collections are namespaced by embedding model, so switching embedding providers never mixes vector sizes.

---

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health` | provider, embeddings, knowledge-base stats |
| `GET` | `/api/samples` | sample resume and job descriptions |
| `POST` | `/api/sessions` | multipart: `resume_file` or `resume_text`, `jd_text`, `settings` (JSON) |
| `GET` | `/api/sessions/{id}/analysis/stream` | SSE: `start`, `node` (per graph node), `result`, `error` |
| `POST` | `/api/sessions/{id}/interview/start` | first question (`?restart=true` to retake) |
| `POST` | `/api/sessions/{id}/interview/respond` | `{action: answer \| skip \| end, text, time_taken}` |
| `GET` | `/api/sessions/{id}/interview` | current interview state |
| `GET` | `/api/sessions/{id}/report` | debrief, transcript and analysis |

---

## Project structure

```
backend/
  app/
    main.py                  FastAPI app, CORS, optional static frontend
    config.py                settings and provider auto-detection
    schemas.py               Pydantic models shared by graphs, engines and API
    api/routes.py            REST + SSE endpoints, interrupt/resume handling
    graphs/analysis.py       analysis graph, evidence grading, fit score, interview planner
    graphs/interview.py      adaptive interview graph, report builder
    services/engine.py       LLMEngine (structured outputs) + HeuristicEngine (offline/fallback)
    services/prompts.py      all prompts
    services/skills.py       skill taxonomy: alias matching and normalisation
    rag/vectorstore.py       ChromaDB collections, seeding, retrieval
    rag/chunking.py          section-aware chunking for resumes and JDs
    core/llm.py              provider factory
    core/embeddings.py       embedding providers
  data/knowledge_base/skills.json   curated corpus: concepts, graded questions, resources
  data/samples/                     sample resume and three job descriptions
  tests/                            9 tests: end-to-end (demo mode), fake LLM, vector-store recovery
frontend/
  src/pages/                 Home, Analysis, Interview, Report
  src/components/            layout, examiner's mark, charts, status tags
  src/hooks/useSpeech.ts     voice dictation and stopwatch
  src/lib/                   typed API client and SSE subscription
```

---

## Tests

```bash
cd backend
LLM_PROVIDER=demo EMBEDDING_PROVIDER=hash pytest -q
```

The suite runs the full flow over HTTP (upload, streamed analysis, a complete adaptive interview including a
skip, early exit, retake) and checks the LLM path with a fake model, including per-call fallback when the
provider fails. A third test file simulates a broken ChromaDB index and checks that it is rebuilt
automatically. CI runs the tests and the frontend build on every push.

---

## Extending it

- Add skills, questions or resources in `backend/data/knowledge_base/skills.json`; the collection re-indexes
  automatically when the file changes.
- Swap `InMemorySaver` for `langgraph-checkpoint-sqlite` or Postgres to keep interviews across server restarts.
- Add company-specific question banks as another Chroma collection and filter by company in `ask`.

---

## Resume bullets for this project

- Built an AI placement-prep agent with **LangGraph** and **ChromaDB** that grades resume evidence for every
  job-description skill via section-aware RAG, producing a weighted fit score and prioritised skill gaps.
- Designed a **human-in-the-loop adaptive interview graph** (interrupt/resume with checkpointing) that generates
  grounded questions, evaluates answers on a 4-part rubric with structured LLM outputs, adjusts difficulty and
  asks follow-ups on partial answers.
- Shipped a **FastAPI + React** app with SSE-streamed agent progress, voice answers, provider-agnostic LLMs
  (Groq, Gemini, OpenAI, Claude, Ollama) with automatic fallback, Docker deployment and CI-tested end-to-end flows.
