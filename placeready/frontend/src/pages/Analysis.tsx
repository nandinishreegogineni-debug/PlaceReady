import { Check, ExternalLink, Loader2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Layout } from "../components/Layout";
import { Dots, ErrorNote, HBarList, kindLabel, Mark, Pips, PriorityTag, Remark, SectionTitle, StatusTag } from "../components/ui";
import { api, streamAnalysis } from "../lib/api";
import type { AnalysisResult, SessionData, SkillAssessment } from "../lib/types";

type NodeState = "pending" | "running" | "done";

const NODES: { id: string; title: string; detail: string; after: string[] }[] = [
  { id: "ingest", title: "Index your documents", detail: "Chunk the resume by section and embed it into ChromaDB", after: [] },
  { id: "parse_resume", title: "Read the resume", detail: "Extract skills, projects and experience", after: ["ingest"] },
  { id: "parse_jd", title: "Read the job description", detail: "Separate must-haves from nice-to-haves", after: ["ingest"] },
  { id: "match_skills", title: "Match skills to evidence", detail: "Retrieve resume evidence for every requirement", after: ["parse_resume", "parse_jd"] },
  { id: "analyze_gaps", title: "Prioritise the gaps", detail: "Rank gaps and attach curated resources", after: ["match_skills"] },
  { id: "plan_interview", title: "Plan the interview", detail: "Pick topics from your projects and gaps", after: ["analyze_gaps"] },
];

function fitRemark(fit: number) {
  if (fit >= 80) return "Strong match. Now prove it.";
  if (fit >= 65) return "Good fit, a few gaps to close";
  if (fit >= 45) return "Promising, with real gaps";
  return "Big gaps for this role";
}

export default function Analysis() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [session, setSession] = useState<SessionData | null>(null);
  const [done, setDone] = useState<Record<string, string>>({});
  const [started, setStarted] = useState(false);
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let stop: (() => void) | undefined;
    api
      .session(id)
      .then((s) => {
        if (cancelled) return;
        setSession(s);
        if (s.analysis) {
          setResult(s.analysis);
          setDone(Object.fromEntries(NODES.map((n) => [n.id, ""])));
          return;
        }
        stop = streamAnalysis(id, {
          onStart: () => setStarted(true),
          onNode: (node, summary) => setDone((d) => ({ ...d, [node]: summary })),
          onResult: (r) => setResult(r),
          onError: setError,
        });
      })
      .catch((e) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
      stop?.();
    };
  }, [id]);

  const states: Record<string, NodeState> = useMemo(() => {
    const out: Record<string, NodeState> = {};
    for (const n of NODES) {
      if (n.id in done) out[n.id] = "done";
      else if ((started || session) && n.after.every((a) => a in done) && !error) out[n.id] = "running";
      else out[n.id] = "pending";
    }
    return out;
  }, [done, started, session, error]);

  async function startInterview() {
    setStarting(true);
    try {
      await api.startInterview(id);
      navigate(`/session/${id}/interview`);
    } catch (e) {
      setError((e as Error).message);
      setStarting(false);
    }
  }

  const reached = session?.report ? 2 : session?.status === "interviewing" || session?.status === "completed" ? 1 : 0;
  const total = session?.settings.num_questions ?? (result ? result.plan.length + 1 : 0);

  if (!result) {
    return (
      <Layout step="analysis" reached={reached}>
        <div className="mx-auto max-w-2xl px-5 pt-14">
          <h1 className="text-[2rem] font-semibold tracking-[-0.03em]">Reading your resume against the job</h1>
          <p className="mt-2 text-ink-soft">Each step below is a node in the LangGraph workflow. Two of them run in parallel.</p>
          <div className="sheet mt-8 p-6">
            <Pipeline states={states} summaries={done} />
          </div>
          {error && (
            <div className="mt-6">
              <ErrorNote action={<Link to="/" className="link whitespace-nowrap text-sm">Start over</Link>}>{error}</ErrorNote>
            </div>
          )}
        </div>
      </Layout>
    );
  }

  return (
    <Layout step="analysis" reached={reached}>
      <div className="mx-auto max-w-6xl px-5 pt-10">
        <Overview result={result} total={total} onStart={startInterview} starting={starting} hasInterview={reached > 0} id={id} />
        {error && (
          <div className="mt-6">
            <ErrorNote>{error}</ErrorNote>
          </div>
        )}

        <div className="mt-14 grid gap-12 lg:grid-cols-[minmax(0,1fr)_300px]">
          <div className="min-w-0 space-y-14">
            <SkillTable assessments={result.assessments} />
            <Gaps result={result} />
            <Plan result={result} total={total} onStart={startInterview} starting={starting} hasInterview={reached > 0} id={id} />
          </div>
          <aside className="space-y-10 lg:sticky lg:top-24 lg:self-start">
            <section>
              <SectionTitle>Coverage by area</SectionTitle>
              <HBarList
                max={100}
                format={(v) => `${v}%`}
                rows={result.categories.map((c) => ({
                  label: c.category,
                  value: c.coverage,
                  hint: c.required ? `${c.matched} of ${c.required} required proven` : "Nice-to-haves only",
                }))}
              />
            </section>
            <section>
              <h2 className="mb-3 text-[1.05rem] font-semibold">How this was analysed</h2>
              <Pipeline states={states} summaries={done} compact />
              <p className="mt-3 text-xs text-ink-faint">Engine: {result.engine}</p>
            </section>
          </aside>
        </div>
      </div>
    </Layout>
  );
}

