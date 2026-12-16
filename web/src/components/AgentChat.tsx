"use client"

// The assistant, in sessions the way Claude and Cursor keep them: each session is one conversation,
// shown as a tab in the title bar, kept in this browser so a reload does not lose it. Besides free
// questions, two actions do what the old pages did: "ย้ายคน" asks for a staffing plan and shows it with
// the confirm button, and "สรุปกะ" writes the end-of-shift summary into the conversation.
import { ArrowRightLeft, ArrowUp, FileText } from "lucide-react"
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react"
import { Approval } from "@/components/Approval"
import { DemoScene } from "@/components/DemoScene"
import { InfoTip } from "@/components/InfoTip"
import { Mascot } from "@/components/Mascot"
import { MovesDiagram } from "@/components/MovesDiagram"
import { OUTBOX_CHANGED } from "@/components/Outbox"
import { api, type Answer, type Moves, type Summary } from "@/lib/api"
import { useAsOf } from "@/lib/as-of"
import { hhmm, num } from "@/lib/format"
import { useI18n, type Key } from "@/lib/i18n"
import { cx } from "@/lib/utils"

type Kind = "ask" | "moves" | "summary"
type Turn = {
  id: string
  kind: Kind
  q: string
  status: "loading" | "done" | "error"
  answer?: Answer
  moves?: Moves
  summary?: Summary
  error?: string
  /** what the lead decided on the draft, once they have */
  decided?: string
}
export type Session = { id: string; title: string; kind: Kind; turns: Turn[] }

type Agent = {
  sessions: Session[]
  active: Session | null
  select: (id: string) => void
  newSession: () => void
  close: (id: string) => void
  ask: (text: string) => void
  act: (kind: "moves" | "summary") => void
  decide: (turnId: string, message: string) => void
}
const AgentContext = createContext<Agent | null>(null)
const STORE = "sortdesk.sessions"
const uid = () => Math.random().toString(36).slice(2, 10)

export function AgentProvider({ children }: { children: React.ReactNode }) {
  const { asOf } = useAsOf()
  const { t } = useI18n()
  const [sessions, setSessions] = useState<Session[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const loaded = useRef(false)

  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(STORE) ?? "null") as { sessions: Session[]; active: string | null } | null
      if (saved?.sessions?.length) {
        // a reload cuts off any answer still on its way
        setSessions(saved.sessions.map((s) => ({ ...s, turns: s.turns.filter((x) => x.status !== "loading") })))
        setActiveId(saved.active)
      }
    } catch {}
    loaded.current = true
  }, [])
  useEffect(() => {
    if (loaded.current) localStorage.setItem(STORE, JSON.stringify({ sessions, active: activeId }))
  }, [sessions, activeId])

  const active = sessions.find((s) => s.id === activeId) ?? null

  const patch = useCallback((sid: string, tid: string, change: Partial<Turn>) => {
    setSessions((all) => all.map((s) => (s.id !== sid ? s : { ...s, turns: s.turns.map((x) => (x.id === tid ? { ...x, ...change } : x)) })))
  }, [])

  const start = useCallback(
    (kind: Kind, q: string, title: string) => {
      const tid = uid()
      const turn: Turn = { id: tid, kind, q, status: "loading" }
      let sid = activeId
      if (!sid || !sessions.some((s) => s.id === sid)) {
        sid = uid()
        // new sessions open on the right, like browser tabs
        setSessions((all) => [...all, { id: sid!, title, kind, turns: [turn] }])
        setActiveId(sid)
      } else {
        // an empty session takes its name from its first question
        setSessions((all) => all.map((s) => (s.id !== sid ? s : { ...s, title: s.turns.length ? s.title : title, turns: [...s.turns, turn] })))
      }
      const run = kind === "ask" ? api.ask(q, asOf) : kind === "moves" ? api.moves(asOf) : api.summary(asOf)
      run
        .then((data) => patch(sid!, tid, { status: "done", [kind === "ask" ? "answer" : kind]: data }))
        .catch((e: Error) => patch(sid!, tid, { status: "error", error: e.message }))
    },
    [activeId, sessions, asOf, patch],
  )

  const value: Agent = {
    sessions,
    active,
    select: setActiveId,
    newSession: () => setActiveId(null),
    close: (id) => {
      setSessions((all) => all.filter((s) => s.id !== id))
      if (id === activeId) setActiveId(null)
    },
    ask: (text) => start("ask", text, text.length > 24 ? `${text.slice(0, 23)}…` : text),
    act: (kind) =>
      start(
        kind,
        t(kind === "moves" ? "act_moves_q" : "act_summary_q"),
        t(kind === "moves" ? "title_moves" : "title_summary", { at: asOf.slice(11, 16) }),
      ),
    decide: (turnId, message) => {
      if (active) patch(active.id, turnId, { decided: message })
      window.dispatchEvent(new Event(OUTBOX_CHANGED))
    },
  }
  return <AgentContext.Provider value={value}>{children}</AgentContext.Provider>
}

