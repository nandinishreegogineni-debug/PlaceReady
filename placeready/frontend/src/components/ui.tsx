import { AlertTriangle, Check, CircleDashed, X } from "lucide-react";
import type { ReactNode } from "react";
import type { MatchStatus, Priority } from "../lib/types";

/* ------------------------------------------------------------------ Mark --
   The examiner's red-pen circle around a score. The one loud element in the
   interface: it appears on the fit score, every graded answer and the debrief. */
const CIRCLE =
  "M93 15 C78 3 31 3 14 21 C1 36 7 63 40 71 C71 78 109 66 113 43 C116 26 101 12 74 9";

export function Mark({
  value,
  outOf,
  size = "md",
  animate = true,
  label,
}: {
  value: string | number;
  outOf?: string;
  size?: "sm" | "md" | "lg";
  animate?: boolean;
  label?: string;
}) {
  const dims = { sm: "w-[74px] h-[50px]", md: "w-[120px] h-[82px]", lg: "w-[190px] h-[128px]" }[size];
  const text = { sm: "text-2xl", md: "text-[2.6rem]", lg: "text-[4.4rem]" }[size];
  return (
    <div className={`relative inline-grid place-items-center shrink-0 ${dims}`} role="img" aria-label={label ?? `${value}${outOf ? ` ${outOf}` : ""}`}>
      <svg viewBox="0 0 120 80" className="absolute inset-0 h-full w-full overflow-visible" aria-hidden>
        <path
          d={CIRCLE}
          pathLength={100}
          fill="none"
          stroke="var(--color-pen)"
          strokeWidth={size === "lg" ? 2.6 : 2.2}
          strokeLinecap="round"
          className={animate ? "draw" : undefined}
          style={{ ["--len" as string]: 100 }}
        />
      </svg>
      <span className={`hand relative font-bold leading-none ${text} ${animate ? "ink-in" : ""}`}>
        {value}
        {outOf && <span className="ml-0.5 align-top text-[0.38em] font-normal">{outOf}</span>}
      </span>
    </div>
  );
}

