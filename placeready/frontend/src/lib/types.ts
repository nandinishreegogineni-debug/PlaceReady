export type MatchStatus = "matched" | "partial" | "missing";
export type Priority = "high" | "medium" | "low";
export type QuestionKind = "technical" | "project" | "behavioral";
export type InterviewMode = "technical" | "mixed" | "behavioral";

export interface Project {
  name: string;
  description: string;
  tech: string[];
}

export interface CandidateProfile {
  name: string;
  headline: string;
  education: string[];
  experience_years: number;
  skills: string[];
  projects: Project[];
  experience: string[];
  achievements: string[];
}

export interface JDProfile {
  role: string;
  company: string | null;
  seniority: "intern" | "entry" | "mid" | "senior";
  required_skills: string[];
  preferred_skills: string[];
  responsibilities: string[];
}

export interface Resource {
  title: string;
  url: string | null;
  type: string;
}

export interface SkillAssessment {
  skill: string;
  skill_id: string | null;
  category: string;
  importance: "required" | "preferred";
  status: MatchStatus;
  confidence: number;
  evidence: string | null;
  evidence_section: string | null;
}

export interface GapItem {
  skill: string;
  priority: Priority;
  why_it_matters: string;
  how_to_close: string;
  resources: Resource[];
}

export interface CategoryCoverage {
  category: string;
  coverage: number;
  required: number;
  matched: number;
}

export interface PlanItem {
  id: string;
  topic: string;
  skill: string;
  skill_id: string | null;
  category: string;
  kind: QuestionKind;
  difficulty: number;
  rationale: string;
}

export interface AnalysisResult {
  candidate: CandidateProfile;
  jd: JDProfile;
  assessments: SkillAssessment[];
  fit_score: number;
  semantic_alignment: number;
  categories: CategoryCoverage[];
  insight: { summary: string; strengths: string[]; gaps: GapItem[] };
  plan: PlanItem[];
  engine: string;
}

export interface Source {
  type: "resume" | "jd" | "knowledge_base";
  title: string;
  snippet: string;
  score: number;
}

export interface Question {
  id: string;
  plan_id: string;
  text: string;
  topic: string;
  skill: string;
  kind: QuestionKind;
  difficulty: number;
  is_follow_up: boolean;
  expected_points: string[];
  sources: Source[];
}

export interface Rubric {
  correctness: number;
  depth: number;
  clarity: number;
  relevance: number;
}

export interface Evaluation {
  score: number;
  rubric: Rubric;
  remark: string;
  strengths: string[];
  improvements: string[];
  missed_points: string[];
  model_answer: string;
  follow_up_needed: boolean;
  follow_up_hint: string | null;
}

export interface Turn {
  question: Question;
  answer: string;
  action: "answer" | "skip";
  time_taken: number;
  evaluation: Evaluation;
  difficulty_before: number;
  difficulty_after: number;
}

export interface TopicScore {
  topic: string;
  skill: string;
  kind: QuestionKind;
  score: number;
  questions: number;
}

export interface Report {
  overall_score: number;
  readiness: string;
  summary: string;
  strengths: string[];
  focus_areas: { skill: string; priority: Priority; reason: string; resources: Resource[] }[];
  topic_scores: TopicScore[];
  roadmap: { title: string; focus: string; tasks: string[] }[];
  difficulty_trace: number[];
  score_trace: number[];
  answered: number;
  skipped: number;
  avg_time_seconds: number;
}

export interface InterviewState {
  status: "not_started" | "in_progress" | "completed";
  question: Question | null;
  last_turn: Turn | null;
  progress: { asked: number; total: number; difficulty: number };
  turns: Turn[];
  report: Report | null;
}

export interface SessionSettings {
  num_questions: number;
  mode: InterviewMode;
  start_difficulty: "auto" | "1" | "2" | "3" | "4" | "5";
}

export interface SessionData {
  id: string;
  created_at: string;
  status: "created" | "analyzing" | "analyzed" | "interviewing" | "completed" | "failed";
  resume_filename: string | null;
  jd_text: string;
  settings: SessionSettings;
  analysis: AnalysisResult | null;
  report: Report | null;
  turns: Turn[];
  error: string | null;
}

export interface SessionSummary {
  id: string;
  created_at: string;
  status: SessionData["status"];
  candidate: string | null;
  role: string | null;
  fit_score: number | null;
  overall_score: number | null;
}

export interface Health {
  status: string;
  llm: { provider: string; model: string | null; mode: "demo" | "llm"; fallbacks: number };
  embeddings: string;
  knowledge_base: { skills: number; knowledge_base_documents: number; session_chunks: number };
}

export interface Sample {
  id: string;
  kind: "resume" | "jd";
  title: string;
  text: string;
}
