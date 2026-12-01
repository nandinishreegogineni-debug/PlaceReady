import { BookOpen, Check, ChevronDown, FileText, Mic, MicOff, Plus, SkipForward } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Layout } from "../components/Layout";
import { Dots, ErrorNote, kindLabel, Mark, Pips, Remark } from "../components/ui";
import { mmss, useSpeech, useStopwatch } from "../hooks/useSpeech";
import { api } from "../lib/api";
import type { InterviewState, PlanItem, Question, SessionData, Turn } from "../lib/types";

type Phase = "loading" | "answering" | "grading" | "graded";

export default function Interview() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [session, setSession] = useState<SessionData | null>(null);
  const [state, setState] = useState<InterviewState | null>(null);
  const [question, setQuestion] = useState<Question | null>(null);
  const [graded, setGraded] = useState<Turn | null>(null);
  const [phase, setPhase] = useState<Phase>("loading");
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const textarea = useRef<HTMLTextAreaElement>(null);

  const elapsed = useStopwatch(question?.id, phase === "answering");
  const speech = useSpeech(
    useCallback((text: string) => setAnswer((a) => (a && !a.endsWith(" ") ? `${a} ${text}` : a + text)), []),
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const s = await api.session(id);
        if (cancelled) return;
        setSession(s);
        if (!s.analysis) {
          navigate(`/session/${id}/analysis`, { replace: true });
          return;
        }
        let st = await api.interview(id);
        if (st.status === "not_started") st = await api.startInterview(id);
        if (cancelled) return;
        if (st.status === "completed") {
          navigate(`/session/${id}/report`, { replace: true });
          return;
        }
        setState(st);
        setQuestion(st.question);
        setPhase("answering");
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [id, navigate]);

  useEffect(() => {
    if (phase === "answering") textarea.current?.focus();
  }, [phase, question?.id]);

  async function send(action: "answer" | "skip" | "end") {
    if (speech.listening) speech.stop();
    setError(null);
    setPhase(action === "end" ? phase : "grading");
    try {
      const next = await api.respond(id, { action, text: action === "answer" ? answer : "", time_taken: elapsed });
      setState(next);
      if (action === "end") {
        navigate(`/session/${id}/report`);
        return;
      }
      setGraded(next.last_turn);
      setPhase("graded");
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      setError((e as Error).message);
      setPhase("answering");
    }
  }

  function goNext() {
    if (!state) return;
    if (state.status === "completed") {
      navigate(`/session/${id}/report`);
      return;
    }
    setQuestion(state.question);
    setGraded(null);
    setAnswer("");
    setPhase("answering");
    window.scrollTo({ top: 0 });
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && answer.trim()) {
      e.preventDefault();
      send("answer");
    }
  }

  const plan = session?.analysis?.plan ?? [];
  const turns = state?.turns ?? [];
  const shown = phase === "graded" && graded ? graded.question : question;
  const planItem = plan.find((p) => p.id === shown?.plan_id);
  const words = answer.trim() ? answer.trim().split(/\s+/).length : 0;
  const total = state?.progress.total ?? session?.settings.num_questions ?? 0;
  const number = phase === "graded" ? turns.length : turns.length + 1;

  if (phase === "loading" || !shown || !state) {
    return (
      <Layout step="interview" reached={1}>
        <div className="mx-auto max-w-3xl px-5 pt-20">
          {error ? (
            <ErrorNote action={<Link to={`/session/${id}/analysis`} className="link whitespace-nowrap text-sm">Back to analysis</Link>}>{error}</ErrorNote>
          ) : (
            <p className="text-ink-soft">
              Preparing your first question <Dots />
            </p>
          )}
        </div>
      </Layout>
    );
  }

  return (
    <Layout step="interview" reached={1}>
      <div className="mx-auto grid max-w-6xl gap-10 px-5 pt-8 lg:grid-cols-[minmax(0,1fr)_280px]">
        <div className="min-w-0">
          {/* Progress */}
          <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
            <p className="text-sm font-medium text-ink-soft">
              Question {Math.min(number, total)} of {total}
            </p>
            <div className="flex items-center gap-5">
              <Pips level={shown.difficulty} />
              {phase === "answering" && <span className="w-12 text-right text-sm text-ink-soft" aria-label="Time on this question">{mmss(elapsed)}</span>}
            </div>
          </div>
          <div className="mb-8 flex gap-1" aria-hidden>
            {Array.from({ length: total }, (_, i) => {
              const t = turns[i];
              const isCurrent = i === turns.length && phase !== "graded";
              return (
                <span
                  key={i}
                  className={`h-1 flex-1 rounded-full ${t ? (t.action === "skip" ? "bg-rule-strong" : "bg-ink") : isCurrent ? "bg-blue" : "bg-rule"}`}
                />
              );
            })}
          </div>

          {/* Question */}
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-semibold text-ink">{kindLabel(shown.kind)}</span>
            <span className="text-ink-faint">on</span>
            <span className="text-ink-soft">{shown.topic}</span>
            {shown.is_follow_up && <span className="rounded-full bg-blue-wash px-2 py-0.5 text-xs font-semibold text-blue">Follow-up</span>}
          </div>
          <h1 className="mt-3 max-w-[48ch] text-[1.45rem] font-semibold leading-snug tracking-[-0.015em] sm:text-[1.65rem]">{shown.text}</h1>
          <WhyThis question={shown} plan={planItem} />

          {/* Answer sheet */}
          {phase === "graded" && graded ? (
            <Graded turn={graded} next={state} onNext={goNext} />
          ) : (
            <div className="mt-7">
              <label htmlFor="answer" className="sr-only">
                Your answer
              </label>
              <div className="sheet overflow-hidden">
                <textarea
                  id="answer"
                  ref={textarea}
                  value={answer + (speech.interim ? (answer ? " " : "") + speech.interim : "")}
                  onChange={(e) => setAnswer(e.target.value)}
                  onKeyDown={onKey}
                  readOnly={phase === "grading" || speech.listening}
                  placeholder={speech.listening ? "Listening..." : "Write or dictate your answer as you would say it in the room"}
                  className="ruled block min-h-[288px] w-full resize-y text-[1.02rem] text-ink outline-none placeholder:text-ink-faint"
                />
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-rule bg-paper/60 px-4 py-2.5">
                  <div className="flex items-center gap-3">
                    {speech.supported ? (
                      <button
                        type="button"
                        onClick={speech.listening ? speech.stop : speech.start}
                        disabled={phase === "grading"}
                        className={`inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-sm font-medium ${
                          speech.listening ? "bg-pen text-white" : "border border-rule-strong text-ink hover:border-ink"
                        }`}
                        aria-pressed={speech.listening}
                      >
                        {speech.listening ? <MicOff size={15} /> : <Mic size={15} />}
                        {speech.listening ? "Stop dictating" : "Answer out loud"}
                      </button>
                    ) : (
                      <span className="text-xs text-ink-faint">Voice answers need Chrome, Edge or Safari</span>
                    )}
                    <span className="text-sm text-ink-faint">{words} words</span>
                  </div>
                  <span className="hidden text-xs text-ink-faint sm:inline">Ctrl + Enter to submit</span>
                </div>
              </div>
              {speech.error && <p className="mt-2 text-sm text-pen">{speech.error}</p>}
              {error && (
                <div className="mt-4">
                  <ErrorNote>{error}</ErrorNote>
                </div>
              )}
              <div className="mt-5 flex flex-wrap items-center gap-3">
                <button className="btn btn-primary" disabled={!answer.trim() || phase === "grading"} onClick={() => send("answer")}>
                  {phase === "grading" ? <>Marking your answer <Dots /></> : "Submit answer"}
                </button>
                <button className="btn btn-quiet" disabled={phase === "grading"} onClick={() => send("skip")}>
                  <SkipForward size={16} /> Skip
                </button>
                <span className="text-sm text-ink-faint">
                  Aim for {shown.kind === "behavioral" ? "two to three" : "one to two"} minutes.
                </span>
              </div>
            </div>
          )}
        </div>

        {/* Rail */}
        <aside className="no-print lg:sticky lg:top-24 lg:self-start">
          <PlanRail plan={plan} turns={turns} currentPlanId={phase === "graded" ? null : shown.plan_id} />
          <div className="mt-8 border-t border-rule pt-5">
            {confirmEnd ? (
              <div className="text-sm">
                <p className="text-ink">End now and get a debrief on the {turns.length} answered question{turns.length === 1 ? "" : "s"}?</p>
                <div className="mt-3 flex gap-2">
                  <button className="btn btn-primary px-3 py-1.5 text-sm" onClick={() => send("end")}>
                    End interview
                  </button>
                  <button className="btn btn-quiet px-3 py-1.5 text-sm" onClick={() => setConfirmEnd(false)}>
                    Keep going
                  </button>
                </div>
              </div>
            ) : (
              <button className="text-sm text-ink-soft underline decoration-rule-strong underline-offset-4 hover:text-ink" onClick={() => setConfirmEnd(true)}>
                End the interview early
              </button>
            )}
          </div>
        </aside>
      </div>
    </Layout>
  );
}

