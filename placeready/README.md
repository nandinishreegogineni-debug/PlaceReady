# PlaceReady: AI Placement Preparation & Adaptive Interview Agent

An AI interview coach for a specific job. Upload your resume and a job description: PlaceReady finds which
requirements your resume actually proves, runs an adaptive mock interview on the gaps, and gives you a scored
debrief with a study plan.

| Fit analysis | Marked answer | Debrief |
|---|---|---|
| ![Fit analysis](docs/screenshots/fit-analysis.png) | ![Marked answer](docs/screenshots/marked-answer.png) | ![Debrief](docs/screenshots/debrief.png) |

## Features

- **Resume vs JD analysis**: RAG over section-chunked resumes in ChromaDB grades every required skill as
  proven, partly shown or missing, with a fit score and prioritised gaps.
- **Adaptive interview**: a LangGraph workflow asks questions grounded in your projects and gaps, adjusts
  difficulty after each answer and asks follow-ups on half-right answers.
- **Rubric feedback**: score, strengths, missed points and a model answer for every question.
- **Debrief**: overall score, focus areas, curated resources and a day-by-day plan.
- **Works with** Groq, Gemini, OpenAI, Claude or Ollama, and runs in an offline demo mode with no API key.

## Tech stack

LangGraph, LangChain, ChromaDB, FastAPI, React, TypeScript, Tailwind CSS, Docker

## Quick start

```bash
# 1. Configuration: copy and add one API key (optional)
cp .env.example .env

# 2. Backend
cd backend
python -m venv .venv
.venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Or run everything with `docker compose up --build` and open http://localhost:8080.
