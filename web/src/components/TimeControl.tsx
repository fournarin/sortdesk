"use client"

// The time the whole page is asked about, as one compact control: step back, the time (which opens a
// picker for the day and the clock), step forward. Arrow keys in the clock field move it by 15 minutes.
import { ChevronLeft, ChevronRight } from "lucide-react"
import { useEffect, useState } from "react"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/Popover"
import { localInput, shiftLocal } from "@/lib/format"
import { useAsOf } from "@/lib/as-of"
import { useI18n } from "@/lib/i18n"
import type { Summary } from "@/lib/api"
import { cx } from "@/lib/utils"

const DEMO = "2026-12-13T20:40"
const STEP = 15
const bkk = (d: Date) => d.toLocaleDateString("sv-SE", { timeZone: "Asia/Bangkok" })

function daysIn(range: { first: string; last: string } | null): string[] {
  if (!range) return []
  const days: string[] = []
  const last = bkk(new Date(range.last))
  for (let d = new Date(range.first); days.length < 62; d = new Date(d.getTime() + 86400000)) {
    const day = bkk(d)
    if (!days.includes(day)) days.push(day)
    if (day >= last) break
  }
  return days
}

const quick = "text-mute underline-offset-2 hover:text-ink hover:underline"
const step = "grid size-6 place-items-center rounded text-faint hover:bg-grid hover:text-ink disabled:opacity-40"

export function TimeControl({ summary }: { summary?: Summary }) {
  const { t, lang } = useI18n()
  const { asOf, setAsOf, range } = useAsOf()
  const ready = asOf.length === 16
  const [day, time] = ready ? asOf.split("T") : ["", "--:--"]
  const [draft, setDraft] = useState(time)
  useEffect(() => setDraft(time), [time])
  const locale = lang === "th" ? "th-TH" : "en-GB"
  const dayLabel = (d: string, opts: Intl.DateTimeFormatOptions) =>
    new Date(`${d}T12:00:00Z`).toLocaleDateString(locale, { ...opts, timeZone: "UTC" })
  const days = daysIn(range)
  const lead = days.length ? new Date(`${days[0]}T12:00:00Z`).getUTCDay() : 0

  const apply = (value: string) => {
    const m = /^([01]?\d|2[0-3]):([0-5]\d)$/.exec(value.trim())
    if (m) setAsOf(`${day}T${m[1].padStart(2, "0")}:${m[2]}`)
    else setDraft(time)
  }
  const go = (minutes: number) => ready && setAsOf(shiftLocal(asOf, minutes))

  return (
    <div className="flex items-center gap-0.5">
      <button type="button" className={step} aria-label={t("time_prev")} disabled={!ready} onClick={() => go(-STEP)}>
        <ChevronLeft className="size-4" aria-hidden="true" />
      </button>
      <Popover>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={t("time_pick")}
            className="flex h-6 items-center gap-1.5 rounded px-1.5 text-xs hover:bg-grid"
          >
            <span className="num font-medium text-ink">{time}</span>
            {ready && <span className="text-faint">{dayLabel(day, { weekday: "short", day: "numeric", month: "short" })}</span>}
          </button>
        </PopoverTrigger>
        <PopoverContent className="w-60">
          <p className="mb-2 text-xs text-gray-500 dark:text-gray-400">{t("time_day")}</p>
          <div className="grid grid-cols-7 gap-0.5 text-center text-xs" role="group" aria-label={t("time_day")}>
            {Array.from({ length: 7 }, (_, i) => (
              <span key={i} className="pb-1 text-gray-400 dark:text-gray-600">
                {dayLabel(`2026-12-${String(6 + i).padStart(2, "0")}`, { weekday: "short" }).slice(0, lang === "th" ? undefined : 2)}
              </span>
            ))}
            {Array.from({ length: lead }, (_, i) => <span key={`b${i}`} />)}
            {days.map((d) => (
              <button
                key={d}
                type="button"
                aria-pressed={d === day}
                aria-label={dayLabel(d, { day: "numeric", month: "short" })}
                onClick={() => setAsOf(`${d}T${time}`)}
                className={cx(
                  "num h-7 rounded text-[13px]",
                  d === day ? "bg-ink text-page" : "text-mute hover:bg-grid hover:text-ink",
                )}
              >
                {Number(d.slice(8))}
              </button>
            ))}
          </div>
          <label htmlFor="as_of" className="mb-1 mt-3 block text-xs text-gray-500 dark:text-gray-400">{t("time_clock")}</label>
          <input
            id="as_of"
            inputMode="numeric"
            autoComplete="off"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => apply(draft)}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply(draft)
              if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                e.preventDefault()
                go(e.key === "ArrowUp" ? STEP : -STEP)
              }
            }}
            className="num w-full rounded-md border border-gray-200 bg-transparent px-2 py-1 text-[13px] outline-none focus:border-gray-400 dark:border-gray-800 dark:focus:border-gray-600"
          />
          <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 border-t border-gray-200 pt-3 text-xs dark:border-gray-800">
            {summary && (
              <>
                <button type="button" className={quick} onClick={() => setAsOf(localInput(summary.shift_start))}>{t("jump_start")}</button>
                <button type="button" className={quick} onClick={() => setAsOf(localInput(summary.shift_end))}>{t("jump_end")}</button>
              </>
            )}
            <button type="button" className={quick} onClick={() => setAsOf(DEMO)}>{t("jump_demo")}</button>
          </div>
        </PopoverContent>
      </Popover>
      <button type="button" className={step} aria-label={t("time_next")} disabled={!ready} onClick={() => go(STEP)}>
        <ChevronRight className="size-4" aria-hidden="true" />
      </button>
    </div>
  )
}
