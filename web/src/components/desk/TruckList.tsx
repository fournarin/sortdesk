"use client"

// The next trucks by cut-off time, one line each: when it cuts off, where it goes, how much of
// what it has to carry is already sorted, and how it stands against the others. The truck with the
// most parcels still waiting is marked in red, the same truck the floor plan and the assistant name.
// Under the time, how long is left before it cuts off; beside the destination, parcels still to sort
// and parcels that have not reached the centre yet. The header says whether any truck left late.
import type { LateTruck, Trip } from "@/lib/api"
import { hhmm, minutesBetween, num } from "@/lib/format"
import { useI18n } from "@/lib/i18n"
import { cx } from "@/lib/utils"

type Level = "top" | "watch" | "ok"

export function TruckList({ trips, late, asOf, className }: { trips: Trip[]; late: LateTruck[]; asOf: string; className?: string }) {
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
        <span
          className={cx(
            "late-badge ml-auto inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs",
            late.length ? "bg-[var(--band)] text-[var(--red)]" : "text-faint",
          )}
          title={late.map((x) => t("late_row", { hub: x.destination, n: x.late_minutes })).join("\n") || undefined}
        >
          <span aria-hidden="true" className="size-1.5 rounded-full" style={{ background: late.length ? "var(--red)" : "var(--faint)" }} />
          {late.length ? t("late_some", { n: late.length }) : t("late_none")}
        </span>
      </header>
      {late.length > 0 && (
        <ul className="mt-2 flex flex-col gap-1 text-xs text-[var(--red)]">
          {late.slice(0, 3).map((x) => (
            <li key={x.trip_id}>{t("late_row", { hub: x.destination, n: x.late_minutes })}</li>
          ))}
        </ul>
      )}
      {rows.length === 0 ? (
        <p className="py-6 text-[13px] text-mute">{t("no_truck")}</p>
      ) : (
        <ul className="mt-3 flex min-h-0 flex-1 flex-col overflow-y-auto">
          {rows.map((x) => {
            const lv = level(x)
            const share = x.promised ? x.sorted / x.promised : 0
            const hub = lang === "th" ? x.hub_th : x.hub_en
            const left = minutesBetween(asOf, x.cutoff)
            return (
              <li key={x.trip_id} className="truck-row border-t border-line py-2.5 text-[13px] first:border-t-0">
                <span className="flex flex-col leading-tight">
                  <span className={cx("num font-medium", lv === "top" ? "text-[var(--red)]" : "text-ink")}>{hhmm(x.cutoff)}</span>
                  <span className={cx("num text-[11px]", left <= 30 ? "text-[var(--acc-ink)]" : "text-faint")}>
                    {left < 0 ? t("truck_past", { n: -left }) : left < 60 ? t("truck_left", { n: left }) : t("truck_left_h", { h: Math.floor(left / 60), m: left % 60 })}
                  </span>
                </span>
                <span className="flex min-w-0 flex-col leading-tight">
                  <span className="truncate text-ink">{hub}</span>
                  <span className="truck-more num truncate text-[11px] text-faint">
                    {t("truck_waiting", { n: num(x.waiting_sort) })}
                    {x.not_arrived > 0 && <> · {t("truck_not_arrived", { n: num(x.not_arrived) })}</>}
                  </span>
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