export function useAgent(): Agent {
  const ctx = useContext(AgentContext)
  if (!ctx) throw new Error("AgentProvider is missing")
  return ctx
}

const chip =
  "inline-flex h-7 items-center gap-1.5 rounded-lg border border-line bg-raise px-2 text-[12px] text-mute transition-colors hover:border-faint hover:text-ink disabled:opacity-40"

function Composer({ draft, setDraft }: { draft: string; setDraft: (v: string) => void }) {
  const { t } = useI18n()
  const { asOf } = useAsOf()
  const { ask, act, active } = useAgent()
  const busy = active?.turns.some((x) => x.status === "loading") ?? false
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (!draft.trim()) return
        ask(draft.trim())
        setDraft("")
      }}
    >
      <div className="flex gap-1">
        <button type="button" className={chip} disabled={busy || !asOf} onClick={() => act("moves")}>
          <ArrowRightLeft className="size-3.5" aria-hidden="true" />
          {t("act_moves")}
        </button>
        <button type="button" className={chip} disabled={busy || !asOf} onClick={() => act("summary")}>
          <FileText className="size-3.5" aria-hidden="true" />
          {t("act_summary")}
        </button>
      </div>
      <div className="relative">
        <textarea
          id="ask-question"
          aria-label={t("question")}
          placeholder={t("ask_placeholder")}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            // Enter asks, Shift+Enter writes a new line
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }
          }}
          maxLength={500}
          rows={3}
          className="w-full resize-none rounded-xl border border-line bg-raise py-2.5 pl-3 pr-11 text-[13px] leading-5 text-ink outline-none placeholder:text-faint focus:border-faint"
        />
        <button
          id="ask-go"
          type="submit"
          aria-label={t("send")}
          disabled={busy || !asOf || !draft.trim()}
          className="absolute bottom-2.5 right-2.5 grid size-7 place-items-center rounded-lg bg-[var(--acc-strong)] text-[var(--on-acc)] transition-opacity disabled:opacity-35"
        >
          <ArrowUp className="size-4" aria-hidden="true" />
        </button>
      </div>
    </form>
  )
}

function Source({ source, model }: { source?: string | null; model?: string | null }) {
  const { t } = useI18n()
  return (
    <p className="flex flex-wrap items-center gap-x-2 text-xs text-faint">
      {source && (
        <span>
          {t("figures_from")} <span className="font-mono">{source}</span> ·
        </span>
      )}
      <span>{model ? t("answered_by", { model }) : t("answered_sql")}</span>
    </p>
  )
}

function Draft({ turn, threadId, draft }: { turn: Turn; threadId: string; draft: string | null }) {
  const { decide } = useAgent()
  if (turn.decided) return <p className="rounded-lg bg-grid px-3 py-2 text-[13px] text-mute">{turn.decided}</p>
  if (!draft) return null
  return <Approval id="ask-approval" key={threadId} threadId={threadId} draft={draft} onDone={(m) => decide(turn.id, m)} />
}