/* ------------------------------------------------------------------ pieces */
function WhyThis({ question, plan }: { question: Question; plan?: PlanItem }) {
  if (!question.sources.length && !plan) return null;
  return (
    <details className="group mt-4 max-w-[70ch]">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 text-sm text-ink-soft hover:text-ink">
        <ChevronDown size={15} className="transition-transform group-open:rotate-180" />
        Why this question
      </summary>
      <div className="mt-3 space-y-3 border-l-2 border-rule pl-4 text-sm">
        {plan && <p className="text-ink">{plan.rationale}.</p>}
        {question.sources.map((s, i) => (
          <div key={i} className="flex gap-2.5">
            {s.type === "resume" ? <FileText size={15} className="mt-0.5 shrink-0 text-ink-faint" /> : <BookOpen size={15} className="mt-0.5 shrink-0 text-ink-faint" />}
            <div>
              <p className="font-medium text-ink-soft">{s.title}</p>
              <p className="text-ink-faint">{s.snippet}</p>
            </div>
          </div>
        ))}
      </div>
    </details>
  );
}

function Graded({ turn, next, onNext }: { turn: Turn; next: InterviewState; onNext: () => void }) {
  const e = turn.evaluation;
  const skipped = turn.action === "skip";
  const change = turn.difficulty_after - turn.difficulty_before;
  const followUp = next.question?.is_follow_up;
  const done = next.status === "completed";
  const nextBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    nextBtn.current?.focus({ preventScroll: true });
  }, [turn.question.id]);
  const rubric: [string, number][] = [
    ["Correctness", e.rubric.correctness],
    ["Depth", e.rubric.depth],
    ["Clarity", e.rubric.clarity],
    ["Relevance", e.rubric.relevance],
  ];

  return (
    <div className="mt-7">
      {/* The marked answer sheet */}
      <div className="sheet relative overflow-hidden">
        <div className="ruled min-h-[160px] whitespace-pre-wrap pr-[150px] text-[1.02rem] text-ink sm:pr-[190px]">
          {skipped ? <span className="text-ink-faint">You skipped this question.</span> : turn.answer}
        </div>
        <div className="absolute right-3 top-3 flex w-[140px] flex-col items-center sm:right-5 sm:w-[170px]">
          <Mark value={skipped ? "0" : formatScore(e.score)} outOf="/10" label={`Score ${e.score} out of 10`} />
          <Remark className="mt-1 text-center text-[1.15rem]">{e.remark}</Remark>
        </div>
      </div>

      {/* Feedback */}
      <div className="mt-8 grid gap-8 md:grid-cols-[220px_1fr]">
        <section aria-label="Rubric">
          <h2 className="mb-3 text-sm font-semibold text-ink-soft">Rubric</h2>
          <ul className="space-y-3">
            {rubric.map(([label, v]) => (
              <li key={label}>
                <div className="flex justify-between text-sm">
                  <span>{label}</span>
                  <span className="font-semibold">{formatScore(v)}</span>
                </div>
                <div className="mt-1 h-2 rounded-full bg-rule">
                  <div className="h-2 rounded-full bg-blue" style={{ width: `${(v / 10) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </section>
        <div className="space-y-6">
          {e.strengths.length > 0 && !skipped && (
            <FeedbackList title="What worked" items={e.strengths} icon={<Check size={16} strokeWidth={2.6} className="text-good" />} />
          )}
          {e.improvements.length > 0 && (
            <FeedbackList title="To make it stronger" items={e.improvements} icon={<Plus size={16} strokeWidth={2.6} className="text-blue" />} />
          )}
          {e.missed_points.length > 0 && (
            <div>
              <h3 className="mb-2 text-sm font-semibold text-ink-soft">Points a strong answer covers that yours didn't</h3>
              <ul className="list-disc space-y-1 pl-5 text-[0.95rem] text-ink-soft marker:text-rule-strong">
                {e.missed_points.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            </div>
          )}
          {e.model_answer && (
            <details className="group rounded-lg border border-rule bg-sheet">
              <summary className="flex cursor-pointer list-none items-center justify-between px-4 py-3 font-medium">
                Model answer
                <ChevronDown size={16} className="text-ink-soft transition-transform group-open:rotate-180" />
              </summary>
              <p className="border-t border-rule px-4 py-3 text-[0.95rem] leading-relaxed text-ink">{e.model_answer}</p>
            </details>
          )}
        </div>
      </div>

      {/* What happens next */}
      <div className="mt-10 flex flex-wrap items-center justify-between gap-4 rounded-lg bg-blue-wash px-5 py-4">
        <p className="text-[0.95rem] text-ink">
          {done
            ? "That was the last question. Your debrief is ready."
            : followUp
              ? "Your answer was half right, so the next question is a follow-up on the same topic."
              : change > 0
                ? `Strong answer: the next question moves up to level ${turn.difficulty_after}.`
                : change < 0
                  ? `The next question drops to level ${turn.difficulty_after} to rebuild from the fundamentals.`
                  : `The next question stays at level ${turn.difficulty_after}.`}
        </p>
        <button ref={nextBtn} className="btn btn-primary" onClick={onNext}>
          {done ? "See your debrief" : "Next question"}
        </button>
      </div>
    </div>
  );
}

function FeedbackList({ title, items, icon }: { title: string; items: string[]; icon: React.ReactNode }) {
  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold text-ink-soft">{title}</h3>
      <ul className="space-y-1.5">
        {items.map((s) => (
          <li key={s} className="flex gap-2.5 text-[0.95rem]">
            <span className="mt-1 shrink-0">{icon}</span>
            <span>{s}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function PlanRail({ plan, turns, currentPlanId }: { plan: PlanItem[]; turns: Turn[]; currentPlanId: string | null }) {
  const scores = useMemo(() => {
    const m = new Map<string, number[]>();
    for (const t of turns) m.set(t.question.plan_id, [...(m.get(t.question.plan_id) ?? []), t.evaluation.score]);
    return m;
  }, [turns]);
  return (
    <section aria-label="Interview plan">
      <h2 className="mb-3 text-sm font-semibold text-ink-soft">Plan</h2>
      <ol className="space-y-1">
        {plan.map((p, i) => {
          const s = scores.get(p.id);
          const current = p.id === currentPlanId;
          return (
            <li key={p.id} className={`flex items-center gap-3 rounded-md px-2.5 py-2 ${current ? "bg-sheet ring-1 ring-rule" : ""}`}>
              <span className={`w-4 text-xs ${current ? "font-bold text-ink" : "text-ink-faint"}`}>{i + 1}</span>
              <span className={`min-w-0 flex-1 truncate text-sm ${current ? "font-semibold text-ink" : s ? "text-ink" : "text-ink-faint"}`} title={p.topic}>
                {p.topic}
              </span>
              {s && (
                <span className="hand text-[1.05rem] font-bold leading-none">
                  {formatScore(s.reduce((a, b) => a + b, 0) / s.length)}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function formatScore(v: number) {
  return Number.isInteger(v) ? String(v) : v.toFixed(1);
}
