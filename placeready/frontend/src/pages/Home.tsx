import { FileText, Upload, X } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Layout } from "../components/Layout";
import { Dots, ErrorNote } from "../components/ui";
import { api } from "../lib/api";
import type { InterviewMode, Sample, SessionSettings, SessionSummary } from "../lib/types";

const LENGTHS = [5, 6, 8, 10];
const MODES: { value: InterviewMode; label: string }[] = [
  { value: "mixed", label: "Mixed" },
  { value: "technical", label: "Technical" },
  { value: "behavioral", label: "Behavioral" },
];
const LEVELS: SessionSettings["start_difficulty"][] = ["auto", "1", "2", "3", "4", "5"];

export default function Home() {
  const navigate = useNavigate();
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [pasteMode, setPasteMode] = useState(false);
  const [resumeText, setResumeText] = useState("");
  const [jdText, setJdText] = useState("");
  const [settings, setSettings] = useState<SessionSettings>({ num_questions: 6, mode: "mixed", start_difficulty: "auto" });
  const [samples, setSamples] = useState<Sample[]>([]);
  const [recent, setRecent] = useState<SessionSummary[]>([]);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.samples().then(setSamples).catch(() => undefined);
    api.sessions().then(setRecent).catch(() => undefined);
  }, []);

  const sampleResume = samples.find((s) => s.kind === "resume");
  const sampleJds = samples.filter((s) => s.kind === "jd");
  const hasResume = pasteMode ? resumeText.trim().length > 0 : Boolean(file);
  const canSubmit = hasResume && jdText.trim().length > 0 && !busy;

  function pickFile(f: File | undefined | null) {
    if (!f) return;
    if (!/\.(pdf|docx|txt|md)$/i.test(f.name)) {
      setError("That file type isn't supported. Upload a PDF, DOCX or TXT resume.");
      return;
    }
    setError(null);
    setFile(f);
    setPasteMode(false);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    pickFile(e.dataTransfer.files?.[0]);
  }

  function useSampleResume() {
    if (!sampleResume) return;
    setPasteMode(true);
    setFile(null);
    setResumeText(sampleResume.text);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!canSubmit) return;
    setBusy(true);
    setError(null);
    try {
      const { id } = await api.createSession({
        resumeFile: pasteMode ? null : file,
        resumeText: pasteMode ? resumeText : undefined,
        jdText,
        settings,
      });
      navigate(`/session/${id}/analysis`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Layout step="setup">
      <form onSubmit={submit} className="mx-auto max-w-6xl px-5 pt-14 sm:pt-20">
        <h1 className="max-w-[17ch] text-[2.5rem] font-semibold leading-[1.04] tracking-[-0.035em] text-ink sm:text-[3.6rem]">
          Rehearse the interview for the job you actually applied to.
        </h1>
        <p className="mt-5 max-w-[60ch] text-[1.08rem] leading-relaxed text-ink-soft">
          Add your resume and the job description. PlaceReady checks which requirements your resume really proves, then
          interviews you on the gaps and adjusts the difficulty after every answer.
        </p>

        <div className="mt-10 grid gap-5 lg:grid-cols-[5fr_7fr]">
          {/* Resume */}
          <section className="sheet flex flex-col p-5" aria-labelledby="resume-h">
            <div className="mb-3 flex items-baseline justify-between gap-3">
              <h2 id="resume-h" className="text-[1.05rem] font-semibold">
                Your resume
              </h2>
              <button type="button" className="link text-sm" onClick={() => setPasteMode((v) => !v)}>
                {pasteMode ? "Upload a file instead" : "Paste text instead"}
              </button>
            </div>

            {pasteMode ? (
              <textarea
                value={resumeText}
                onChange={(e) => setResumeText(e.target.value)}
                placeholder="Paste your resume text here"
                className="min-h-[260px] flex-1 resize-y rounded-lg border border-rule bg-paper/40 p-3.5 text-[0.92rem] leading-relaxed outline-none focus:border-blue"
                aria-label="Resume text"
              />
            ) : file ? (
              <div className="flex flex-1 flex-col justify-center gap-4 rounded-lg border border-rule bg-paper/50 p-5">
                <div className="flex items-center gap-3">
                  <FileText className="shrink-0 text-blue" size={28} strokeWidth={1.6} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">{file.name}</p>
                    <p className="text-sm text-ink-faint">{(file.size / 1024).toFixed(0)} KB, ready to analyse</p>
                  </div>
                  <button type="button" onClick={() => setFile(null)} className="rounded-md p-1.5 text-ink-soft hover:bg-rule/60" aria-label="Remove file">
                    <X size={18} />
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => fileInput.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={onDrop}
                className={`flex min-h-[260px] flex-1 flex-col items-center justify-center gap-3 rounded-lg border-[1.5px] border-dashed px-6 text-center transition-colors ${
                  dragging ? "border-blue bg-blue-wash" : "border-rule-strong hover:border-ink-faint hover:bg-paper/60"
                }`}
              >
                <Upload size={26} strokeWidth={1.6} className="text-ink-soft" />
                <span className="font-medium">Drop your resume here or choose a file</span>
                <span className="text-sm text-ink-faint">PDF, DOCX or TXT, up to 5 MB</span>
              </button>
            )}
            <input
              ref={fileInput}
              type="file"
              accept=".pdf,.docx,.txt,.md"
              className="hidden"
              onChange={(e) => pickFile(e.target.files?.[0])}
            />
            {sampleResume && (
              <p className="mt-3 text-sm text-ink-soft">
                No resume handy?{" "}
                <button type="button" className="link" onClick={useSampleResume}>
                  Use a sample student resume
                </button>
              </p>
            )}
          </section>

          {/* Job description */}
          <section className="sheet flex flex-col p-5" aria-labelledby="jd-h">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
              <h2 id="jd-h" className="text-[1.05rem] font-semibold">
                Job description
              </h2>
              {sampleJds.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 text-sm">
                  <span className="text-ink-faint">Try:</span>
                  {sampleJds.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => setJdText(s.text)}
                      className="rounded-full border border-rule-strong px-2.5 py-0.5 text-ink-soft hover:border-ink hover:text-ink"
                    >
                      {s.title.split(",")[0]}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <textarea
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
              placeholder="Paste the full job description: responsibilities, requirements and nice-to-haves"
              className="ruled min-h-[300px] flex-1 resize-y rounded-lg border border-rule text-[0.95rem] outline-none focus:border-blue"
              aria-label="Job description"
            />
          </section>
        </div>

        {/* Settings */}
        <fieldset className="mt-6 flex flex-wrap items-end gap-x-8 gap-y-5">
          <legend className="sr-only">Interview settings</legend>
          <Setting label="Questions">
            <div className="seg" role="group" aria-label="Number of questions">
              {LENGTHS.map((n) => (
                <button key={n} type="button" aria-pressed={settings.num_questions === n} onClick={() => setSettings({ ...settings, num_questions: n })}>
                  {n}
                </button>
              ))}
            </div>
          </Setting>
          <Setting label="Focus">
            <div className="seg" role="group" aria-label="Interview focus">
              {MODES.map((m) => (
                <button key={m.value} type="button" aria-pressed={settings.mode === m.value} onClick={() => setSettings({ ...settings, mode: m.value })}>
                  {m.label}
                </button>
              ))}
            </div>
          </Setting>
          <Setting label="Starting level">
            <div className="seg" role="group" aria-label="Starting difficulty">
              {LEVELS.map((l) => (
                <button
                  key={l}
                  type="button"
                  aria-pressed={settings.start_difficulty === l}
                  onClick={() => setSettings({ ...settings, start_difficulty: l })}
                  title={l === "auto" ? "Set from the role's seniority" : `Level ${l} of 5`}
                >
                  {l === "auto" ? "Auto" : l}
                </button>
              ))}
            </div>
          </Setting>
        </fieldset>

        {error && (
          <div className="mt-6 max-w-2xl">
            <ErrorNote>{error}</ErrorNote>
          </div>
        )}

        <div className="mt-8 flex flex-wrap items-center gap-4">
          <button type="submit" className="btn btn-primary px-6 py-3 text-base" disabled={!canSubmit}>
            {busy ? (
              <>
                Uploading <Dots />
              </>
            ) : (
              "Analyse my fit"
            )}
          </button>
          {!hasResume || !jdText.trim() ? (
            <span className="text-sm text-ink-faint">
              {!hasResume && !jdText.trim() ? "Add a resume and a job description to continue." : !hasResume ? "Add your resume to continue." : "Paste the job description to continue."}
            </span>
          ) : (
            <span className="text-sm text-ink-faint">Takes about 10 to 40 seconds.</span>
          )}
        </div>

        <HowItWorks />
        {recent.length > 0 && <Recent sessions={recent} />}
      </form>
    </Layout>
  );
}

function Setting({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="mb-1.5 text-sm font-medium text-ink-soft">{label}</p>
      {children}
    </div>
  );
}

function HowItWorks() {
  const steps = [
    {
      title: "Fit analysis",
      body: "Your resume is chunked into a vector store. For every skill the job asks for, the agent retrieves the strongest evidence and grades it as proven, partly shown or missing.",
    },
    {
      title: "Adaptive interview",
      body: "Questions come from your own projects and the gaps that matter most. Strong answers raise the level, weak ones lower it, and half-right answers get a follow-up.",
    },
    {
      title: "Debrief",
      body: "Every answer is marked against a rubric with a model answer. You leave with focus areas, curated resources and a day-by-day plan.",
    },
  ];
  return (
    <section className="mt-24 border-t border-rule pt-10" aria-labelledby="how-h">
      <h2 id="how-h" className="text-[1.3rem] font-semibold tracking-[-0.01em]">
        How a session runs
      </h2>
      <ol className="mt-6 grid gap-8 md:grid-cols-3">
        {steps.map((s, i) => (
          <li key={s.title} className="grid grid-cols-[2rem_1fr] gap-3">
            <span className="hand text-[1.6rem] leading-none">{i + 1}.</span>
            <div>
              <h3 className="font-semibold">{s.title}</h3>
              <p className="mt-1.5 max-w-[42ch] text-[0.95rem] leading-relaxed text-ink-soft">{s.body}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Recent({ sessions }: { sessions: SessionSummary[] }) {
  return (
    <section className="mt-16" aria-labelledby="recent-h">
      <h2 id="recent-h" className="mb-3 text-[1.05rem] font-semibold">
        Recent sessions
      </h2>
      <ul className="divide-y divide-rule overflow-hidden rounded-[10px] border border-rule bg-sheet">
        {sessions.slice(0, 5).map((s) => {
          const to = s.status === "completed" ? "report" : s.status === "interviewing" ? "interview" : "analysis";
          return (
            <li key={s.id}>
              <Link to={`/session/${s.id}/${to}`} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 hover:bg-paper/60">
                <span className="min-w-0">
                  <span className="font-medium">{s.role ?? "Untitled analysis"}</span>
                  <span className="text-ink-faint"> for {s.candidate ?? "you"}</span>
                </span>
                <span className="flex items-center gap-5 text-sm text-ink-soft">
                  {s.fit_score != null && <span>Fit {s.fit_score}</span>}
                  {s.overall_score != null && <span>Interview {s.overall_score}</span>}
                  <span className="text-ink-faint">{new Date(s.created_at).toLocaleDateString()}</span>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
