import type {
  AnalysisResult,
  Health,
  InterviewState,
  Report,
  Sample,
  SessionData,
  SessionSettings,
  SessionSummary,
  Turn,
} from "./types";

const BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, init);
  } catch {
    throw new ApiError("Can't reach the PlaceReady server. Check that the backend is running on port 8000.", 0);
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* keep the generic message */
    }
    throw new ApiError(message, res.status);
  }
  return res.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => request<Health>("/api/health"),
  samples: () => request<Sample[]>("/api/samples"),
  sessions: () => request<SessionSummary[]>("/api/sessions"),
  session: (id: string) => request<SessionData>(`/api/sessions/${id}`),

  createSession(input: { resumeFile?: File | null; resumeText?: string; jdText: string; settings: SessionSettings }) {
    const form = new FormData();
    if (input.resumeFile) form.append("resume_file", input.resumeFile);
    else if (input.resumeText) form.append("resume_text", input.resumeText);
    form.append("jd_text", input.jdText);
    form.append("settings", JSON.stringify(input.settings));
    return request<{ id: string }>("/api/sessions", { method: "POST", body: form });
  },

  interview: (id: string) => request<InterviewState>(`/api/sessions/${id}/interview`),
  startInterview: (id: string, restart = false) =>
    request<InterviewState>(`/api/sessions/${id}/interview/start${restart ? "?restart=true" : ""}`, { method: "POST" }),
  respond: (id: string, body: { action: "answer" | "skip" | "end"; text?: string; time_taken?: number }) =>
    request<InterviewState>(`/api/sessions/${id}/interview/respond`, json(body)),
  report: (id: string) =>
    request<{ report: Report; turns: Turn[]; analysis: AnalysisResult | null }>(`/api/sessions/${id}/report`),
};

export interface AnalysisHandlers {
  onStart?: (nodes: string[]) => void;
  onNode: (node: string, summary: string) => void;
  onResult: (result: AnalysisResult) => void;
  onError: (message: string) => void;
}

/** Subscribe to the LangGraph analysis run over Server-Sent Events. */
export function streamAnalysis(id: string, handlers: AnalysisHandlers): () => void {
  const source = new EventSource(`${BASE}/api/sessions/${id}/analysis/stream`);
  let finished = false;
  source.addEventListener("start", (e) => handlers.onStart?.(JSON.parse((e as MessageEvent).data).nodes));
  source.addEventListener("node", (e) => {
    const d = JSON.parse((e as MessageEvent).data);
    handlers.onNode(d.node, d.summary);
  });
  source.addEventListener("result", (e) => {
    finished = true;
    source.close();
    handlers.onResult(JSON.parse((e as MessageEvent).data));
  });
  source.addEventListener("error", (e) => {
    const data = (e as MessageEvent).data;
    if (finished) return;
    finished = true;
    source.close();
    handlers.onError(data ? JSON.parse(data).message : "Lost connection to the analysis stream. Refresh to try again.");
  });
  return () => {
    finished = true;
    source.close();
  };
}
