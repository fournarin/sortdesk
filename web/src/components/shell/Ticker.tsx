"use client"

// One line in the title bar that steps through what is worth knowing about the shift right now:
// where it stands, what went wrong, and what to do about it. Every line is worked out from the same
// overview the desk shows, so the ticker never says anything the cards and the chart do not back up.
// It pauses while the pointer or the keyboard is on it, and the dots pick a line by hand.
import { useEffect, useMemo, useState } from "react"
import type { Overview } from "@/lib/api"
import { hhmm, minutesBetween, num } from "@/lib/format"
import { useI18n, type Key, type Lang } from "@/lib/i18n"
import { useOverview } from "@/lib/use-overview"
import { cx, focusRing } from "@/lib/utils"

type Kind = "status" | "know" | "tip"
type Line = { kind: Kind; text: string }
type T = (key: Key, vars?: Record<string, string | number>) => string

const STAFFED = ["unload", "induct", "manual_sort", "load"] as const

export function insights(d: Overview, t: T, lang: Lang): Line[] {
  const flow = d.board.flow
  const now = flow.at(-1)
  if (!now) return []
  const lines: Line[] = []

  const gone = Math.max(0, minutesBetween(d.summary.shift_start, d.as_of))
  const elapsed = t("elapsed", { h: Math.floor(gone / 60), m: gone % 60 })
  lines.push({ kind: "status", text: t("ins_status", { elapsed, received: num(now.received), sorted: num(now.sorted) }) })

  // the latest stop of the sorter, and how much the queue grew from its start to now
  const stop = d.board.outages.at(-1)
  if (stop) {
    const before = [...flow].reverse().find((p) => new Date(p.at) <= new Date(stop.start)) ?? flow[0]
    const grew = now.waiting - before.waiting
    if (grew > 0) {
      const text = stop.ongoing
        ? t("ins_down_now", { from: hhmm(stop.start), n: num(grew) })
        : t("ins_down_was", { from: hhmm(stop.start), to: hhmm(stop.end), n: num(grew) })
      lines.push({ kind: "know", text })
    }
  }

  const { forecast } = d.board
  if (forecast > 0) {
    const pct = Math.round((now.received / forecast - 1) * 100)
    if (Math.abs(pct) >= 10) lines.push({ kind: "know", text: t("ins_vs_plan", { pct: Math.abs(pct), dir: t(pct > 0 ? "more" : "fewer") }) })
  }

  for (const stage of STAFFED) {
    const have = d.heads[stage] ?? 0
    const need = d.board.planned_heads[stage] ?? 0
    if (have < need) lines.push({ kind: "know", text: t("ins_short", { stage: t(`stage_${stage}` as Key), have, need }) })
  }

  const top = d.trips[0]
  if (top && top.waiting_sort > 0) {
    lines.push({ kind: "tip", text: t("ins_tip", { hub: lang === "th" ? top.hub_th : top.hub_en, at: hhmm(top.cutoff), n: num(top.waiting_sort) }) })
  }
  if (lines.length === 1) lines.push({ kind: "know", text: t("ins_quiet") })
  return lines
}

const TAG: Record<Kind, Key> = { status: "tag_status", know: "tag_know", tip: "tag_tip" }

export function Ticker({ className }: { className?: string }) {
  const { t, lang } = useI18n()
  const { data } = useOverview()
  const lines = useMemo(() => (data ? insights(data, t, lang) : []), [data, t, lang])
  const [shown, setShown] = useState(0)
  const [paused, setPaused] = useState(false)

  useEffect(() => setShown(0), [lines])
  useEffect(() => {
    if (paused || lines.length < 2) return
    const timer = setInterval(() => setShown((i) => (i + 1) % lines.length), 5000)
    return () => clearInterval(timer)
  }, [paused, lines.length])

  return (
    <section
      aria-label={t("ticker_label")}
      className={cx("flex h-8 min-w-0 items-center gap-2 rounded-lg border border-line bg-raise pl-1.5 pr-2.5", className)}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
    >
      <div className="relative h-full min-w-0 flex-1 overflow-hidden">
        {lines.length === 0 && <p className="flex h-full items-center px-1.5 text-[13px] text-faint">{t("loading")}</p>}
        {lines.map((line, i) => (
          <p
            key={i}
            aria-hidden={i !== shown}
            className={cx(
              "absolute inset-0 flex items-center gap-2.5 text-[13px] transition duration-300 ease-out motion-reduce:transition-none",
              i === shown ? "translate-y-0 opacity-100" : "pointer-events-none translate-y-2 opacity-0",
            )}
          >
            <span
              className={cx(
                "inline-flex h-[22px] shrink-0 items-center rounded-md px-2 text-xs",
                line.kind === "tip" ? "bg-[var(--acc-bg)] text-[var(--acc-ink)]" : "bg-grid text-mute",
              )}
            >
              {t(TAG[line.kind])}
            </span>
            <span className="min-w-0 truncate" title={line.text}>
              {line.text}
            </span>
          </p>
        ))}
      </div>
      {lines.length > 1 && (
        <div className="flex shrink-0 items-center gap-1">
          {lines.map((_, i) => (
            <button
              key={i}
              type="button"
              aria-label={t("ticker_pick", { n: i + 1 })}
              aria-pressed={i === shown}
              onClick={() => setShown(i)}
              className={cx("h-1.5 rounded-full transition-all", i === shown ? "w-4 bg-mute" : "w-1.5 bg-faint opacity-40 hover:opacity-100", focusRing)}
            />
          ))}
        </div>
      )}
    </section>
  )
}