/* ------------------------------------------------------------------ pieces */
function Pipeline({ states, summaries, compact = false }: { states: Record<string, NodeState>; summaries: Record<string, string>; compact?: boolean }) {
  const rows: string[][] = [["ingest"], ["parse_resume", "parse_jd"], ["match_skills"], ["analyze_gaps"], ["plan_interview"]];
  return (
    <ol className="relative">
      {rows.map((row, i) => (
        <li key={row.join()} className="relative pb-5 last:pb-0">
          {i < rows.length - 1 && <span className="absolute left-[11px] top-7 bottom-0 w-px bg-rule-strong" aria-hidden />}
          <div className={row.length > 1 && !compact ? "grid gap-4 sm:grid-cols-2" : "grid gap-4"}>
            {row.map((nodeId) => {
              const node = NODES.find((n) => n.id === nodeId)!;
              const state = states[nodeId];
              const summary = summaries[nodeId];
              return (
                <div key={nodeId} className="flex gap-3" aria-live="polite">
                  <span
                    className={`relative z-10 mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border ${
                      state === "done" ? "border-ink bg-ink text-white" : state === "running" ? "border-blue bg-blue-wash text-blue" : "border-rule-strong bg-sheet text-ink-faint"
                    }`}
                  >
                    {state === "done" ? <Check size={13} strokeWidth={3} /> : state === "running" ? <Loader2 size={13} className="animate-spin" /> : null}
                  </span>
                  <div className="min-w-0">
                    <p className={`text-[0.95rem] ${state === "pending" ? "text-ink-faint" : "font-medium text-ink"}`}>
                      {node.title}
                      {row.length > 1 && !compact && <span className="ml-2 text-xs font-normal text-ink-faint">parallel</span>}
                    </p>
                    {!compact && (
                      <p className="text-sm text-ink-soft">
                        {summary || (state === "running" ? <span className="text-blue">{node.detail} <Dots /></span> : node.detail)}
                      </p>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </li>
      ))}
    </ol>
  );
}

function Overview({ result, total, onStart, starting, hasInterview, id }: { result: AnalysisResult; total: number; onStart: () => void; starting: boolean; hasInterview: boolean; id: string }) {
  const { candidate, jd, assessments, fit_score, insight } = result;
  const required = assessments.filter((a) => a.importance === "required");
  const count = (s: SkillAssessment["status"]) => required.filter((a) => a.status === s).length;
  return (
    <section className="grid items-start gap-8 md:grid-cols-[220px_1fr]">
      <div className="flex flex-col items-center md:items-start">
        <Mark value={fit_score} outOf="/100" size="lg" label={`Fit score ${fit_score} out of 100`} />
        <Remark className="mt-1 max-w-[14ch] text-center md:text-left">{fitRemark(fit_score)}</Remark>
      </div>
      <div>
        <p className="text-sm text-ink-soft">
          Fit analysis for {candidate.name}
          {jd.company ? ` at ${jd.company}` : ""}
        </p>
        <h1 className="mt-1 text-[2rem] font-semibold leading-tight tracking-[-0.03em] sm:text-[2.5rem]">{jd.role}</h1>
        <p className="mt-4 max-w-[68ch] text-[1.05rem] leading-relaxed text-ink">{insight.summary}</p>
        <dl className="mt-5 flex flex-wrap gap-x-8 gap-y-2 text-sm">
          <Stat label="Required skills proven" value={`${count("matched")} of ${required.length}`} />
          <Stat label="Partly shown" value={String(count("partial"))} />
          <Stat label="Missing" value={String(count("missing"))} />
          <Stat label="Projects found" value={String(candidate.projects.length)} />
        </dl>
        <div className="no-print mt-7 flex flex-wrap items-center gap-3">
          {hasInterview ? (
            <Link to={`/session/${id}/interview`} className="btn btn-primary">
              Continue the interview
            </Link>
          ) : (
            <button className="btn btn-primary" onClick={onStart} disabled={starting}>
              {starting ? <>Preparing the first question <Dots /></> : `Start the ${total}-question interview`}
            </button>
          )}
          <a href="#plan" className="link text-sm">
            See what you'll be asked
          </a>
        </div>
      </div>
    </section>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline gap-2">
      <dt className="text-ink-soft">{label}</dt>
      <dd className="font-semibold text-ink">{value}</dd>
    </div>
  );
}

const ORDER = { missing: 0, partial: 1, matched: 2 } as const;

function SkillTable({ assessments }: { assessments: SkillAssessment[] }) {
  const [filter, setFilter] = useState<"all" | "gaps">("all");
  const sorted = [...assessments]
    .filter((a) => filter === "all" || a.status !== "matched")
    .sort((a, b) => (a.importance === b.importance ? ORDER[a.status] - ORDER[b.status] : a.importance === "required" ? -1 : 1));
  return (
    <section>
      <SectionTitle
        aside={
          <div className="seg no-print" role="group" aria-label="Filter skills">
            <button aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
              All {assessments.length}
            </button>
            <button aria-pressed={filter === "gaps"} onClick={() => setFilter("gaps")}>
              Gaps only
            </button>
          </div>
        }
      >
        Skill by skill
      </SectionTitle>
      <div className="sheet overflow-x-auto">
        <table className="w-full min-w-[640px] text-left text-[0.92rem]">
          <thead>
            <tr className="border-b border-rule text-sm text-ink-soft">
              <th className="px-4 py-2.5 font-medium">Skill the job asks for</th>
              <th className="px-3 py-2.5 font-medium">Status</th>
              <th className="px-4 py-2.5 font-medium">Evidence from your resume</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {sorted.map((a) => (
              <tr key={a.skill} className="align-top">
                <td className="px-4 py-3">
                  <span className="font-medium">{a.skill}</span>
                  <span className="block text-xs text-ink-faint">{a.importance === "required" ? "Required" : "Nice to have"}</span>
                </td>
                <td className="px-3 py-3">
                  <StatusTag status={a.status} />
                </td>
                <td className="px-4 py-3 text-ink-soft">
                  {a.evidence ? (
                    <>
                      {a.evidence_section && (
                        <span className="mr-2 rounded bg-paper px-1.5 py-px text-xs capitalize text-ink-soft ring-1 ring-rule">{a.evidence_section}</span>
                      )}
                      {a.evidence}
                    </>
                  ) : (
                    <span className="text-ink-faint">Nothing on your resume mentions this yet.</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Gaps({ result }: { result: AnalysisResult }) {
  const { gaps, strengths } = result.insight;
  return (
    <section>
      <SectionTitle>What to work on before the interview</SectionTitle>
      {gaps.length === 0 ? (
        <p className="text-ink-soft">No significant gaps. Use the interview to prove depth on your strongest skills.</p>
      ) : (
        <ul className="space-y-3">
          {gaps.map((g) => (
            <li key={g.skill} className="sheet p-5">
              <div className="flex flex-wrap items-center gap-3">
                <h3 className="text-[1.05rem] font-semibold">{g.skill}</h3>
                <PriorityTag priority={g.priority} />
              </div>
              <p className="mt-2 text-ink-soft">{g.why_it_matters}</p>
              <p className="mt-1.5 text-ink">{g.how_to_close}</p>
              {g.resources.length > 0 && (
                <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-sm">
                  {g.resources.map((r) => (
                    <li key={r.title}>
                      {r.url ? (
                        <a href={r.url} target="_blank" rel="noreferrer" className="link inline-flex items-center gap-1">
                          {r.title}
                          <ExternalLink size={12} />
                        </a>
                      ) : (
                        <span className="text-ink-soft">{r.title}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      {strengths.length > 0 && (
        <div className="mt-10">
          <h3 className="mb-3 text-[1.05rem] font-semibold">What your resume already proves</h3>
          <ul className="space-y-2">
            {strengths.map((s) => (
              <li key={s} className="flex gap-2.5 text-[0.95rem] text-ink">
                <Check size={17} className="mt-0.5 shrink-0 text-good" strokeWidth={2.4} />
                <span>{s}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function Plan({ result, total, onStart, starting, hasInterview, id }: { result: AnalysisResult; total: number; onStart: () => void; starting: boolean; hasInterview: boolean; id: string }) {
  const spare = Math.max(0, total - result.plan.length);
  return (
    <section id="plan" className="scroll-mt-24">
      <SectionTitle>Your interview plan</SectionTitle>
      <p className="-mt-2 mb-5 max-w-[65ch] text-ink-soft">
        {result.plan.length} topics in this order{spare > 0 ? `, plus ${spare === 1 ? "one spare question" : `${spare} spare questions`} the interviewer spends on follow-ups when an answer is only half right` : ""}. The level moves with your answers.
      </p>
      <ol className="sheet divide-y divide-rule">
        {result.plan.map((p, i) => (
          <li key={p.id} className="grid grid-cols-[2rem_1fr] gap-3 px-5 py-4 sm:grid-cols-[2rem_1fr_auto]">
            <span className="pt-0.5 text-sm font-semibold text-ink-faint">{i + 1}</span>
            <div className="min-w-0">
              <p className="font-medium">{p.topic}</p>
              <p className="text-sm text-ink-soft">
                {kindLabel(p.kind)}. {p.rationale}.
              </p>
            </div>
            <div className="col-start-2 sm:col-start-3">
              <Pips level={p.difficulty} />
            </div>
          </li>
        ))}
      </ol>
      <div className="no-print mt-6">
        {hasInterview ? (
          <Link to={`/session/${id}/interview`} className="btn btn-primary">
            Continue the interview
          </Link>
        ) : (
          <button className="btn btn-primary" onClick={onStart} disabled={starting}>
            {starting ? <>Preparing the first question <Dots /></> : "Start the interview"}
          </button>
        )}
      </div>
    </section>
  );
}