function SummaryReport({ s }: { s: Summary }) {
  const { t } = useI18n()
  const role = (r: string) => t(`stage_${r}` as Key)
  const figures: [string, number, boolean][] = [
    [t("k_in"), s.received, false],
    [t("k_out"), s.dispatched, false],
    [t("k_backlog"), s.backlog, false],
    [t("sum_late"), s.late_trucks.length, s.late_trucks.length > 0],
  ]
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-line bg-raise p-3">
      <p className="num text-xs text-faint">
        {hhmm(s.shift_start)}–{hhmm(s.shift_end)} · {t("chart_time")} {hhmm(s.as_of)}
      </p>
      <dl className="grid grid-cols-4 gap-2">
        {figures.map(([label, value, bad]) => (
          <div key={label} className="flex min-w-0 flex-col">
            <dt className="truncate text-[11px] text-faint">{label}</dt>
            <dd className={cx("num text-base font-medium", bad ? "text-[var(--red)]" : "text-ink")}>{num(value)}</dd>
          </div>
        ))}
      </dl>
      <div className="border-t border-line pt-2">
        <h4 className="text-xs font-medium text-ink">{t("sum_late")}</h4>
        {s.late_trucks.length === 0 ? (
          <p className="mt-1 text-[13px] text-mute">{t("no_late")}</p>
        ) : (
          <ul className="mt-1 flex flex-col gap-1.5 text-[13px]">
            {s.late_trucks.map((l) => (
              <li key={l.trip_id}>
                <span className="text-ink">{l.destination}</span>{" "}
                <span className="num text-[var(--red)]">{t("minutes_short", { n: `+${num(l.late_minutes)}` })}</span>
                <span className="num text-faint">
                  {" "}
                  · {hhmm(l.planned_departure)} → {l.departed_at ? hhmm(l.departed_at) : t("not_left")}
                </span>
                <span className="block text-xs text-mute">{l.causes[0]?.text ?? t("no_cause")}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="grid grid-cols-2 gap-3 border-t border-line pt-2 text-[13px]">
        <div className="min-w-0">
          <h4 className="text-xs font-medium text-ink">{t("sum_gaps")}</h4>
          <p className="mt-1 text-mute">{s.staffing_gaps.length ? s.staffing_gaps.join(" · ") : "—"}</p>
        </div>
        <div className="min-w-0">
          <h4 className="text-xs font-medium text-ink">{t("sum_moves")}</h4>
          {s.moves.length === 0 ? (
            <p className="mt-1 text-mute">{t("moves_none")}</p>
          ) : (
            <ul className="mt-1 text-mute">
              {s.moves.map((m, i) => (
                <li key={i}>
                  {role(m.from_role)} → {role(m.to_role)} · <span className="num">{t("people", { n: m.people })}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      <details className="border-t border-line pt-2 text-[13px]">
        <summary className="cursor-pointer text-xs text-mute hover:text-ink">{t("sum_text")}</summary>
        <pre className="mt-2 whitespace-pre-wrap font-sans text-[13px] leading-5 text-mute">{s.text}</pre>
        <button type="button" className={cx(chip, "mt-2")} onClick={() => navigator.clipboard.writeText(s.text)}>
          {t("copy")}
        </button>
      </details>
      <p className="text-xs text-faint">
        {t("sources")}: <span className="font-mono">{s.sources.join(", ")}</span>
      </p>
    </div>
  )
}

function TurnView({ turn }: { turn: Turn }) {
  const { t } = useI18n()
  const a = turn.answer
  const m = turn.moves
  return (
    <div className="flex flex-col gap-3">
      <p className="ml-auto max-w-[85%] rounded-xl border border-line bg-raise px-3 py-2 text-[13px] text-ink">
        {turn.kind !== "ask" && (
          <span className="mr-1.5 inline-flex items-center rounded bg-[var(--acc-bg)] px-1.5 text-[11px] text-[var(--acc-ink)]">
            {t(turn.kind === "moves" ? "act_moves" : "act_summary")}
          </span>
        )}
        {turn.q}
      </p>
      {turn.status === "loading" ? (
        <p role="status" className="text-[13px] text-mute">
          {t("loading")}
        </p>
      ) : turn.status === "error" ? (
        <p role="alert" className="text-[13px] text-[var(--red)]">
          {t("failed", { why: turn.error ?? "" })}
        </p>
      ) : a ? (
        <>
          <p className={cx("whitespace-pre-line text-[13px] leading-5", a.kind === "answer" ? "text-ink" : "text-mute")}>{a.text}</p>
          <Source source={a.source} model={a.model} />
          {a.numbers.length > 0 && (
            <details className="text-[13px]">
              <summary className="cursor-pointer text-mute hover:text-ink">{t("where_numbers")}</summary>
              <ul className="mt-2 space-y-1 text-xs">
                {a.numbers.map((n, i) => (
                  <li key={i} className="flex justify-between gap-3">
                    <span className="num font-medium text-ink">{n.value}</span>
                    <span className="text-right font-mono text-faint">{n.source}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <Draft turn={turn} threadId={a.thread_id} draft={a.draft} />
        </>
      ) : m ? (
        <>
          <p className="whitespace-pre-line text-[13px] leading-5 text-ink">{m.text}</p>
          {m.moves.length > 0 && (
            <div className="rounded-xl border border-line bg-raise p-3 [&>#moves-diagram]:mt-0 [&>#moves-diagram]:border-0 [&>#moves-diagram]:pt-0">
              <MovesDiagram moves={m.moves} heads={m.heads} />
            </div>
          )}
          <Source source={m.source} model={m.model} />
          <Draft turn={turn} threadId={m.thread_id} draft={m.draft} />
        </>
      ) : turn.summary ? (
        <SummaryReport s={turn.summary} />
      ) : null}
    </div>
  )
}

/** Fills the panel or the sheet it is mounted in. */
export function AgentChat() {
  const { t } = useI18n()
  const { active } = useAgent()
  const [draft, setDraft] = useState("")
  const end = useRef<HTMLDivElement>(null)
  const count = active?.turns.length ?? 0
  const last = active?.turns[count - 1]?.status
  useEffect(() => {
    // braces matter: newer browsers return a promise here, which React would take for a cleanup
    end.current?.scrollIntoView({ block: "end" })
  }, [count, last, active?.id])
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div id="ask-result" className="flex-1 space-y-5 overflow-y-auto p-3">
        {active && active.turns.length ? (
          active.turns.map((x) => <TurnView key={x.id} turn={x} />)
        ) : (
          <>
            <p className="text-[13px] text-mute">{t("agent_intro")}</p>
            <ul className="flex flex-col gap-1">
              {(["q1", "q2", "q3"] as const).map((k) => (
                <li key={k}>
                  <button
                    type="button"
                    className="w-full rounded-lg border border-line bg-raise px-2.5 py-1.5 text-left text-[13px] text-mute transition-colors hover:border-faint hover:text-ink"
                    onClick={() => setDraft(t(k))}
                  >
                    {t(k)}
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
        <DemoScene />
        <div ref={end} />
      </div>
      <div className="p-3">
        <Composer draft={draft} setDraft={setDraft} />
      </div>
    </div>
  )
}

/** The title row of the panel: the session's name; the sheet has its own. */
export function AgentTitle() {
  const { t } = useI18n()
  const { active } = useAgent()
  return (
    <span className="flex min-w-0 items-center gap-2 text-[13px] font-medium">
      <Mascot className="size-6 shrink-0" />
      <span className="truncate">{active?.title ?? t("agent_title")}</span>
      <InfoTip text={t("ask_hint")} />
    </span>
  )
}