export function Remark({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <p className={`hand ink-in text-[1.35rem] leading-snug ${className}`}>{children}</p>;
}

/* ------------------------------------------------------------- StatusTag -- */
const STATUS: Record<MatchStatus, { label: string; icon: ReactNode; cls: string }> = {
  matched: { label: "Proven", icon: <Check size={14} strokeWidth={2.6} />, cls: "text-good bg-good-wash" },
  partial: { label: "Partly shown", icon: <CircleDashed size={14} strokeWidth={2.4} />, cls: "text-[#8a6408] bg-warn-wash" },
  missing: { label: "Missing", icon: <X size={14} strokeWidth={2.6} />, cls: "text-pen bg-pen-wash" },
};

export function StatusTag({ status }: { status: MatchStatus }) {
  const s = STATUS[status];
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[0.8rem] font-semibold whitespace-nowrap ${s.cls}`}>
      {s.icon}
      {s.label}
    </span>
  );
}

const PRIORITY: Record<Priority, string> = {
  high: "text-pen border-pen/40",
  medium: "text-[#8a6408] border-warn/50",
  low: "text-ink-soft border-rule-strong",
};

export function PriorityTag({ priority }: { priority: Priority }) {
  return (
    <span className={`inline-flex rounded-md border px-1.5 py-px text-[0.75rem] font-semibold capitalize ${PRIORITY[priority]}`}>
      {priority} priority
    </span>
  );
}

/* ------------------------------------------------------------------ Pips -- */
export function Pips({ level, max = 5, label = true }: { level: number; max?: number; label?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2" aria-label={`Difficulty ${level} of ${max}`}>
      <span className="inline-flex gap-[3px]" aria-hidden>
        {Array.from({ length: max }, (_, i) => (
          <span key={i} className={`h-2.5 w-[7px] rounded-[2px] ${i < level ? "bg-ink" : "bg-rule"}`} />
        ))}
      </span>
      {label && <span className="text-sm text-ink-soft">Level {level}</span>}
    </span>
  );
}

/* -------------------------------------------------------------- HBarList --
   Single-series horizontal bars with the value at the tip. */
export function HBarList({
  rows,
  max,
  format = (v) => String(v),
}: {
  rows: { label: string; value: number; hint?: string }[];
  max: number;
  format?: (v: number) => string;
}) {
  return (
    <ul className="space-y-4">
      {rows.map((r) => (
        <li key={r.label} className="group">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 truncate text-[0.92rem] text-ink" title={r.label}>
              {r.label}
            </span>
            <span className="shrink-0 text-sm font-semibold text-ink">{format(r.value)}</span>
          </div>
          <div className="mt-1.5 h-2.5 rounded-r-[4px] bg-rule/70">
            <div
              className="h-2.5 rounded-r-[4px] bg-blue transition-[width] duration-500 group-hover:bg-blue-deep"
              style={{ width: `${Math.max(1.5, (r.value / max) * 100)}%` }}
            />
          </div>
          {r.hint && <p className="mt-1 text-xs text-ink-faint">{r.hint}</p>}
        </li>
      ))}
    </ul>
  );
}

/* --------------------------------------------------------------- Columns --
   Score per question (0-10) with the difficulty of each question underneath:
   two measures, one axis; difficulty is shown as pips, never a second scale. */
export function ScoreColumns({
  items,
}: {
  items: { label: string; score: number; difficulty: number; topic: string; skipped?: boolean; followUp?: boolean }[];
}) {
  const H = 160;
  return (
    <div>
      <div className="relative pl-8">
        {[0, 5, 10].map((t) => (
          <div key={t} className="absolute left-0 right-0 flex items-center" style={{ bottom: (t / 10) * H + 22, transform: "translateY(50%)" }}>
            <span className="w-6 text-right text-xs text-ink-faint">{t}</span>
            <span className="ml-2 h-px flex-1 bg-rule" />
          </div>
        ))}
        <div className="relative flex items-end gap-2 sm:gap-4" style={{ height: H + 22 }}>
          {items.map((it) => (
            <div key={it.label} className="group relative flex flex-1 flex-col items-center justify-end" style={{ height: H + 22 }}>
              <span className="mb-1 text-sm font-semibold text-ink">{it.skipped ? "skip" : it.score.toFixed(1)}</span>
              <span
                className={`w-full max-w-6 rounded-t-[4px] ${it.skipped ? "bg-rule-strong" : "bg-blue group-hover:bg-blue-deep"}`}
                style={{ height: Math.max(3, (it.score / 10) * H) }}
              />
              <span className="mt-1.5 h-4 text-xs text-ink-soft">{it.label}</span>
              <span className="pointer-events-none absolute bottom-full z-10 mb-1 w-48 rounded-md bg-ink px-2.5 py-1.5 text-xs text-white opacity-0 shadow-lg transition-opacity group-hover:opacity-100">
                <span className="block font-semibold">{it.topic}</span>
                {it.followUp ? "Follow-up, " : ""}level {it.difficulty}, {it.skipped ? "skipped" : `${it.score.toFixed(1)}/10`}
              </span>
            </div>
          ))}
        </div>
      </div>
      <div className="mt-2 flex gap-2 pl-8 sm:gap-4" aria-label="Difficulty per question">
        {items.map((it) => (
          <div key={it.label} className="flex flex-1 justify-center">
            <span className="inline-flex flex-col-reverse gap-[2px]" aria-label={`Level ${it.difficulty}`}>
              {Array.from({ length: 5 }, (_, i) => (
                <span key={i} className={`h-[5px] w-3 rounded-[1px] ${i < it.difficulty ? "bg-ink" : "bg-rule"}`} />
              ))}
            </span>
          </div>
        ))}
      </div>
      <p className="mt-2 pl-8 text-xs text-ink-faint">Bars show the score out of 10. The stack under each bar is that question's difficulty level.</p>
    </div>
  );
}

/* ------------------------------------------------------------- Misc bits -- */
export function ErrorNote({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div role="alert" className="flex items-start gap-3 rounded-lg border border-pen/30 bg-pen-wash px-4 py-3 text-[0.95rem] text-ink">
      <AlertTriangle size={18} className="mt-0.5 shrink-0 text-pen" />
      <div className="flex-1">{children}</div>
      {action}
    </div>
  );
}

export function SectionTitle({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mb-4 flex items-baseline justify-between gap-4">
      <h2 className="text-[1.3rem] font-semibold tracking-[-0.01em] text-ink">{children}</h2>
      {aside}
    </div>
  );
}

export function Dots() {
  return (
    <span className="inline-flex gap-1" aria-hidden>
      {[0, 1, 2].map((i) => (
        <span key={i} className="pulse h-1.5 w-1.5 rounded-full bg-current" style={{ animationDelay: `${i * 160}ms` }} />
      ))}
    </span>
  );
}

export function kindLabel(kind: string) {
  return kind === "project" ? "Project deep-dive" : kind === "behavioral" ? "Behavioral" : "Technical";
}
