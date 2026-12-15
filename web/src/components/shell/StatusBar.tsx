"use client"

// The bottom bar, as in VS Code: where the data comes from, the shift, the time the whole page is
// asked about (a slider across the shift and the exact control), then language and theme on the right.
// On a phone only the time control and the theme stay; the rest is in the menu sheet.
import { ShiftTimeline } from "@/components/ShiftTimeline"
import { TimeControl } from "@/components/TimeControl"
import { DataStatus, LangSwitch, ThemeButton } from "@/components/shell/Nav"
import { hhmm } from "@/lib/format"
import { useI18n } from "@/lib/i18n"
import { useOverview } from "@/lib/use-overview"

export function StatusBar() {
  const { t } = useI18n()
  const { data } = useOverview()
  const s = data?.summary
  return (
    <footer className="flex h-9 min-w-0 items-center gap-3 border-t border-line bg-side px-2 text-xs text-faint sm:h-8 sm:px-3">
      <DataStatus className="hidden max-w-[34ch] sm:inline-flex" />
      {s && (
        <span id="shift" className="num hidden shrink-0 md:inline">
          {t("shift", { from: hhmm(s.shift_start), to: hhmm(s.shift_end) })}
        </span>
      )}
      {s && (
        <div className="hidden w-[clamp(96px,18vw,280px)] md:block">
          <ShiftTimeline summary={s} trips={data?.trips} compact />
        </div>
      )}
      <TimeControl summary={s} />
      <span className="flex-1" />
      <LangSwitch className="hidden sm:flex" />
      <ThemeButton />
    </footer>
  )
}
