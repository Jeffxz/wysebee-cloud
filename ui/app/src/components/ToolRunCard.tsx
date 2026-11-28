import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ChevronRight, Trash2, Wrench } from "lucide-react";
import { cn, muted } from "@shared/cn";
import type { ToolRun } from "../activity";
import type { AgentToolCall } from "../api";
import type { ChatAgent } from "../agents";
import { AgentAvatar } from "./common/AgentAvatar";

const OUTCOME_STYLE: Record<AgentToolCall["outcome"], string> = {
  ok: "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300",
  failed: "bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-300",
  refused: "bg-amber-50 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300",
  timed_out: "bg-amber-50 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300",
};

/** How many of the run's tool names its summary shows before "+n more". */
const NAMES_SHOWN = 3;

function Arguments({ value }: { value: unknown }) {
  const { t } = useTranslation();
  const empty = value === null || value === undefined || (typeof value === "object" && Object.keys(value as object).length === 0);
  if (empty) return <p className={cn(muted, "text-xs")}>{t("activity.calls.noArguments")}</p>;
  return (
    <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-all rounded bg-stone-50 px-2 py-1.5 font-mono text-[11px] leading-4 dark:bg-stone-800">
      {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
    </pre>
  );
}

/**
 * One run of an agent's tool calls on the Activity page (ActivityView, 2026-11-28): the agent,
 * how many tools the AI app used and which, how many did not answer, and when; opened, each call
 * — its tool, outcome, arguments as sent (secrets redacted by the cloud) and why it did not
 * answer. Quieter than a notification: never New. Its trash button deletes the whole run.
 */
export function ToolRunCard({ run, agent, when, onDelete }: { run: ToolRun; agent: ChatAgent | undefined; when: (iso: string) => string; onDelete: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const label = agent?.label ?? `@${run.agent}`;
  const names = [...new Set(run.calls.map((c) => c.tool))];
  const unanswered = run.calls.filter((c) => c.outcome !== "ok").length;
  const newest = run.calls[0].created_at;
  const oldest = run.calls[run.calls.length - 1].created_at;
  const title = t("activity.calls.title", { count: run.calls.length });
  return (
    <li className="rounded-lg border border-dashed border-stone-200 px-4 py-3 dark:border-stone-700" data-testid="tool-run">
      <div className="mb-1.5 flex items-center gap-2">
        <AgentAvatar avatar={agent?.avatar} label={label} size={22} />
        <span className="truncate text-xs font-medium">{label}</span>
      </div>
      <div className="flex items-baseline gap-2">
        <button
          type="button"
          className="flex min-w-0 flex-1 items-baseline gap-1.5 text-left"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          data-track="Activity tool run"
        >
          <ChevronRight size={14} className={cn("shrink-0 self-center text-stone-400 transition-transform", open && "rotate-90")} aria-hidden />
          <Wrench size={13} className="shrink-0 self-center text-stone-400" aria-hidden />
          <h2 className="min-w-0 truncate text-sm font-semibold">{title}</h2>
          <span className={cn(muted, "min-w-0 truncate font-mono text-xs")}>
            {names.slice(0, NAMES_SHOWN).join(", ")}
            {names.length > NAMES_SHOWN && ` ${t("activity.calls.more", { count: names.length - NAMES_SHOWN })}`}
          </span>
        </button>
        {unanswered > 0 && (
          <span className="shrink-0 rounded-full bg-red-50 px-2 text-[11px] font-medium leading-5 text-red-700 dark:bg-red-900/30 dark:text-red-300">
            {t("activity.calls.unanswered", { count: unanswered })}
          </span>
        )}
        <time className={cn(muted, "shrink-0 text-xs")} dateTime={newest}>
          {when(oldest) === when(newest) ? when(newest) : t("activity.calls.between", { from: when(oldest), to: when(newest) })}
        </time>
        <button
          type="button"
          className="shrink-0 self-center rounded p-1 text-stone-400 hover:bg-stone-100 hover:text-red-600 dark:hover:bg-stone-700"
          onClick={onDelete}
          aria-label={t("activity.delete", { title: `${label}: ${title}` })}
          title={t("activity.delete", { title: `${label}: ${title}` })}
          data-track="Activity delete tool run"
        >
          <Trash2 size={14} aria-hidden />
        </button>
      </div>
      {open && (
        <ol className="mt-3 flex flex-col gap-3 border-l border-stone-200 pl-3 dark:border-stone-700" aria-label={title}>
          {/* Oldest first: the order the AI app made them in. */}
          {[...run.calls].reverse().map((c) => (
            <li key={c.id} className="flex flex-col gap-1">
              <div className="flex flex-wrap items-baseline gap-2">
                <span className="font-mono text-xs font-semibold">{c.tool}</span>
                <span className={cn("rounded px-1.5 text-[11px] font-medium leading-5", OUTCOME_STYLE[c.outcome])}>{t(`activity.calls.outcome.${c.outcome}`)}</span>
                {c.source === "page" && <span className={cn(muted, "text-[11px]")}>{t("activity.calls.fromPage")}</span>}
                <time className={cn(muted, "ml-auto text-[11px]")} dateTime={c.created_at}>
                  {when(c.created_at)}
                </time>
              </div>
              <Arguments value={c.arguments} />
              {c.detail && <p className="text-xs text-stone-600 dark:text-stone-300">{c.detail}</p>}
            </li>
          ))}
        </ol>
      )}
    </li>
  );
}
