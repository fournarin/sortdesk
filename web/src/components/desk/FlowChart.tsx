"use client"

// Running totals through the shift on one chart, every five minutes: parcels in, sorted, loaded
// out, and what is waiting to be sorted. Lines can be switched off from the legend. Point at the
// chart to read every line at that time; zoom with the wheel, the + and − buttons or the keyboard,
// and jump back to the whole shift or the last hour. Sorter stops are shaded behind the lines.
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { Board } from "@/lib/api"
import { hhmm, minutesBetween, num } from "@/lib/format"
import { useI18n } from "@/lib/i18n"
import { cx } from "@/lib/utils"

type Key = "received" | "sorted" | "dispatched" | "waiting"
const SERIES: { key: Key; label: "s_in" | "s_sorted" | "s_out" | "s_wait"; color: string; width: number }[] = [
  { key: "received", label: "s_in", color: "var(--s-in)", width: 1.8 },
  { key: "sorted", label: "s_sorted", color: "var(--acc)", width: 2.4 },
  { key: "dispatched", label: "s_out", color: "var(--s-ld)", width: 1.8 },
  { key: "waiting", label: "s_wait", color: "var(--red)", width: 1.8 },
]
const HOUR = 12 // points per hour
const MIN_SPAN = 3

/** A round step for about four grid lines up to `max`. */
function niceStep(max: number) {
  const p = 10 ** Math.floor(Math.log10(max))
  for (const f of [1, 2, 2.5, 5, 10]) if (f * p >= max / 4) return f * p
  return 10 * p
}
const short = (v: number) => (v >= 1000 ? `${+(v / 1000).toFixed(1)}k` : String(v))

