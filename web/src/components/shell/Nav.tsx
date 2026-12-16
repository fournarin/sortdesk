"use client"

// The assistant's sessions: tabs in the title bar from 1024 px, a list in the menu sheet below that.
// The sheet also carries the controls the status bar has no room for on a phone.
import { ArrowRightLeft, FileText, MessageSquare, Moon, Plus, Sun, X } from "lucide-react"
import { useTheme } from "next-themes"
import { useAgent } from "@/components/AgentChat"
import { Tooltip } from "@/components/Tooltip"
import { useAsOf } from "@/lib/as-of"
import { dayMonth } from "@/lib/format"
import { useI18n } from "@/lib/i18n"
import { useLayout, useWide } from "@/lib/layout"
import { cx, focusRing } from "@/lib/utils"

const kindIcon = { ask: MessageSquare, moves: ArrowRightLeft, summary: FileText } as const

function useOpenChat() {
  const { chat, toggleChat, setSheet } = useLayout()
  const wide = useWide()
  return () => {
    if (!wide) setSheet("chat")
    else if (chat === "closed") toggleChat()
  }
}

/** The assistant's sessions as tabs beside the logo, the way an editor keeps open files. The page itself
 * is always the desk; a tab only picks which conversation the panel shows. */
export function SessionTabs() {
  const { t } = useI18n()
  const { sessions, active, select, newSession, close } = useAgent()
  const { chat } = useLayout()
  const openChat = useOpenChat()
  return (
    <nav aria-label={t("s_list")} className="hidden min-w-0 shrink lg:flex lg:items-center lg:gap-1">
      <ul role="list" className="flex min-w-0 items-center gap-0.5 overflow-x-auto [scrollbar-width:none]">
        {sessions.map((s) => {
          const Icon = kindIcon[s.kind]
          const on = chat === "open" && active?.id === s.id
          return (
            <li key={s.id} className="group relative shrink-0">
              <button
                type="button"
                aria-current={on ? "true" : undefined}
                title={s.title}
                onClick={() => {
                  select(s.id)
                  openChat()
                }}
                className={cx(
                  "flex h-8 max-w-[11rem] items-center gap-1.5 rounded-md pl-2 pr-6 text-[13px] transition-colors",
                  on ? "bg-grid font-medium text-ink" : "text-mute hover:bg-grid/60 hover:text-ink",
                  focusRing,
                )}
              >
                <Icon className={cx("size-3.5 shrink-0", on ? "text-[var(--acc-ink)]" : "text-faint")} aria-hidden="true" />
                <span className="truncate">{s.title}</span>
              </button>
              <button
                type="button"
                aria-label={t("s_close", { name: s.title })}
                onClick={() => close(s.id)}
                className={cx(
                  "absolute right-1 top-1/2 grid size-5 -translate-y-1/2 place-items-center rounded text-faint transition-opacity hover:bg-line hover:text-ink",
                  on ? "opacity-100" : "opacity-0 focus-visible:opacity-100 group-hover:opacity-100",
                  focusRing,
                )}
              >
                <X className="size-3" aria-hidden="true" />
              </button>
            </li>
          )
        })}
      </ul>
      <Tooltip content={t("s_new")} side="bottom" showArrow={false} sideOffset={6} triggerAsChild>
        <button
          type="button"
          aria-label={t("s_new")}
          onClick={() => {
            newSession()
            openChat()
          }}
          className={cx(
            "flex h-8 shrink-0 items-center gap-1 rounded-md px-2 text-[13px] text-faint transition-colors hover:bg-grid hover:text-ink",
            focusRing,
          )}
        >
          <Plus className="size-4" aria-hidden="true" />
          {sessions.length === 0 && <span>{t("s_new")}</span>}
        </button>
      </Tooltip>
    </nav>
  )
}

/** The same sessions as a list, for the menu sheet on a phone. */
export function SessionLinks() {
  const { t } = useI18n()
  const { sessions, active, select, newSession } = useAgent()
  const { setSheet } = useLayout()
  const row = "flex h-9 w-full items-center gap-2 rounded-md px-2 text-left text-[13px] transition-colors"
  return (
    <div className="flex flex-col gap-1">
      <h2 className="px-2 text-xs text-faint">{t("s_list")}</h2>
      <ul role="list" className="flex flex-col gap-0.5">
        {sessions.length === 0 && <li className="px-2 py-1 text-[13px] text-faint">{t("s_empty")}</li>}
        {sessions.map((s) => {
          const Icon = kindIcon[s.kind]
          return (
            <li key={s.id}>
              <button
                type="button"
                onClick={() => {
                  select(s.id)
                  setSheet("chat")
                }}
                className={cx(row, active?.id === s.id ? "bg-grid font-medium text-ink" : "text-mute hover:text-ink", focusRing)}
              >
                <Icon className="size-4 shrink-0" aria-hidden="true" />
                <span className="truncate">{s.title}</span>
              </button>
            </li>
          )
        })}
        <li>
          <button
            type="button"
            onClick={() => {
              newSession()
              setSheet("chat")
            }}
            className={cx(row, "text-mute hover:text-ink", focusRing)}
          >
            <Plus className="size-4 shrink-0" aria-hidden="true" />
            {t("s_new")}
          </button>
        </li>
      </ul>
    </div>
  )
}

/** "Simulated data" and the days the data covers, or why the database cannot be reached. */
export function DataStatus({ className }: { className?: string }) {
  const { t, lang } = useI18n()
  const { range, dbError } = useAsOf()
  const status = dbError
    ? t("db_down", { why: dbError })
    : range
      ? t("data_range", { from: dayMonth(range.first, lang), to: dayMonth(range.last, lang) })
      : "…"
  return (
    <span role="status" className={cx("inline-flex min-w-0 items-center gap-2", className)}>
      <span className={cx("size-1.5 shrink-0 rounded-full", dbError ? "bg-[var(--red)]" : "bg-[var(--good)]")} aria-hidden="true" />
      <span className="truncate">
        {t("simulated")} · <span className={dbError ? "text-[var(--red)]" : ""}>{status}</span>
      </span>
    </span>
  )
}

export function LangSwitch({ className }: { className?: string }) {
  const { t, lang, setLang } = useI18n()
  return (
    <div className={cx("flex gap-0.5", className)} role="group" aria-label={t("lang")}>
      {(["th", "en"] as const).map((l) => (
        <button
          key={l}
          type="button"
          aria-pressed={lang === l}
          onClick={() => setLang(l)}
          className={cx(
            "h-6 rounded px-1.5 transition-colors",
            lang === l ? "bg-grid font-medium text-ink" : "text-faint hover:text-ink",
            focusRing,
          )}
        >
          {l === "th" ? "ไทย" : "EN"}
        </button>
      ))}
    </div>
  )
}

export function ThemeButton({ className }: { className?: string }) {
  const { t } = useI18n()
  const { resolvedTheme, setTheme } = useTheme()
  return (
    <button
      type="button"
      aria-label={t("theme")}
      className={cx("inline-flex h-6 items-center gap-1.5 rounded px-1.5 text-faint transition-colors hover:bg-grid hover:text-ink", focusRing, className)}
      onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
    >
      <Sun className="hidden size-3.5 dark:block" aria-hidden="true" />
      <Moon className="size-3.5 dark:hidden" aria-hidden="true" />
      <span>{t("theme_short")}</span>
    </button>
  )
}
