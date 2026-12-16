"use client"

// The shift on one chart. Two views: the rate (parcels unloaded, put on the belt and sorted per
// minute), shown first, and running totals (parcels in, sorted, loaded out and waiting to be
// sorted). It opens on the last hour. The wheel or a pinch zooms around the pointer, dragging moves
// the window, and double-click goes back to the last hour. The strip under it shows the whole shift
// with the window marked: drag the window or its edges, or click the strip to jump there. Point, or
// use the arrow keys, to read every line at that moment; sorter stops are shaded behind the lines,
// and the list beside the title gives each stop's time and length (pick one to zoom to it).
// Pick a line in the legend to see it alone against its target, dashed: the plan's hourly forecast
// of parcels coming in, which every stage has to keep up with, or for parcels loaded out, what the
// trucks planned to have left by then were promised. Pick it again to see every line.
// A plain line chart: straight segments, no fills, no glow.
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/Popover"
import type { Board } from "@/lib/api"
import { hhmm, num } from "@/lib/format"
import { useI18n, type Key as Label } from "@/lib/i18n"
import { cx } from "@/lib/utils"

type Mode = "cum" | "rate"
type SKey = "received" | "sorted" | "dispatched" | "waiting" | "unload" | "induct" | "rsort"
type Series = { key: SKey; label: Label; color: string; main?: boolean }
const SERIES: Record<Mode, Series[]> = {
  cum: [
    { key: "received", label: "s_in", color: "var(--s-in)" },
    { key: "sorted", label: "s_sorted", color: "var(--acc)", main: true },
    { key: "dispatched", label: "s_out", color: "var(--s-ld)" },
    { key: "waiting", label: "s_wait", color: "var(--red)" },
  ],
  rate: [
    { key: "unload", label: "r_unload", color: "var(--s-in)" },
    { key: "induct", label: "r_induct", color: "var(--s-ld)" },
    { key: "rsort", label: "s_sorted", color: "var(--acc)", main: true },
  ],
}
const TICKS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200]
const MIN_SPAN = 60
const MIN_VIEW = 300 // zoomed all the way in: five minutes
const FIRST_VIEW = 3600 // it opens on the last hour
/** how far apart the points are: the finest that leaves at least six pixels between them */
const BUCKETS = [10, 15, 30, 60, 120, 300, 600]
const pickBucket = (span: number, px: number) => BUCKETS.find((b) => span / b <= px / 6) ?? 600

/** A round step for about four grid lines up to `max`. */
function niceStep(max: number) {
  const p = 10 ** Math.floor(Math.log10(max))
  for (const f of [1, 2, 2.5, 5, 10]) if (f * p >= max / 4) return f * p
  return 10 * p
}
const short = (v: number) => (v >= 1000 ? `${+(v / 1000).toFixed(1)}k` : String(v))

const clockFmt = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: "Asia/Bangkok" })
const clock = (ms: number, sec: boolean) => {
  const s = clockFmt.format(ms)
  return sec ? s : s.slice(0, 5)
}

/** Straight segments through the points, in order. */
const polyline = (p: [number, number][]) => p.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("")

