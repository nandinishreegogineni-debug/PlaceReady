import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../lib/api";
import type { Health } from "../lib/types";

type Step = "setup" | "analysis" | "interview" | "report";

const STEPS: { key: Exclude<Step, "setup">; label: string }[] = [
  { key: "analysis", label: "Fit analysis" },
  { key: "interview", label: "Interview" },
  { key: "report", label: "Debrief" },
];

let healthCache: Promise<Health> | null = null;

function useHealth() {
  const [health, setHealth] = useState<Health | null>(null);
  useEffect(() => {
    healthCache ??= api.health();
    healthCache.then(setHealth).catch(() => {
      healthCache = null;
    });
  }, []);
  return health;
}

export function Layout({ step, children, reached = 0 }: { step: Step; children: ReactNode; reached?: number }) {
  const { id } = useParams();
  const health = useHealth();
  const current = STEPS.findIndex((s) => s.key === step);

  return (
    <div className="min-h-dvh">
      <header className="no-print border-b border-rule bg-sheet/80 backdrop-blur supports-[backdrop-filter]:bg-sheet/70 sticky top-0 z-30">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-6 px-5">
          <Link to="/" className="flex items-center gap-2.5 font-semibold tracking-[-0.02em] text-ink text-[1.15rem]">
            <img src="/favicon.svg" alt="" className="h-7 w-7" />
            PlaceReady
          </Link>

          {id && step !== "setup" ? (
            <nav aria-label="Progress" className="hidden sm:block">
              <ol className="flex items-center gap-1 text-sm">
                {STEPS.map((s, i) => {
                  const state = i === current ? "current" : i <= Math.max(current, reached) ? "done" : "todo";
                  const inner = (
                    <>
                      <span
                        className={`grid h-5 w-5 place-items-center rounded-full text-[0.7rem] font-bold ${
                          state === "current" ? "bg-ink text-white" : state === "done" ? "bg-blue-wash text-blue" : "bg-paper text-ink-faint"
                        }`}
                      >
                        {i + 1}
                      </span>
                      {s.label}
                    </>
                  );
                  return (
                    <li key={s.key} className="flex items-center gap-1">
                      {i > 0 && <span className="mx-1 h-px w-5 bg-rule-strong" aria-hidden />}
                      {state === "todo" ? (
                        <span className="flex items-center gap-2 px-2 py-1 text-ink-faint">{inner}</span>
                      ) : (
                        <Link
                          to={`/session/${id}/${s.key}`}
                          aria-current={state === "current" ? "step" : undefined}
                          className={`flex items-center gap-2 rounded-md px-2 py-1 ${state === "current" ? "font-semibold text-ink" : "text-ink-soft hover:text-ink"}`}
                        >
                          {inner}
                        </Link>
                      )}
                    </li>
                  );
                })}
              </ol>
            </nav>
          ) : (
            <span className="hidden sm:block">
              <EngineLabel health={health} />
            </span>
          )}
          {id && step !== "setup" && (
            <span className="text-sm text-ink-soft sm:hidden">
              Step {current + 1} of 3: {STEPS[current]?.label}
            </span>
          )}
        </div>
      </header>
      <main>{children}</main>
      <footer className="no-print mx-auto mt-24 flex max-w-6xl flex-wrap items-center justify-between gap-3 border-t border-rule px-5 py-6 text-sm text-ink-faint">
        <span>PlaceReady: resume and job-description analysis with an adaptive mock interviewer.</span>
        <EngineLabel health={health} />
      </footer>
    </div>
  );
}

function EngineLabel({ health }: { health: Health | null }) {
  if (!health) return <span className="text-sm text-ink-faint" />;
  const demo = health.llm.mode === "demo";
  return (
    <span className="flex items-center gap-2 text-sm text-ink-soft" title={`Embeddings: ${health.embeddings}`}>
      <span className={`h-2 w-2 rounded-full ${demo ? "bg-warn" : "bg-good"}`} aria-hidden />
      {demo ? "Demo engine (no API key set)" : `${providerName(health.llm.provider)}, ${health.llm.model}`}
    </span>
  );
}

function providerName(p: string) {
  return { openai: "OpenAI", groq: "Groq", google: "Gemini", anthropic: "Claude", ollama: "Ollama" }[p] ?? p;
}
