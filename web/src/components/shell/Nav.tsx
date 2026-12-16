"use client"

// The assistant's sessions as a list in the menu sheet, for screens below 1024 px (from there up they
// are picked in the assistant panel's title).
// The sheet also carries the controls the status bar has no room for on a phone.
import { ArrowRightLeft, FileText, MessageSquare, Moon, Plus, Sun } from "lucide-react"
import { useTheme } from "next-themes"
import { useAgent } from "@/components/AgentChat"
import { useAsOf } from "@/lib/as-of"
import { dayMonth } from "@/lib/format"
import { useI18n } from "@/lib/i18n"
import { useLayout } from "@/lib/layout"
import { cx, focusRing } from "@/lib/utils"

const kindIcon = { ask: MessageSquare, moves: ArrowRightLeft, summary: FileText } as const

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

/** The days the data covers, or why the database cannot be reached. */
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
        <span className={dbError ? "text-[var(--red)]" : ""}>{status}</span>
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