export function FlowChart({ board, className }: { board: Board; className?: string }) {
  const { t } = useI18n()
  const flow = board.flow
  const startMs = flow.length ? new Date(flow[0].at).getTime() : 0
  const S = flow.length ? Math.max(MIN_SPAN, Math.round((new Date(flow[flow.length - 1].at).getTime() - startMs) / 1000)) : MIN_SPAN

  // running counts to every second of the shift, so any moment and any bucket is one subtraction
  const cum = useMemo(() => {
    const out = {} as Record<keyof Board["ticks"], Int32Array>
    for (const k of ["arrive", "unload", "induct", "sort", "depart"] as const) {
      const a = new Int32Array(S + 1)
      for (const [sec, n] of board.ticks?.[k] ?? []) if (sec >= 0 && sec <= S) a[sec] += n
      for (let i = 1; i <= S; i++) a[i] += a[i - 1]
      out[k] = a
    }
    return out
  }, [board.ticks, S])
  const w0 = flow[0]?.waiting ?? 0
  const noOut = cum.depart[S] === 0

  const [mode, setMode] = useState<Mode>("rate")
  const [solo, setSolo] = useState<SKey | null>(null)
  const [stopsOpen, setStopsOpen] = useState(false)
  const [hov, setHov] = useState<number | null>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const box = useRef<HTMLDivElement>(null)
  const svg = useRef<SVGSVGElement>(null)
  const strip = useRef<SVGSVGElement>(null)
  const firstView = useCallback((): [number, number] => [Math.max(0, S - FIRST_VIEW), S], [S])
  const [view, setView] = useState<[number, number]>(firstView)
  const drag = useRef<{ x: number; v: [number, number]; kind: "pan" | "move" | "from" | "to"; scale: number } | null>(null)
  const [dragging, setDragging] = useState(false)

  useEffect(() => {
    setHov(null)
    setView(firstView())
  }, [S, startMs, firstView])
  useEffect(() => setSolo(null), [mode])

  // targets from the plan, to every second of the shift: parcels the forecast expects per minute
  // (the hour's forecast spread evenly), the running total of that, and the parcels promised to
  // trucks planned to have left by each moment
  const plan = useMemo(() => {
    const perMin = new Float32Array(S + 1)
    const inCum = new Float64Array(S + 1)
    const outCum = new Float64Array(S + 1)
    const hours = board.plan?.hours ?? []
    for (const h of hours) {
      const a = Math.round((new Date(h.hour).getTime() - startMs) / 1000)
      for (let sec = Math.max(0, a); sec < Math.min(S + 1, a + 3600); sec++) perMin[sec] = h.parcels / 60
    }
    for (let sec = 1; sec <= S; sec++) inCum[sec] = inCum[sec - 1] + perMin[sec] / 60
    for (const tr of board.plan?.trucks ?? []) {
      const at = Math.ceil((new Date(tr.planned_departure).getTime() - startMs) / 1000)
      if (at <= S) outCum[Math.max(0, at)] += tr.promised
    }
    for (let sec = 1; sec <= S; sec++) outCum[sec] += outCum[sec - 1]
    return { has: hours.length > 0, perMin, inCum, outCum }
  }, [board.plan, S, startMs])

  /** keep a window inside the shift and no narrower than five minutes */
  const fit = useCallback(
    (a: number, b: number): [number, number] => {
      const w = Math.min(S, Math.max(Math.min(MIN_VIEW, S), b - a))
      const lo = Math.max(0, Math.min(S - w, a))
      return [lo, lo + w]
    },
    [S],
  )

  useEffect(() => {
    const el = box.current
    if (!el) return
    const watch = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  // the wheel zooms around the pointer; a sideways scroll moves the window. React's own wheel
  // handler can't stop the page from scrolling, so this one is added by hand.
  const wheelRef = useRef<(e: WheelEvent) => void>()
  wheelRef.current = (e: WheelEvent) => {
    const el = svg.current
    if (!el) return
    e.preventDefault()
    const r = el.getBoundingClientRect()
    const [a, b] = view
    const w = b - a
    const plotW = Math.max(1, r.width - 48 - (r.width > 420 ? 92 : 12))
    if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      const dx = (e.deltaX / plotW) * w
      setView(fit(a + dx, b + dx))
      return
    }
    const at = a + Math.max(0, Math.min(1, (e.clientX - r.left - 48) / plotW)) * w
    const k = Math.exp(Math.max(-1, Math.min(1, e.deltaY / 300)))
    const nw = Math.max(Math.min(MIN_VIEW, S), Math.min(S, w * k))
    setView(fit(at - ((at - a) / w) * nw, at - ((at - a) / w) * nw + nw))
  }
  useEffect(() => {
    const el = svg.current
    if (!el) return
    const on = (e: WheelEvent) => wheelRef.current?.(e)
    el.addEventListener("wheel", on, { passive: false })
    return () => el.removeEventListener("wheel", on)
  }, [])

  const W = size.w
  const H = size.h
  const labels = W > 420
  const L = 48
  const R = labels ? 92 : 12
  const T = 12
  const B = 26
  const iw = Math.max(1, W - L - R)
  const ih = Math.max(1, H - T - B)
  const [v0, v1] = view
  const span = Math.max(1, v1 - v0)
  const bucket = pickBucket(span, iw)
  const withSec = bucket < 60

  const valueOver = useCallback(
    (key: SKey, sec: number, bucket: number) => {
      const at = Math.max(0, Math.min(S, Math.round(sec)))
      // a rate is parcels per minute over the minute up to that moment (longer when a point covers
      // more than a minute), so the line stays readable even drawn every ten seconds
      const win = Math.max(60, bucket)
      const back = Math.max(0, at - win)
      const per = (a: Int32Array) => Math.round(((a[at] - a[back]) * 60) / win)
      switch (key) {
        case "received":
          return cum.arrive[at]
        case "sorted":
          return cum.sort[at]
        case "dispatched":
          return cum.depart[at]
        case "waiting":
          return w0 + cum.arrive[at] - cum.sort[at]
        case "unload":
          return per(cum.unload)
        case "induct":
          return per(cum.induct)
        case "rsort":
          return per(cum.sort)
      }
    },
    [cum, w0, S],
  )
  const value = useCallback((key: SKey, sec: number) => valueOver(key, sec, bucket), [valueOver, bucket])

  /** the target for a line at a moment, or null when the line has none (what waits has no target) */
  const target = useCallback(
    (key: SKey, sec: number): number | null => {
      if (!plan.has) return null
      const at = Math.max(0, Math.min(S, Math.round(sec)))
      switch (key) {
        case "unload":
        case "induct":
        case "rsort":
          return Math.round(plan.perMin[at])
        case "received":
        case "sorted":
          return Math.round(plan.inCum[at])
        case "dispatched":
          return (board.plan?.trucks.length ?? 0) > 0 ? Math.round(plan.outCum[at]) : null
        default:
          return null
      }
    },
    [plan, S, board.plan],
  )

  const all = SERIES[mode]
  const unavailable = (s: Series) => s.key === "dispatched" && noOut
  const shown = all.filter((s) => (solo ? s.key === solo : true) && !unavailable(s))
  const goal = solo && shown.length === 1 && target(solo, S) != null ? shown[0] : null

  // the moments drawn: whole buckets across the view, one past each edge so the line runs off it
  const times = useMemo(() => {
    const out: number[] = []
    const a = Math.max(mode === "rate" ? Math.max(60, bucket) : 0, Math.floor(v0 / bucket) * bucket - bucket)
    const b = Math.min(S, Math.ceil(v1 / bucket) * bucket + bucket)
    for (let s = a; s <= b; s += bucket) out.push(s)
    if (out[out.length - 1] !== S && v1 >= S - bucket) out.push(S)
    return out
  }, [v0, v1, bucket, S, mode])

  const { top, step } = useMemo(() => {
    let max = 1
    for (const s of shown)
      for (const x of times)
        if (x >= v0 - bucket && x <= v1 + bucket) max = Math.max(max, value(s.key, x), goal ? (target(goal.key, x) ?? 0) : 0)
    const st = niceStep(max)
    return { top: Math.ceil(max / st) * st, step: st }
  }, [shown, times, v0, v1, bucket, value, goal, target])

  const X = (s: number) => L + ((s - v0) / Math.max(1e-9, span)) * iw
  const Y = (v: number) => T + ih - (v / top) * ih

  const paths = useMemo(
    () =>
      shown.map((s) => {
        const pts = times.map((x) => [X(x), Y(value(s.key, x))] as [number, number])
        return { s, line: polyline(pts) }
      }),
    // X and Y follow from these
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [shown, times, value, v0, span, iw, ih, top],
  )

  // the target drawn as steps where it moves in steps (the hourly plan, trucks leaving)
  const goalLine = useMemo(() => {
    if (!goal) return ""
    const pts: [number, number][] = []
    const a = Math.max(0, Math.floor(v0) - bucket)
    const b = Math.min(S, Math.ceil(v1) + bucket)
    let prev: number | null = null
    const stepEvery = Math.max(1, Math.round(span / 600))
    for (let sec = a; sec <= b; sec += stepEvery) {
      const v = target(goal.key, sec) ?? 0
      if (prev != null && v !== prev) pts.push([X(sec), Y(prev)])
      pts.push([X(sec), Y(v)])
      prev = v
    }
    return polyline(pts)
    // X and Y follow from these
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [goal, target, v0, v1, bucket, S, span, iw, ih, top])

  if (!flow.length) return null

  const snap = (sec: number) => Math.max(times[0] ?? 0, Math.min(S, Math.round(sec / bucket) * bucket))
  const hover = hov != null && hov >= v0 && hov <= v1 ? Math.min(S, hov) : null
  const secAt = (clientX: number) => {
    const r = svg.current!.getBoundingClientRect()
    return v0 + ((clientX - r.left - L) / iw) * span
  }

  const move = (e: React.PointerEvent) => {
    const d = drag.current
    if (d && d.kind === "pan") {
      const dx = (e.clientX - d.x) * d.scale
      if (Math.abs(e.clientX - d.x) > 2) setDragging(true)
      setView(fit(d.v[0] - dx, d.v[1] - dx))
      setHov(null)
      return
    }
    setHov(snap(secAt(e.clientX)))
  }
  const down = (e: React.PointerEvent) => {
    if (e.button !== 0) return
    drag.current = { x: e.clientX, v: view, kind: "pan", scale: span / iw }
    ;(e.currentTarget as Element).setPointerCapture(e.pointerId)
  }
  const up = () => {
    drag.current = null
    setDragging(false)
  }

  const key = (e: React.KeyboardEvent) => {
    const here = hover ?? snap(v1)
    if (e.key === "ArrowLeft") setHov(Math.max(snap(v0), here - bucket))
    else if (e.key === "ArrowRight") setHov(Math.min(S, here + bucket))
    else if (e.key === "+" || e.key === "=") setView(fit(here - (here - v0) / 1.5, here + (v1 - here) / 1.5))
    else if (e.key === "-") setView(fit(here - (here - v0) * 1.5, here + (v1 - here) * 1.5))
    else if (e.key === "Escape") setHov(null)
    else return
    e.preventDefault()
  }

  const pxPerSec = iw / Math.max(1e-9, span)
  const tickEvery = TICKS.find((n) => n * pxPerSec >= (withSec ? 72 : 56)) ?? 14400
  const ticks: number[] = []
  for (let s = Math.ceil(v0 / tickEvery) * tickEvery; s <= v1 + 0.01; s += tickEvery) ticks.push(s)

  const secOf = (iso: string) => (new Date(iso).getTime() - startMs) / 1000
  const stops = board.outages.map((o) => ({ from: secOf(o.start), to: secOf(o.end), ongoing: o.ongoing, state: o.state }))
  const stopMin = Math.round(stops.reduce((n, o) => n + (o.to - o.from), 0) / 60)
  const bands = board.outages
    .map((o) => ({ from: Math.max(v0, secOf(o.start)), to: Math.min(v1, secOf(o.end)) }))
    .filter((o) => o.to > o.from)

  const endAt = Math.min(S, snap(v1))
  const ends: { s: Series; v: number; y: number; goal?: boolean }[] = shown.map((s) => ({ s, v: value(s.key, endAt), y: Y(value(s.key, endAt)) }))
  if (goal) {
    const g = target(goal.key, endAt) ?? 0
    ends.push({ s: goal, v: g, y: Y(g), goal: true })
  }
  ends.sort((p, q) => p.y - q.y)
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 30) ends[i].y = ends[i - 1].y + 30
  const overflow = ends.length ? ends[ends.length - 1].y - (T + ih - 4) : 0
  if (overflow > 0) for (const e of ends) e.y -= overflow

  const from = clock(startMs + v0 * 1000, false)
  const to = clock(startMs + v1 * 1000, false)

  // value tags beside each line where the pointer is, pushed apart so none overlap
  const tags =
    hover == null
      ? []
      : shown
          .map((s) => ({ s, v: value(s.key, hover), y: Y(value(s.key, hover)), goal: false }))
          .concat(goal ? [{ s: goal, v: target(goal.key, hover) ?? 0, y: Y(target(goal.key, hover) ?? 0), goal: true }] : [])
          .sort((p, q) => p.y - q.y)
  for (let i = 1; i < tags.length; i++) if (tags[i].y - tags[i - 1].y < 26) tags[i].y = tags[i - 1].y + 26
  const below = tags.length ? tags[tags.length - 1].y - (T + ih - 12) : 0
  if (below > 0) for (const g of tags) g.y -= below
  const hx = hover == null ? 0 : X(hover)
  const tagLeft = hx + 12 + 150 > W ? hx - 12 - 150 : hx + 12

  const seg = "h-7 px-2 text-[13px] text-mute transition-colors hover:text-ink disabled:opacity-40 aria-pressed:bg-grid aria-pressed:text-ink"
  const group = "flex overflow-hidden rounded-lg border border-line [&>button+button]:border-l [&>button+button]:border-line"

  return (
    <section id="flow-chart" className={cx("flow flex min-h-0 flex-col rounded-xl border border-line bg-raise p-4", className)}>
      <header className="flex flex-wrap items-center gap-x-2 gap-y-2">
        <h2 className="text-sm font-medium text-ink">{t("chart_title")}</h2>
        {stops.length > 0 && (
          <Popover open={stopsOpen} onOpenChange={setStopsOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className={cx(
                  "inline-flex h-6 items-center gap-1.5 rounded-full px-2 text-xs transition-colors",
                  stops.some((o) => o.ongoing) ? "bg-[var(--band)] text-[var(--red)]" : "text-mute hover:bg-grid hover:text-ink",
                )}
              >
                <span aria-hidden="true" className="size-1.5 rounded-full bg-[var(--red)]" />
                {t("stops_count", { n: stops.length, m: stopMin })}
              </button>
            </PopoverTrigger>
            <PopoverContent align="start" className="w-64 p-1">
              <p className="px-2 pb-1 pt-1.5 text-xs text-faint">{t("stops_title")}</p>
              <ul>
                {stops.map((o, k) => (
                  <li key={k}>
                    <button
                      type="button"
                      onClick={() => {
                        const pad = Math.max(300, (o.to - o.from) * 0.6)
                        setView(fit(o.from - pad, o.to + pad))
                        setStopsOpen(false)
                      }}
                      className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-grid"
                    >
                      <span className="num text-ink">
                        {clock(startMs + o.from * 1000, false)}–{o.ongoing ? t("stops_now") : clock(startMs + o.to * 1000, false)}
                      </span>
                      <span className="text-mute">{o.state === "slow" ? t("stops_slow") : t("outage")}</span>
                      <span className="num ml-auto text-mute">{t("stops_min", { n: Math.max(1, Math.round((o.to - o.from) / 60)) })}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </PopoverContent>
          </Popover>
        )}
        <div className="ml-auto flex flex-wrap gap-1">
          <div role="group" aria-label={t("mode_label")} className={group}>
            {(["rate", "cum"] as const).map((m) => (
              <button key={m} type="button" className={seg} aria-pressed={mode === m} onClick={() => setMode(m)}>
                {t(m === "cum" ? "mode_cum" : "mode_rate")}
              </button>
            ))}
          </div>
        </div>
      </header>

      <div className="mt-3 flex flex-wrap gap-1">
        {all.map((s) => {
          const na = unavailable(s)
          const lit = !na && (solo == null || solo === s.key)
          return (
            <button
              key={s.key}
              type="button"
              aria-pressed={solo === s.key}
              disabled={na}
              title={na ? t("s_out_none") : solo === s.key ? t("solo_off") : t("solo_on")}
              onClick={() => setSolo((k) => (k === s.key ? null : s.key))}
              className={cx(
                "inline-flex h-7 items-center gap-2 rounded-lg border px-2 text-[13px] transition-colors hover:text-ink disabled:cursor-default disabled:hover:text-faint",
                solo === s.key ? "border-[var(--mute)] text-ink" : "border-line",
                lit ? "text-ink" : "text-faint",
              )}
            >
              <i className="size-2 rounded-full bg-line" style={lit ? { background: s.color } : undefined} />
              {t(s.label)}
              {na && <span className="sr-only">{t("s_out_none")}</span>}
            </button>
          )
        })}
        {goal && <GoalGap now={value(goal.key, endAt)} goal={target(goal.key, endAt) ?? 0} />}
        <span className="num ml-auto self-center text-xs text-faint">
          {from}–{to} · {t(mode === "rate" ? "unit_rate" : "unit_cum")}
        </span>
      </div>

      <div ref={box} className="relative mt-2 min-h-[200px] flex-1 select-none lg:min-h-[120px]">
        <svg
          ref={svg}
          className={cx(
            "absolute inset-0 h-full w-full touch-none rounded outline-none focus-visible:ring-2 focus-visible:ring-[var(--acc)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--raise)]",
            dragging ? "cursor-grabbing" : "cursor-crosshair",
          )}
          role="img"
          tabIndex={0}
          aria-label={t(mode === "rate" ? "chart_label_rate" : "chart_label", { from, to })}
          aria-describedby="flow-hint"
          onPointerMove={move}
          onPointerDown={down}
          onPointerUp={up}
          onPointerCancel={up}
          onDoubleClick={() => setView(firstView())}
          onPointerLeave={() => setHov(null)}
          onKeyDown={key}
          onBlur={() => setHov(null)}
        >
          {W > 0 && (
            <>
              <defs>
                <clipPath id="flow-clip">
                  <rect x={L} y={0} width={iw} height={T + ih + 1} />
                </clipPath>
              </defs>

              {Array.from({ length: Math.round(top / step) + 1 }, (_, k) => k * step).map((v) => (
                <g key={v}>
                  <line x1={L} x2={L + iw} y1={Y(v)} y2={Y(v)} stroke="var(--grid)" strokeDasharray={v ? "2 4" : undefined} />
                  <text x={L - 8} y={Y(v) + 4} textAnchor="end" className="num fill-[var(--faint)] text-[11px]">
                    {short(v)}
                  </text>
                </g>
              ))}
              {ticks.map((s) => (
                <text key={s} x={X(s)} y={H - 7} textAnchor="middle" className="num fill-[var(--faint)] text-[11px]">
                  {clock(startMs + s * 1000, tickEvery < 60)}
                </text>
              ))}
              {bands.map((o, k) => (
                <g key={k}>
                  <rect x={X(o.from)} y={T} width={X(o.to) - X(o.from)} height={ih} fill="var(--band)" />
                  <line x1={X(o.from)} x2={X(o.from)} y1={T} y2={T + ih} stroke="var(--red)" strokeOpacity={0.35} strokeDasharray="3 3" />
                  {X(o.to) - X(o.from) > 64 && (
                    <text x={X((o.from + o.to) / 2)} y={T + 14} textAnchor="middle" className="fill-[var(--faint)] text-[11px]">
                      {t("outage")}
                    </text>
                  )}
                </g>
              ))}

              <g clipPath="url(#flow-clip)">
                {goal && goalLine && (
                  <path data-goal="" d={goalLine} fill="none" stroke={goal.color} strokeOpacity={0.7} strokeWidth={1.5} strokeDasharray="5 4" />
                )}
                {paths.map(({ s, line }) => (
                  <path key={s.key} data-series={s.key} d={line} fill="none" stroke={s.color} strokeWidth={s.main ? 2 : 1.5} strokeLinejoin="round" strokeLinecap="round" />
                ))}
              </g>

              {labels &&
                hover == null &&
                ends.map(({ s, v, y, goal: isGoal }) => (
                  <g key={s.key + (isGoal ? "-goal" : "")}>
                    <text x={L + iw + 10} y={(y - 2).toFixed(1)} className={cx("num text-[13px] font-medium", isGoal ? "fill-[var(--mute)]" : "fill-[var(--ink)]")}>
                      {num(v)}
                    </text>
                    <text x={L + iw + 10} y={(y + 12).toFixed(1)} className="fill-[var(--faint)] text-[11px]">
                      {isGoal ? t("goal") : t(s.label)}
                    </text>
                  </g>
                ))}

              {hover != null && (
                <g>
                  <line x1={hx} x2={hx} y1={T} y2={T + ih} stroke="var(--mute)" strokeDasharray="3 3" />
                  {shown.map((s) => (
                    <g key={s.key}>
                      <circle cx={hx} cy={Y(value(s.key, hover))} r={3.5} fill="var(--raise)" stroke={s.color} strokeWidth={2} />
                    </g>
                  ))}
                </g>
              )}
            </>
          )}
        </svg>
        {hover != null && (
          <div role="tooltip" className="pointer-events-none absolute inset-0">
            <span
              className="num absolute -translate-x-1/2 rounded-md bg-[var(--ink)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--raise)]"
              style={{ left: hx, top: T + ih + 3 }}
            >
              {clock(startMs + hover * 1000, withSec)}
            </span>
            {tags.map(({ s, v, y, goal: isGoal }) => (
              <span
                key={s.key + (isGoal ? "-goal" : "")}
                className="absolute flex w-[150px] -translate-y-1/2 items-center gap-1.5 rounded-md border border-line bg-raise px-2 py-1 text-xs shadow-[var(--tip-shadow)] dark:bg-grid"
                style={{ left: tagLeft, top: y }}
              >
                {isGoal ? (
                  <i className="h-0 w-2 shrink-0 border-t border-dashed" style={{ borderColor: s.color }} />
                ) : (
                  <i className="size-1.5 shrink-0 rounded-full" style={{ background: s.color }} />
                )}
                <span className="truncate text-mute">{isGoal ? t("goal") : t(s.label)}</span>
                <b className="num ml-auto font-medium text-ink">{num(v)}</b>
              </span>
            ))}
          </div>
        )}
      </div>
      <Overview
        S={S}
        L={L}
        iw={iw}
        W={W}
        view={view}
        setView={setView}
        series={all.find((x) => x.main)!}
        value={valueOver}
        bands={board.outages.map((o) => ({ from: Math.max(0, secOf(o.start)), to: Math.min(S, secOf(o.end)) })).filter((o) => o.to > o.from)}
        label={t("chart_strip")}
        svgRef={strip}
      />
      <p id="flow-hint" className="sr-only">
        {t("chart_hint")}
      </p>
      <table className="sr-only">
        <caption>{t("chart_title")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("chart_time")}</th>
            {SERIES.cum.map((s) => (
              <th key={s.key} scope="col">
                {t(s.label)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {flow
            .filter((_, i) => i % 12 === 0 || i === flow.length - 1)
            .map((p) => (
              <tr key={p.at}>
                <th scope="row">{hhmm(p.at)}</th>
                <td>{num(p.received)}</td>
                <td>{num(p.sorted)}</td>
                <td>{num(p.dispatched)}</td>
                <td>{num(p.waiting)}</td>
              </tr>
            ))}
        </tbody>
      </table>
    </section>
  )
}

/** The whole shift in a thin strip under the chart, the part on show marked. Drag the marked part to
 * move it, drag its edges to widen or narrow it, or press anywhere else on the strip to jump there. */
function Overview({
  S,
  L,
  iw,
  W,
  view,
  setView,
  series,
  value,
  bands,
  label,
  svgRef,
}: {
  S: number
  L: number
  iw: number
  W: number
  view: [number, number]
  setView: (v: [number, number]) => void
  series: Series
  value: (key: SKey, sec: number, bucket: number) => number
  bands: { from: number; to: number }[]
  label: string
  svgRef: React.RefObject<SVGSVGElement>
}) {
  const H = 30
  const drag = useRef<{ x: number; v: [number, number]; kind: "move" | "from" | "to" } | null>(null)
  const bucket = pickBucket(S, iw)
  const X = (sec: number) => L + (sec / Math.max(1, S)) * iw
  const pts = useMemo(() => {
    const out: [number, number][] = []
    for (let sec = Math.min(S, Math.max(60, bucket)); sec <= S; sec += bucket) out.push([sec, value(series.key, sec, bucket)])
    return out
  }, [S, bucket, value, series.key])
  if (!W || S <= 0) return null
  const top = Math.max(1, ...pts.map((p) => p[1]))
  const line = polyline(pts.map(([sec, v]) => [X(sec), H - 3 - (v / top) * (H - 8)]))
  const [a, b] = view
  const xa = X(a)
  const xb = X(b)

  const secAt = (clientX: number) => {
    const r = svgRef.current!.getBoundingClientRect()
    return ((clientX - r.left - L) / iw) * S
  }
  const minW = Math.min(MIN_VIEW, S)
  const down = (e: React.PointerEvent) => {
    if (e.button !== 0) return
    const r = svgRef.current!.getBoundingClientRect()
    const px = e.clientX - r.left
    let v = view
    let kind: "move" | "from" | "to" = "move"
    if (Math.abs(px - xa) <= 6) kind = "from"
    else if (Math.abs(px - xb) <= 6) kind = "to"
    else if (px < xa || px > xb) {
      // jump: centre the window where the strip was pressed, then carry on as a move
      const w = b - a
      const at = secAt(e.clientX)
      const lo = Math.max(0, Math.min(S - w, at - w / 2))
      v = [lo, lo + w]
      setView(v)
    }
    drag.current = { x: e.clientX, v, kind }
    ;(e.currentTarget as Element).setPointerCapture(e.pointerId)
  }
  const move = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d) return
    const dx = ((e.clientX - d.x) / iw) * S
    const [p, q] = d.v
    if (d.kind === "from") setView([Math.max(0, Math.min(q - minW, p + dx)), q])
    else if (d.kind === "to") setView([p, Math.min(S, Math.max(p + minW, q + dx))])
    else {
      const lo = Math.max(0, Math.min(S - (q - p), p + dx))
      setView([lo, lo + (q - p)])
    }
  }
  const up = () => {
    drag.current = null
  }

  return (
    <svg
      ref={svgRef}
      className="mt-1 block w-full shrink-0 touch-none select-none"
      style={{ height: H }}
      role="img"
      aria-label={label}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={up}
    >
      <rect x={L} y={0.5} width={iw} height={H - 1} rx={4} fill="var(--grid)" fillOpacity={0.35} />
      {bands.map((o, k) => (
        <rect key={k} x={X(o.from)} y={1} width={X(o.to) - X(o.from)} height={H - 2} fill="var(--band)" />
      ))}
      <path d={line} fill="none" stroke={series.color} strokeOpacity={0.7} strokeWidth={1} strokeLinejoin="round" />
      <rect x={L} y={0.5} width={Math.max(0, xa - L)} height={H - 1} fill="var(--raise)" fillOpacity={0.55} />
      <rect x={xb} y={0.5} width={Math.max(0, L + iw - xb)} height={H - 1} fill="var(--raise)" fillOpacity={0.55} />
      <rect
        x={xa}
        y={0.5}
        width={Math.max(2, xb - xa)}
        height={H - 1}
        rx={3}
        fill="none"
        stroke="var(--mute)"
        className="cursor-grab active:cursor-grabbing"
        pointerEvents="none"
      />
      {[xa, xb].map((x, i) => (
        <rect key={i} x={x - 2} y={H / 2 - 7} width={4} height={14} rx={2} fill="var(--mute)" className="cursor-ew-resize" />
      ))}
    </svg>
  )
}

/** How the line stands against its target at the right edge of the view. */
function GoalGap({ now, goal }: { now: number; goal: number }) {
  const { t } = useI18n()
  if (goal <= 0) return null
  const gap = Math.round(((now - goal) / goal) * 100)
  const behind = gap < 0
  return (
    <span className={cx("num self-center px-1 text-xs", behind ? "text-[var(--red)]" : "text-mute")}>
      {gap === 0 ? t("goal_even") : behind ? t("goal_behind", { n: -gap }) : t("goal_ahead", { n: gap })}
    </span>
  )
}
