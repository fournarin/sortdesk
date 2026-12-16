"use client"

// The four figures of the shift, each against what it should be by now: arrivals against the plan,
// sorted against what needed sorting, loaded against what trucks due by now were promised, and the
// queue against the same minute yesterday. The figures are the last point of the chart below, so
// the cards and the chart always agree.
import type { Overview } from "@/lib/api"
import { num } from "@/lib/format"
import { useI18n, type Key } from "@/lib/i18n"
import { cx } from "@/lib/utils"

type Card = {
  key: Key
  vs: Key
  note: Key
  color: string
  value: number
  target: number
  /** what the badge shows, and whether it is behind */
  badge: string | null
  bad: boolean
}

export function cards(d: Overview): Card[] {
  const flow = d.board.flow
  const now = flow.at(-1) ?? { received: 0, sorted: 0, dispatched: 0, waiting: 0 }
  const start = flow[0]?.waiting ?? 0
  const pct = (a: number, b: number) => (b > 0 ? Math.round((a / b) * 100) : null)
  const share = (a: number, b: number) => {
    const p = pct(a, b)
    return p === null ? null : `${p}%`
  }
  const toSort = start + now.received
  const { forecast, due_out, waiting_yesterday } = d.board
  const change = now.waiting - waiting_yesterday
  return [
    { key: "kd_in", vs: "kd_in_vs", note: "kd_in_note", color: "var(--s-in)", value: now.received, target: forecast, badge: share(now.received, forecast), bad: false },
    { key: "kd_sorted", vs: "kd_sorted_vs", note: "kd_sorted_note", color: "var(--acc)", value: now.sorted, target: toSort, badge: share(now.sorted, toSort), bad: false },
    {
      key: "kd_out",
      vs: "kd_out_vs",
      note: "kd_out_note",
      color: "var(--s-ld)",
      value: now.dispatched,
      target: due_out,
      badge: share(now.dispatched, due_out),
      bad: due_out > 0 && now.dispatched < due_out,
    },
    {
      key: "kd_wait",
      vs: "kd_wait_vs",
      note: "kd_wait_note",
      color: "var(--red)",
      value: now.waiting,
      target: waiting_yesterday,
      badge: change ? `${change > 0 ? "+" : "−"}${num(Math.abs(change))}` : null,
      bad: change > 0,
    },
  ]
}

export function DeskKpis({ data }: { data: Overview | null }) {
  const { t } = useI18n()
  const list = data ? cards(data) : null
  return (
    <section aria-label="KPI" id="cards" className="transition-opacity">
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {(list ?? Array.from({ length: 4 }, () => null)).map((c, i) => (
          <div key={c?.key ?? i} className="kpi min-w-0 rounded-xl border border-line bg-raise px-4 py-3">
            {c ? (
              <>
                <dt className="flex items-center gap-2 whitespace-nowrap text-[13px] text-mute">
                  <span className="size-2 shrink-0 rounded-[2px]" style={{ background: c.color }} aria-hidden="true" />
                  <span className="truncate">{t(c.key)}</span>
                  <span className="sr-only">{t(c.note)}</span>
                  {c.badge && (
                    <span className={cx("num ml-auto text-[13px]", c.bad ? "text-[var(--red)]" : "text-mute")} title={t(c.note)}>
                      {c.badge}
                    </span>
                  )}
                </dt>
                <dd className="mt-1 flex items-end gap-1">
                  <span className="num text-[28px] font-medium leading-8 tracking-tight text-ink max-sm:text-2xl">{num(c.value)}</span>
                  <span className="pb-0.5 text-[13px] text-faint">{t("unit")}</span>
                  <span className="kpi-target num ml-auto whitespace-nowrap pb-0.5 text-[13px] text-faint">
                    <span className="kpi-word">{t(c.vs)} </span>
                    {num(c.target)}
                  </span>
                </dd>
              </>
            ) : (
              <div className="h-[56px] animate-pulse rounded bg-grid" />
            )}
          </div>
        ))}
      </dl>
    </section>
  )
}
