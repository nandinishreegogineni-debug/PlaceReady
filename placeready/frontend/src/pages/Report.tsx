import { Check, ChevronDown, Download, ExternalLink, FileDown, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Layout } from "../components/Layout";
import { Dots, ErrorNote, HBarList, kindLabel, Mark, PriorityTag, Remark, ScoreColumns, SectionTitle } from "../components/ui";
import { mmss } from "../hooks/useSpeech";
import { api, ApiError } from "../lib/api";
import type { AnalysisResult, Report as ReportT, Turn } from "../lib/types";

interface Data {
  report: ReportT;
  turns: Turn[];
  analysis: AnalysisResult | null;
}

export default function Report() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<{ message: string; status: number } | null>(null);
  const [restarting, setRestarting] = useState(false);

  useEffect(() => {
    api
      .report(id)
      .then(setData)
      .catch((e: ApiError) => setError({ message: e.message, status: e.status }));
  }, [id]);

  async function retake() {
    setRestarting(true);
    try {
      await api.startInterview(id, true);
      navigate(`/session/${id}/interview`);
    } catch (e) {
      setError({ message: (e as Error).message, status: 0 });
      setRestarting(false);
    }
  }

  if (!data) {
    return (
      <Layout step="report" reached={2}>
        <div className="mx-auto max-w-3xl px-5 pt-20">
          {error ? (
            <ErrorNote
              action={
                error.status === 404 ? (
                  <Link to={`/session/${id}/interview`} className="link whitespace-nowrap text-sm">
                    Go to the interview
                  </Link>
                ) : undefined
              }
            >
              {error.message}
            </ErrorNote>
          ) : (
            <p className="text-ink-soft">
              Loading your debrief <Dots />
            </p>
          )}
        </div>
      </Layout>
    );
  }

  const { report, turns, analysis } = data;
  const columns = turns.map((t, i) => ({
    label: `Q${i + 1}`,
    score: t.evaluation.score,
    difficulty: t.question.difficulty,
    topic: t.question.topic,
    skipped: t.action === "skip",
    followUp: t.question.is_follow_up,
  }));

  return (
    <Layout step="report" reached={2}>
      <div className="mx-auto max-w-6xl px-5 pt-10">
        {/* Header */}
        <section className="grid items-start gap-8 md:grid-cols-[220px_1fr]">
          <div className="flex flex-col items-center md:items-start">
            <Mark value={report.overall_score} outOf="/100" size="lg" label={`Interview score ${report.overall_score} out of 100`} />
            <Remark className="mt-1 text-center md:text-left">{report.readiness}</Remark>
          </div>
          <div>
            <p className="text-sm text-ink-soft">
              Interview debrief{analysis ? ` for ${analysis.candidate.name}` : ""}
            </p>
            <h1 className="mt-1 text-[2rem] font-semibold leading-tight tracking-[-0.03em] sm:text-[2.5rem]">{analysis?.jd.role ?? "Mock interview"}</h1>
            <p className="mt-4 max-w-[68ch] text-[1.05rem] leading-relaxed">{report.summary}</p>
            <dl className="mt-5 flex flex-wrap gap-x-8 gap-y-2 text-sm">
              <Stat label="Answered" value={String(report.answered)} />
              <Stat label="Skipped" value={String(report.skipped)} />
              <Stat label="Average time per answer" value={report.avg_time_seconds ? mmss(report.avg_time_seconds) : "n/a"} />
              {analysis && <Stat label="Resume fit" value={`${analysis.fit_score}/100`} />}
            </dl>
            <div className="no-print mt-7 flex flex-wrap gap-3">
              <button className="btn btn-primary" onClick={retake} disabled={restarting}>
                <RotateCcw size={16} /> {restarting ? "Setting up" : "Retake the interview"}
              </button>
              <button className="btn btn-quiet" onClick={() => window.print()}>
                <FileDown size={16} /> Save as PDF
              </button>
              <button className="btn btn-quiet" onClick={() => downloadMarkdown(data)}>
                <Download size={16} /> Export Markdown
              </button>
            </div>
          </div>
        </section>

        {/* Charts */}
        {turns.length > 0 && (
          <div className="mt-16 grid gap-12 lg:grid-cols-[3fr_2fr]">
            <section>
              <SectionTitle>Score by question</SectionTitle>
              <ScoreColumns items={columns} />
            </section>
            <section>
              <SectionTitle>Score by topic</SectionTitle>
              <HBarList
                max={10}
                format={(v) => v.toFixed(1)}
                rows={report.topic_scores.map((t) => ({
                  label: t.topic,
                  value: t.score,
                  hint: `${kindLabel(t.kind)}, ${t.questions} question${t.questions > 1 ? "s" : ""}`,
                }))}
              />
            </section>
          </div>
        )}

        {/* Focus + strengths */}
        <div className="mt-16 grid gap-12 lg:grid-cols-[3fr_2fr]">
          <section>
            <SectionTitle>Focus areas</SectionTitle>
            {report.focus_areas.length === 0 ? (
              <p className="text-ink-soft">Nothing urgent. Raise the starting level and retake the interview to stretch yourself.</p>
            ) : (
              <ul className="space-y-3">
                {report.focus_areas.map((f) => (
                  <li key={f.skill} className="sheet p-5">
                    <div className="flex flex-wrap items-center gap-3">
                      <h3 className="font-semibold">{f.skill}</h3>
                      <PriorityTag priority={f.priority} />
                    </div>
                    <p className="mt-1.5 text-ink-soft">{f.reason}</p>
                    {f.resources.length > 0 && (
                      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-sm">
                        {f.resources.map((r) => (
                          <li key={r.title}>
                            {r.url ? (
                              <a href={r.url} target="_blank" rel="noreferrer" className="link inline-flex items-center gap-1">
                                {r.title} <ExternalLink size={12} />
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
          </section>
          <section>
            <SectionTitle>Strengths</SectionTitle>
            <ul className="space-y-2.5">
              {report.strengths.map((s) => (
                <li key={s} className="flex gap-2.5">
                  <Check size={17} className="mt-0.5 shrink-0 text-good" strokeWidth={2.4} />
                  <span>{s}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>

        {/* Roadmap */}
        <section className="mt-16">
          <SectionTitle>Your preparation plan</SectionTitle>
          <ol className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            {report.roadmap.map((step) => (
              <li key={step.title} className="sheet ruled-margin p-5 pl-[72px]">
                <p className="hand text-[1.2rem] leading-tight">{step.title}</p>
                <h3 className="mt-1 font-semibold">{step.focus}</h3>
                <ul className="mt-3 space-y-2 text-[0.92rem] text-ink-soft">
                  {step.tasks.map((t) => (
                    <li key={t} className="flex gap-2">
                      <span className="mt-[0.55em] h-1 w-1 shrink-0 rounded-full bg-ink-faint" />
                      <span>{t}</span>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ol>
        </section>

        {/* Transcript */}
        {turns.length > 0 && (
          <section className="mt-16">
            <SectionTitle>Transcript</SectionTitle>
            <ol className="space-y-2">
              {turns.map((t, i) => (
                <li key={t.question.id}>
                  <details className="group sheet">
                    <summary className="flex cursor-pointer list-none items-center gap-4 px-5 py-4">
                      <span className="w-7 text-sm font-semibold text-ink-faint">Q{i + 1}</span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{t.question.text}</span>
                        <span className="text-sm text-ink-faint">
                          {t.question.is_follow_up ? "Follow-up on " : ""}
                          {t.question.topic}, level {t.question.difficulty}
                        </span>
                      </span>
                      <span className="hand text-[1.3rem] font-bold">{t.action === "skip" ? "skip" : t.evaluation.score.toFixed(1)}</span>
                      <ChevronDown size={16} className="shrink-0 text-ink-soft transition-transform group-open:rotate-180" />
                    </summary>
                    <div className="space-y-4 border-t border-rule px-5 py-4 text-[0.95rem]">
                      <p className="font-medium">{t.question.text}</p>
                      <div>
                        <p className="mb-1 text-sm font-semibold text-ink-soft">Your answer</p>
                        <p className="whitespace-pre-wrap">{t.answer || <span className="text-ink-faint">Skipped</span>}</p>
                      </div>
                      <p className="hand text-[1.15rem]">{t.evaluation.remark}</p>
                      {t.evaluation.model_answer && (
                        <div>
                          <p className="mb-1 text-sm font-semibold text-ink-soft">Model answer</p>
                          <p className="text-ink-soft">{t.evaluation.model_answer}</p>
                        </div>
                      )}
                    </div>
                  </details>
                </li>
              ))}
            </ol>
          </section>
        )}

        <p className="no-print mt-12 text-sm text-ink-soft">
          Want to try a different role?{" "}
          <Link to="/" className="link">
            Start a new analysis
          </Link>
        </p>
      </div>
    </Layout>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline gap-2">
      <dt className="text-ink-soft">{label}</dt>
      <dd className="font-semibold">{value}</dd>
    </div>
  );
}

function downloadMarkdown({ report, turns, analysis }: Data) {
  const lines: string[] = [];
  lines.push(`# Interview debrief: ${analysis?.jd.role ?? "Mock interview"}`, "");
  if (analysis) lines.push(`Candidate: ${analysis.candidate.name}  `, `Resume fit: ${analysis.fit_score}/100  `);
  lines.push(`Interview score: ${report.overall_score}/100 (${report.readiness})`, "", report.summary, "");
  lines.push("## Strengths", ...report.strengths.map((s) => `- ${s}`), "");
  lines.push("## Focus areas");
  for (const f of report.focus_areas) {
    lines.push(`- **${f.skill}** (${f.priority} priority): ${f.reason}`);
    for (const r of f.resources) lines.push(`  - ${r.url ? `[${r.title}](${r.url})` : r.title}`);
  }
  lines.push("", "## Preparation plan");
  for (const s of report.roadmap) lines.push(`### ${s.title}: ${s.focus}`, ...s.tasks.map((t) => `- [ ] ${t}`), "");
  lines.push("## Transcript");
  turns.forEach((t, i) => {
    lines.push(
      `### Q${i + 1}. ${t.question.text}`,
      `*${t.question.topic}, level ${t.question.difficulty}, score ${t.action === "skip" ? "skipped" : `${t.evaluation.score}/10`}*`,
      "",
      `**Your answer:** ${t.answer || "(skipped)"}`,
      "",
      `**Feedback:** ${t.evaluation.remark}`,
      ...t.evaluation.improvements.map((x) => `- ${x}`),
      "",
      `**Model answer:** ${t.evaluation.model_answer}`,
      "",
    );
  });
  const blob = new Blob([lines.join("\n")], { type: "text/markdown" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `placeready-debrief-${(analysis?.jd.role ?? "interview").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.md`;
  a.click();
  URL.revokeObjectURL(a.href);
}
