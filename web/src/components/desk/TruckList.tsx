"use client"

// The next trucks by cut-off time, one line each: when it cuts off, where it goes, how much of
// what it has to carry is already sorted, and how it stands against the others. The truck with the
// most parcels still waiting is marked in red, the same truck the floor plan and the assistant name.
import type { Trip } from "@/lib/api"
import { hhmm, num } from "@/lib/format"
import { useI18n } from "@/lib/i18n"
import { cx } from "@/lib/utils"

type Level = "top" | "watch" | "ok"

export function TruckList({ trips, className }: { trips: Trip[]; className?: string }) {
  const { t, lang } = useI18n()
  // data.trips comes most parcels waiting first, so the first one is the most at risk
  const top = trips[0]?.trip_id
  const worst = Math.max(1, ...trips.map((x) => x.waiting_sort))
  const level = (x: Trip): Level => (x.trip_id === top ? "top" : x.waiting_sort >= worst * 0.7 ? "watch" : "ok")
  const label: Record<Level, string> = { top: t("risk_top"), watch: t("risk_watch"), ok: t("risk_ok") }
  const rows = [...trips].sort((a, b) => a.cutoff.localeCompare(b.cutoff))

  return (
    <section id="trips" className={cx("trucks flex min-h-0 flex-col rounded-xl border border-line bg-raise p-4", className)}>
      <header className="flex flex-wrap items-baseline gap-x-2">
        <h2 className="text-sm font-medium text-ink">{t("trucks_next")}</h2>
        <span className="text-[13px] text-faint">{t("trucks_sub")}</span>
      </header>
      {rows.length === 0 ? (
        <p className="py-6 text-[13px] text-mute">{t("no_truck")}</p>
      ) : (
        <ul className="mt-3 flex min-h-0 flex-1 flex-col overflow-y-auto">
          {rows.map((x) => {
            const lv = level(x)
            const share = x.promised ? x.sorted / x.promised : 0
            const hub = lang === "th" ? x.hub_th : x.hub_en
            return (
              <li key={x.trip_id} className="truck-row border-t border-line py-2.5 text-[13px] first:border-t-0">
                <span className={cx("num font-medium", lv === "top" ? "text-[var(--red)]" : "text-ink")}>{hhmm(x.cutoff)}</span>
                <span className="flex min-w-0 items-baseline gap-2">
                  <span className="truncate text-ink">{hub}</span>
                  <span className="truck-more num shrink-0 text-xs text-faint">{t("truck_waiting", { n: num(x.waiting_sort) })}</span>
                </span>
                <span
                  className="truck-bar block h-1.5 overflow-hidden rounded-full bg-grid"
                  role="meter"
                  aria-label={`${hub} ${t("trucks_sub")}`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.round(share * 100)}
                >
                  <span
                    className="block h-full rounded-full"
                    style={{ width: `${Math.min(100, share * 100)}%`, background: lv === "top" ? "var(--red)" : "var(--acc)" }}
                  />
                </span>
                <span className="truck-pct num text-right text-mute">{Math.round(share * 100)}%</span>
                <span className="truck-state inline-flex items-center justify-end gap-1.5 text-xs text-mute">
                  <span
                    aria-hidden="true"
                    className="size-1.5 rounded-full"
                    style={{ background: lv === "top" ? "var(--red)" : lv === "watch" ? "var(--acc)" : "var(--faint)" }}
                  />
                  {label[lv]}
                </span>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