export function FlowChart({ board, className }: { board: Board; className?: string }) {
  const { t } = useI18n()
  const flow = board.flow
  const last = Math.max(1, flow.length - 1)
  const noOut = flow.every((p) => p.dispatched === 0)

  const [on, setOn] = useState<Record<Key, boolean>>({ received: true, sorted: true, dispatched: true, waiting: true })
  const [view, setView] = useState<[number, number]>([0, last])
  const [hov, setHov] = useState<number | null>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const box = useRef<HTMLDivElement>(null)
  const svg = useRef<SVGSVGElement>(null)

  // a new time or day brings a new length of line: show the whole of it again
  const first = flow[0]?.at
  useEffect(() => {
    setView([0, last])
    setHov(null)
  }, [last, first])

  useEffect(() => {
    const el = box.current
    if (!el) return
    const watch = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  const setRange = useCallback(
    (a: number, b: number) => {
      if (b - a < MIN_SPAN) {
        const c = (a + b) / 2
        a = c - MIN_SPAN / 2
        b = c + MIN_SPAN / 2
      }
      if (a < 0) [a, b] = [0, b - a]
      if (b > last) [a, b] = [a - (b - last), last]
      setView([Math.max(0, a), Math.min(last, b)])
    },
    [last],
  )
  const zoom = useCallback(
    (k: number, centre?: number) => {
      const hi = Math.min(view[1], last)
      const lo = Math.min(view[0], hi)
      const c = centre ?? (lo + hi) / 2
      setRange(c - (c - lo) * k, c + (hi - c) * k)
    },
    [view, last, setRange],
  )

  const shown = SERIES.filter((s) => on[s.key] && !(s.key === "dispatched" && noOut))
  const W = size.w
  const H = size.h
  const labels = W > 360
  const L = 52
  const R = labels ? 64 : 14
  const T = 10
  const B = 24
  const iw = Math.max(1, W - L - R)
  const ih = Math.max(1, H - T - B)
  // the line can get shorter (an earlier time) before the effect above has reset the view
  const v1 = Math.min(view[1], last)
  const v0 = Math.max(0, Math.min(view[0], v1 - MIN_SPAN))
  const a = Math.max(0, Math.floor(v0))
  const b = Math.min(last, Math.ceil(v1))

  const { top, step } = useMemo(() => {
    let max = 1
    for (const s of shown) for (let i = a; i <= b; i++) max = Math.max(max, flow[i]?.[s.key] ?? 0)
    const st = niceStep(max)
    return { top: Math.ceil(max / st) * st, step: st }
  }, [shown, a, b, flow])

  const X = (i: number) => L + ((i - v0) / Math.max(1e-9, v1 - v0)) * iw
  const Y = (v: number) => T + ih - (v / top) * ih

  // wheel zoom has to stop the page scrolling, which React's passive wheel handler cannot do
  const wheel = useRef<(e: WheelEvent) => void>(() => {})
  wheel.current = (e: WheelEvent) => {
    e.preventDefault()
    const r = svg.current!.getBoundingClientRect()
    const f = (e.clientX - r.left - L) / iw
    zoom(e.deltaY > 0 ? 1.2 : 1 / 1.2, v0 + f * (v1 - v0))
  }
  useEffect(() => {
    const el = svg.current
    if (!el) return
    const on = (e: WheelEvent) => wheel.current(e)
    el.addEventListener("wheel", on, { passive: false })
    return () => el.removeEventListener("wheel", on)
  }, [])

  if (!flow.length) return null
  const hover = hov != null && hov >= Math.ceil(v0) && hov <= Math.floor(v1) && hov <= last ? hov : null

  const pointAt = (clientX: number) => {
    const r = svg.current!.getBoundingClientRect()
    const i = Math.round(v0 + ((clientX - r.left - L) / iw) * (v1 - v0))
    return Math.max(Math.ceil(v0), Math.min(Math.floor(v1), i))
  }

  const key = (e: React.KeyboardEvent) => {
    const here = hover ?? b
    if (e.key === "ArrowLeft") setHov(Math.max(Math.ceil(v0), here - 1))
    else if (e.key === "ArrowRight") setHov(Math.min(Math.floor(v1), here + 1))
    else if (e.key === "+" || e.key === "=") zoom(1 / 1.5)
    else if (e.key === "-") zoom(1.5)
    else if (e.key === "Escape") setHov(null)
    else return
    e.preventDefault()
  }

  // time labels on whole steps from the start of the shift, as many as fit
  const pxPerPoint = iw / Math.max(1e-9, v1 - v0)
  const tick = [1, 2, 3, 6, 12, 24, 36].find((n) => n * pxPerPoint >= 52) ?? 48
  const ticks: number[] = []
  for (let i = Math.ceil(v0 / tick) * tick; i <= v1 + 0.01; i += tick) ticks.push(i)

  const start = flow[0].at
  const toIndex = (iso: string) => minutesBetween(start, iso) / 5
  const bands = board.outages
    .map((o) => ({ from: Math.max(v0, toIndex(o.start)), to: Math.min(v1, toIndex(o.end)), mid: (toIndex(o.start) + toIndex(o.end)) / 2 }))
    .filter((o) => o.to > o.from)

  const end = Math.min(last, Math.floor(v1 + 0.01))
  const ends = shown
    .map((s) => ({ s, y: Y(flow[end][s.key]) }))
    .sort((p, q) => p.y - q.y)
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14

  const isAll = v0 <= 0.01 && v1 >= last - 0.01
  const isHour = Math.abs(v1 - last) < 0.01 && Math.abs(v0 - Math.max(0, last - HOUR)) < 0.01
  const from = hhmm(flow[Math.max(0, Math.ceil(v0))].at)
  const to = hhmm(flow[Math.min(last, Math.floor(v1))].at)

  const tipX = hover == null ? 0 : X(hover)
  const tipLeft = tipX + 14 + 180 > W ? tipX - 14 - 180 : tipX + 14

  const seg = "h-7 px-2 text-[13px] text-mute transition-colors hover:text-ink disabled:opacity-40 aria-pressed:bg-grid aria-pressed:text-ink"

  return (
    <section id="flow-chart" className={cx("flow flex min-h-0 flex-col rounded-xl border border-line bg-raise p-4", className)}>
      <header className="flex flex-wrap items-center gap-x-2 gap-y-2">
        <h2 className="text-sm font-medium text-ink">{t("chart_title")}</h2>
        <span className="flow-sub text-[13px] text-faint">{t("chart_sub")}</span>
        <div className="ml-auto flex gap-1">
          <div role="group" aria-label={t("zoom_label")} className="flex overflow-hidden rounded-lg border border-line [&>button+button]:border-l [&>button+button]:border-line">
            <button type="button" className={seg} aria-pressed={isHour} onClick={() => setRange(last - HOUR, last)} disabled={last < HOUR}>
              {t("range_hour")}
            </button>
            <button type="button" className={seg} aria-pressed={isAll} onClick={() => setRange(0, last)}>
              {t("range_all")}
            </button>
          </div>
          <div className="flex overflow-hidden rounded-lg border border-line [&>button+button]:border-l [&>button+button]:border-line">
            <button type="button" className={cx(seg, "w-7 px-0")} aria-label={t("zoom_in")} title={t("zoom_in")} onClick={() => zoom(1 / 1.5)} disabled={v1 - v0 <= MIN_SPAN + 0.01}>
              ＋
            </button>
            <button type="button" className={cx(seg, "w-7 px-0")} aria-label={t("zoom_out")} title={t("zoom_out")} onClick={() => zoom(1.5)} disabled={isAll}>
              －
            </button>
          </div>
        </div>
      </header>

      <div className="mt-3 flex flex-wrap gap-1">
        {SERIES.map((s) => {
          const off = s.key === "dispatched" && noOut
          return (
            <button
              key={s.key}
              type="button"
              aria-pressed={on[s.key] && !off}
              disabled={off}
              title={off ? t("s_out_none") : undefined}
              onClick={() => setOn((o) => ({ ...o, [s.key]: !o[s.key] }))}
              className="group inline-flex h-7 items-center gap-2 rounded-lg border border-line px-2 text-[13px] text-faint transition-colors hover:text-ink aria-pressed:text-ink disabled:cursor-default disabled:hover:text-faint"
            >
              <i className="h-[3px] w-3 rounded-sm bg-line" style={on[s.key] && !off ? { background: s.color } : undefined} />
              {t(s.label)}
              {off && <span className="sr-only">{t("s_out_none")}</span>}
            </button>
          )
        })}
      </div>

      <div ref={box} className="relative mt-2 min-h-[220px] flex-1">
        <svg
          ref={svg}
          className="absolute inset-0 h-full w-full cursor-crosshair outline-none focus-visible:ring-2 focus-visible:ring-[var(--acc)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--raise)] rounded"
          role="img"
          tabIndex={0}
          aria-label={t("chart_label", { from, to })}
          aria-describedby="flow-hint"
          onPointerMove={(e) => setHov(pointAt(e.clientX))}
          onPointerLeave={() => setHov(null)}
          onKeyDown={key}
          onBlur={() => setHov(null)}
        >
          {W > 0 && (
            <>
              <defs>
                <clipPath id="flow-clip">
                  <rect x={L} y={0} width={iw} height={H} />
                </clipPath>
              </defs>
              {Array.from({ length: Math.round(top / step) + 1 }, (_, k) => k * step).map((v) => (
                <g key={v}>
                  <line x1={L} x2={L + iw} y1={Y(v)} y2={Y(v)} stroke="var(--grid)" />
                  <text x={L - 8} y={Y(v) + 4} textAnchor="end" className="num fill-[var(--faint)] text-[11px]">
                    {short(v)}
                  </text>
                </g>
              ))}
              {ticks.map((i) => (
                <text key={i} x={X(i)} y={H - 6} textAnchor="middle" className="num fill-[var(--faint)] text-[11px]">
                  {hhmm(flow[i].at)}
                </text>
              ))}
              {bands.map((o, k) => (
                <g key={k}>
                  <rect x={X(o.from)} y={T} width={X(o.to) - X(o.from)} height={ih} fill="var(--band)" />
                  {X(o.to) - X(o.from) > 64 && (
                    <text x={X((o.from + o.to) / 2)} y={T + 14} textAnchor="middle" className="fill-[var(--faint)] text-[11px]">
                      {t("outage")}
                    </text>
                  )}
                </g>
              ))}
              <g clipPath="url(#flow-clip)">
                {shown.map((s) => (
                  <polyline
                    key={s.key}
                    points={flow.map((p, i) => `${X(i).toFixed(1)},${Y(p[s.key]).toFixed(1)}`).join(" ")}
                    fill="none"
                    stroke={s.color}
                    strokeWidth={s.width}
                    strokeLinejoin="round"
                  />
                ))}
              </g>
              {labels &&
                ends.map(({ s, y }) => (
                  <text key={s.key} x={X(end) + 8} y={(y + 4).toFixed(1)} className="fill-[var(--mute)] text-xs">
                    {t(s.label)}
                  </text>
                ))}
              {hover != null && (
                <g>
                  <line x1={tipX} x2={tipX} y1={T} y2={T + ih} stroke="var(--mute)" />
                  {shown.map((s) => (
                    <circle key={s.key} cx={tipX} cy={Y(flow[hover][s.key])} r={4} fill="var(--raise)" stroke={s.color} strokeWidth={2} />
                  ))}
                </g>
              )}
            </>
          )}
        </svg>
        {hover != null && (
          <div
            role="tooltip"
            className="pointer-events-none absolute w-[180px] rounded-lg border border-line bg-raise px-3 py-2 text-[13px] shadow-[var(--tip-shadow)] dark:bg-grid"
            style={{ left: tipLeft, top: T + 8 }}
          >
            <b className="num mb-1 block font-medium text-ink">{hhmm(flow[hover].at)}</b>
            {shown.map((s) => (
              <div key={s.key} className="flex items-center gap-2 text-mute">
                <i className="h-[3px] w-2.5 rounded-sm" style={{ background: s.color }} />
                {t(s.label)}
                <span className="num ml-auto text-ink">{num(flow[hover][s.key])}</span>
              </div>
            ))}
          </div>
        )}
      </div>
      <p id="flow-hint" className="sr-only">
        {t("chart_hint")}
      </p>
      <table className="sr-only">
        <caption>{t("chart_title")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("chart_time")}</th>
            {SERIES.map((s) => (
              <th key={s.key} scope="col">
                {t(s.label)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {flow
            .filter((_, i) => i % HOUR === 0 || i === last)
            .map((p) => (
              <tr key={p.at}>
                <th scope="row">{hhmm(p.at)}</th>
                {SERIES.map((s) => (
                  <td key={s.key}>{num(p[s.key])}</td>
                ))}
              </tr>
            ))}
        </tbody>
      </table>
    </section>
  )
}
