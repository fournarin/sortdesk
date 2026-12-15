"use client"

// The assistant: a question box at the bottom, the answer above it, and the draft to confirm.
// Its state lives in AgentProvider, so closing the panel or the sheet does not lose the conversation.
import { ArrowUp } from "lucide-react"
import { createContext, useContext, useState } from "react"
import { Approval } from "@/components/Approval"
import { DemoScene } from "@/components/DemoScene"
import { Notice } from "@/components/Notice"
import { OUTBOX_CHANGED } from "@/components/Outbox"
import { InfoTip } from "@/components/InfoTip"
import { Mascot } from "@/components/Mascot"
import { api, type Answer } from "@/lib/api"
import { useAsOf } from "@/lib/as-of"
import { useI18n } from "@/lib/i18n"
import { useRequest } from "@/lib/use-request"

type Agent = {
  asked: string | null
  notice: string | null
  setNotice: (m: string | null) => void
  req: ReturnType<typeof useRequest<Answer>>
  ask: (text: string) => void
}
const AgentContext = createContext<Agent | null>(null)

export function AgentProvider({ children }: { children: React.ReactNode }) {
  const { asOf } = useAsOf()
  const [asked, setAsked] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const req = useRequest<Answer>()
  const ask = (text: string) => {
    setAsked(text)
    setNotice(null)
    req.run(() => api.ask(text, asOf))
  }
  return <AgentContext.Provider value={{ asked, notice, setNotice, req, ask }}>{children}</AgentContext.Provider>
}

function useAgent(): Agent {
  const ctx = useContext(AgentContext)
  if (!ctx) throw new Error("AgentProvider is missing")
  return ctx
}

function Composer({ draft, setDraft }: { draft: string; setDraft: (v: string) => void }) {
  const { t } = useI18n()
  const { asOf } = useAsOf()
  const { ask, req } = useAgent()
  return (
    <form
      className="relative"
      onSubmit={(e) => {
        e.preventDefault()
        if (!draft.trim()) return
        ask(draft.trim())
        setDraft("")
      }}
    >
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
        disabled={req.loading || !asOf || !draft.trim()}
        className="absolute bottom-2.5 right-2.5 grid size-7 place-items-center rounded-lg bg-[var(--acc-strong)] text-[var(--on-acc)] transition-opacity disabled:opacity-35"
      >
        <ArrowUp className="size-4" aria-hidden="true" />
      </button>
    </form>
  )
}

function Exchange() {
  const { t } = useI18n()
  const { asked, req, setNotice } = useAgent()
  const a = req.data
  return (
    <div id="ask-result" className="flex flex-col gap-3">
      <p className="ml-auto max-w-[85%] rounded-xl border border-line bg-raise px-3 py-2 text-[13px] text-ink">{asked}</p>
      {req.loading ? (
        <p role="status" className="text-[13px] text-gray-500 dark:text-gray-400">{t("loading")}</p>
      ) : req.error ? (
        <p role="alert" className="text-[13px] text-danger">{t("failed", { why: req.error })}</p>
      ) : a ? (
        <>
          <p id="ask-answer" aria-live="polite" className={`whitespace-pre-line text-[13px] leading-5 ${a.kind === "answer" ? "text-gray-900 dark:text-gray-50" : "text-gray-500 dark:text-gray-400"}`}>
            {a.text}
          </p>
          <p id="ask-source" className="flex flex-wrap items-center gap-x-2 text-xs text-gray-500 dark:text-gray-400">
            {a.source && <span>{t("figures_from")} <span className="font-mono">{a.source}</span> ·</span>}
            <span>{a.model ? t("answered_by", { model: a.model }) : t("answered_sql")}</span>
          </p>
          {a.numbers.length > 0 && (
            <details id="ask-numbers" className="text-[13px]">
              <summary className="cursor-pointer text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-gray-50">{t("where_numbers")}</summary>
              <ul className="mt-2 space-y-1 text-xs">
                {a.numbers.map((n, i) => (
                  <li key={i} className="flex justify-between gap-3">
                    <span className="num font-medium text-gray-900 dark:text-gray-50">{n.value}</span>
                    <span className="text-right font-mono text-gray-500 dark:text-gray-400">{n.source}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {a.draft && (
            <Approval
              id="ask-approval"
              key={a.thread_id}
              threadId={a.thread_id}
              draft={a.draft}
              onDone={(m) => {
                req.clear()
                setNotice(m)
                window.dispatchEvent(new Event(OUTBOX_CHANGED))
              }}
            />
          )}
        </>
      ) : null}
    </div>
  )
}

/** Fills the panel or the sheet it is mounted in. */
export function AgentChat() {
  const { t } = useI18n()
  const { asked, notice } = useAgent()
  const [draft, setDraft] = useState("")
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex-1 space-y-3 overflow-y-auto p-3">
        <Notice message={notice} />
        {asked ? (
          <Exchange />
        ) : (
          <>
            <p className="text-[13px] text-gray-500 dark:text-gray-400">{t("agent_intro")}</p>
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
      </div>
      <div className="p-3">
        <Composer draft={draft} setDraft={setDraft} />
      </div>
    </div>
  )
}

/** The title row of the panel; the sheet has its own. */
export function AgentTitle() {
  const { t } = useI18n()
  return (
    <span className="flex items-center gap-2 text-[13px] font-medium">
      <Mascot className="size-6" />
      {t("agent_title")}
      <InfoTip text={t("ask_hint")} />
    </span>
  )
}
