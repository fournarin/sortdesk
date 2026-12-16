"use client"

// The shift on one chart, read to the second. Two views: running totals (parcels in, sorted, loaded
// out and waiting to be sorted) and rates (unloaded, onto the belt, sorted per minute or per
// second). The detail follows the zoom: the whole shift is drawn minute by minute, and a few minutes
// second by second. Point to read every line at that moment, drag to move along the shift, zoom with
// the wheel, the + and − buttons or the keyboard. Sorter stops are shaded behind the lines.
//
// The look (smooth lines over soft gradient fills, a light glow, value tags on the pointer line)
// follows the reference chart the user sent; the curve is monotone cubic interpolation
// (Fritsch and Carlson, 1980), so a line never swings above or below the data it passes through.
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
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
const BUCKETS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600]
const TICKS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200]
const MIN_SPAN = 60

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

/** Monotone cubic path through points sorted by x (Fritsch–Carlson tangents). */
function curve(p: [number, number][]) {
  const n = p.length
  if (n < 2) return n ? `M${p[0][0]},${p[0][1]}` : ""
  const d: number[] = []
  const m: number[] = []
  for (let i = 0; i < n - 1; i++) d.push((p[i + 1][1] - p[i][1]) / (p[i + 1][0] - p[i][0] || 1))
  m.push(d[0])
  for (let i = 1; i < n - 1; i++) m.push(d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2)
  m.push(d[n - 2])
  for (let i = 0; i < n - 1; i++) {
    if (d[i] === 0) {
      m[i] = m[i + 1] = 0
      continue
    }
    const a = m[i] / d[i]
    const b = m[i + 1] / d[i]
    const h = a * a + b * b
    if (h > 9) {
      const t = 3 / Math.sqrt(h)
      m[i] = t * a * d[i]
      m[i + 1] = t * b * d[i]
    }
  }
  let s = `M${p[0][0].toFixed(1)},${p[0][1].toFixed(1)}`
  for (let i = 0; i < n - 1; i++) {
    const dx = (p[i + 1][0] - p[i][0]) / 3
    s += `C${(p[i][0] + dx).toFixed(1)},${(p[i][1] + m[i] * dx).toFixed(1)} ${(p[i + 1][0] - dx).toFixed(1)},${(p[i + 1][1] - m[i + 1] * dx).toFixed(1)} ${p[i + 1][0].toFixed(1)},${p[i + 1][1].toFixed(1)}`
  }
  return s
}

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

  const [mode, setMode] = useState<Mode>("cum")
  const [off, setOff] = useState<Partial<Record<SKey, boolean>>>({})
  const [view, setView] = useState<[number, number]>([0, S])
  const [hov, setHov] = useState<number | null>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const drag = useRef<{ x: number; v: [number, number]; moved: boolean } | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const svg = useRef<SVGSVGElement>(null)

  useEffect(() => {
    setView([0, S])
    setHov(null)
  }, [S, startMs])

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
      if (b - a > S) [a, b] = [0, S]
      if (a < 0) [a, b] = [0, b - a]
      if (b > S) [a, b] = [a - (b - S), S]
      setView([Math.max(0, a), Math.min(S, b)])
    },
    [S],
  )

  const W = size.w
  const H = size.h
  const labels = W > 420
  const L = 48
  const R = labels ? 92 : 12
  const T = 12
  const B = 26
  const iw = Math.max(1, W - L - R)
  const ih = Math.max(1, H - T - B)
  const v1 = Math.min(view[1], S)
  const v0 = Math.max(0, Math.min(view[0], v1 - MIN_SPAN))
  const span = v1 - v0
  // about one point every two pixels: a minute a point for the whole shift, a second when close in
  const bucket = BUCKETS.find((b) => span / b <= iw / 2) ?? 600
  const withSec = bucket < 60 || span <= 15 * 60

  const zoom = useCallback(
    (k: number, centre?: number) => {
      const c = centre ?? (v0 + v1) / 2
      setRange(c - (c - v0) * k, c + (v1 - c) * k)
    },
    [v0, v1, setRange],
  )

  const value = useCallback(
    (key: SKey, sec: number) => {
      const at = Math.max(0, Math.min(S, Math.round(sec)))
      // a rate is parcels per minute over the minute up to that moment (longer when a point covers
      // more than a minute), so the line stays readable even drawn second by second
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
    [cum, w0, S, bucket],
  )

  const all = SERIES[mode]
  const unavailable = (s: Series) => s.key === "dispatched" && noOut
  const shown = all.filter((s) => !off[s.key] && !unavailable(s))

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
    for (const s of shown) for (const x of times) if (x >= v0 - bucket && x <= v1 + bucket) max = Math.max(max, value(s.key, x))
    const st = niceStep(max)
    return { top: Math.ceil(max / st) * st, step: st }
  }, [shown, times, v0, v1, bucket, value])

  const X = (s: number) => L + ((s - v0) / Math.max(1e-9, span)) * iw
  const Y = (v: number) => T + ih - (v / top) * ih

  const paths = useMemo(
    () =>
      shown.map((s) => {
        const pts = times.map((x) => [X(x), Y(value(s.key, x))] as [number, number])
        const line = curve(pts)
        const area = pts.length ? `${line}L${pts[pts.length - 1][0].toFixed(1)},${T + ih}L${pts[0][0].toFixed(1)},${T + ih}Z` : ""
        return { s, line, area }
      }),
    // X and Y follow from these
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [shown, times, value, v0, span, iw, ih, top],
  )

  const wheel = useRef<(e: WheelEvent) => void>(() => {})
  wheel.current = (e: WheelEvent) => {
    e.preventDefault()
    const r = svg.current!.getBoundingClientRect()
    const f = (e.clientX - r.left - L) / iw
    zoom(e.deltaY > 0 ? 1.25 : 1 / 1.25, v0 + f * span)
  }
  useEffect(() => {
    const el = svg.current
    if (!el) return
    const on = (e: WheelEvent) => wheel.current(e)
    el.addEventListener("wheel", on, { passive: false })
    return () => el.removeEventListener("wheel", on)
  }, [])

  if (!flow.length) return null

  const snap = (sec: number) => Math.max(times[0] ?? 0, Math.min(S, Math.round(sec / bucket) * bucket))
  const hover = hov != null && hov >= v0 && hov <= v1 ? Math.min(S, hov) : null
  const secAt = (clientX: number) => {
    const r = svg.current!.getBoundingClientRect()
    return v0 + ((clientX - r.left - L) / iw) * span
  }

  const down = (e: React.PointerEvent) => {
    drag.current = { x: e.clientX, v: [v0, v1], moved: false }
    ;(e.target as Element).setPointerCapture?.(e.pointerId)
  }
  const move = (e: React.PointerEvent) => {
    const d = drag.current
    if (d && Math.abs(e.clientX - d.x) > 3) {
      d.moved = true
      const by = ((e.clientX - d.x) / iw) * (d.v[1] - d.v[0])
      setRange(d.v[0] - by, d.v[1] - by)
      setHov(null)
      return
    }
    setHov(snap(secAt(e.clientX)))
  }
  const up = () => {
    drag.current = null
  }

  const key = (e: React.KeyboardEvent) => {
    const here = hover ?? snap(v1)
    if (e.key === "ArrowLeft") setHov(Math.max(snap(v0), here - bucket))
    else if (e.key === "ArrowRight") setHov(Math.min(S, here + bucket))
    else if (e.key === "+" || e.key === "=") zoom(1 / 1.5)
    else if (e.key === "-") zoom(1.5)
    else if (e.key === "Escape") setHov(null)
    else return
    e.preventDefault()
  }

  const pxPerSec = iw / Math.max(1e-9, span)
  const tickEvery = TICKS.find((n) => n * pxPerSec >= (withSec ? 72 : 56)) ?? 14400
  const ticks: number[] = []
  for (let s = Math.ceil(v0 / tickEvery) * tickEvery; s <= v1 + 0.01; s += tickEvery) ticks.push(s)

  const secOf = (iso: string) => (new Date(iso).getTime() - startMs) / 1000
  const bands = board.outages
    .map((o) => ({ from: Math.max(v0, secOf(o.start)), to: Math.min(v1, secOf(o.end)) }))
    .filter((o) => o.to > o.from)

  const endAt = Math.min(S, snap(v1))
  const ends = shown.map((s) => ({ s, v: value(s.key, endAt), y: Y(value(s.key, endAt)) })).sort((p, q) => p.y - q.y)
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 30) ends[i].y = ends[i - 1].y + 30
  const overflow = ends.length ? ends[ends.length - 1].y - (T + ih - 4) : 0
  if (overflow > 0) for (const e of ends) e.y -= overflow

  const res = bucket < 60 ? t("res_sec", { n: bucket }) : t("res_min", { n: bucket / 60 })
  const isAll = v0 <= 0.5 && v1 >= S - 0.5
  const isHour = Math.abs(v1 - S) < 1 && Math.abs(v0 - Math.max(0, S - 3600)) < 1
  const is10 = Math.abs(v1 - S) < 1 && Math.abs(v0 - Math.max(0, S - 600)) < 1
  const from = clock(startMs + v0 * 1000, withSec)
  const to = clock(startMs + v1 * 1000, withSec)

  // value tags beside each line where the pointer is, pushed apart so none overlap
  const tags =
    hover == null
      ? []
      : shown
          .map((s) => ({ s, v: value(s.key, hover), y: Y(value(s.key, hover)) }))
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
        <span className="flow-sub num text-[13px] text-faint">{mode === "cum" ? t("sub_cum", { res }) : t("sub_rate", { res })}</span>
        <div className="ml-auto flex flex-wrap gap-1">
          <div role="group" aria-label={t("mode_label")} className={group}>
            {(["cum", "rate"] as const).map((m) => (
              <button key={m} type="button" className={seg} aria-pressed={mode === m} onClick={() => setMode(m)}>
                {t(m === "cum" ? "mode_cum" : "mode_rate")}
              </button>
            ))}
          </div>
          <div role="group" aria-label={t("zoom_label")} className={group}>
            <button type="button" className={seg} aria-pressed={is10} onClick={() => setRange(S - 600, S)}>
              {t("range_10m")}
            </button>
            <button type="button" className={seg} aria-pressed={isHour} onClick={() => setRange(S - 3600, S)} disabled={S < 3600}>
              {t("range_hour")}
            </button>
            <button type="button" className={seg} aria-pressed={isAll} onClick={() => setRange(0, S)}>
              {t("range_all")}
            </button>
          </div>
          <div className={group}>
            <button type="button" className={cx(seg, "w-7 px-0")} aria-label={t("zoom_in")} title={t("zoom_in")} onClick={() => zoom(1 / 1.5)} disabled={span <= MIN_SPAN + 0.5}>
              ＋
            </button>
            <button type="button" className={cx(seg, "w-7 px-0")} aria-label={t("zoom_out")} title={t("zoom_out")} onClick={() => zoom(1.5)} disabled={isAll}>
              －
            </button>
          </div>
        </div>
      </header>

      <div className="mt-3 flex flex-wrap gap-1">
        {all.map((s) => {
          const na = unavailable(s)
          return (
            <button
              key={s.key}
              type="button"
              aria-pressed={!off[s.key] && !na}
              disabled={na}
              title={na ? t("s_out_none") : undefined}
              onClick={() => setOff((o) => ({ ...o, [s.key]: !o[s.key] }))}
              className="inline-flex h-7 items-center gap-2 rounded-lg border border-line px-2 text-[13px] text-faint transition-colors hover:text-ink aria-pressed:text-ink disabled:cursor-default disabled:hover:text-faint"
            >
              <i className="size-2 rounded-full bg-line" style={!off[s.key] && !na ? { background: s.color, boxShadow: `0 0 6px ${s.color}` } : undefined} />
              {t(s.label)}
              {na && <span className="sr-only">{t("s_out_none")}</span>}
            </button>
          )
        })}
      </div>

      <div ref={box} className="relative mt-2 min-h-[240px] flex-1">
        <svg
          ref={svg}
          className={cx(
            "absolute inset-0 h-full w-full touch-none rounded outline-none focus-visible:ring-2 focus-visible:ring-[var(--acc)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--raise)]",
            drag.current?.moved ? "cursor-grabbing" : "cursor-crosshair",
          )}
          role="img"
          tabIndex={0}
          aria-label={t("chart_label", { from, to })}
          aria-describedby="flow-hint"
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={up}
          onPointerCancel={up}
          onPointerLeave={() => {
            if (!drag.current) setHov(null)
          }}
          onKeyDown={key}
          onBlur={() => setHov(null)}
        >
          {W > 0 && (
            <>
              <defs>
                <clipPath id="flow-clip">
                  <rect x={L} y={0} width={iw} height={T + ih + 1} />
                </clipPath>
                {shown.map((s) => (
                  <linearGradient key={s.key} id={`flow-fill-${s.key}`} x1="0" x2="0" y1="0" y2="1">
                    <stop offset="0%" stopColor={s.color} style={{ stopOpacity: s.main ? "var(--area-main)" : "var(--area)" }} />
                    <stop offset="100%" stopColor={s.color} stopOpacity={0} />
                  </linearGradient>
                ))}
                <filter id="flow-glow" x="-5%" y="-20%" width="110%" height="140%">
                  <feGaussianBlur stdDeviation="3.5" />
                </filter>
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
                {paths.map(({ s, area }) => (
                  <path key={s.key} d={area} fill={`url(#flow-fill-${s.key})`} />
                ))}
                {paths.map(({ s, line }) => (
                  <path key={s.key} d={line} fill="none" stroke={s.color} strokeWidth={s.main ? 5 : 4} filter="url(#flow-glow)" style={{ opacity: "var(--glow)" }} />
                ))}
                {paths.map(({ s, line }) => (
                  <path key={s.key} d={line} fill="none" stroke={s.color} strokeWidth={s.main ? 2.2 : 1.6} strokeLinejoin="round" strokeLinecap="round" />
                ))}
              </g>

              {labels &&
                hover == null &&
                ends.map(({ s, v, y }) => (
                  <g key={s.key}>
                    <text x={L + iw + 10} y={(y - 2).toFixed(1)} className="num fill-[var(--ink)] text-[13px] font-medium">
                      {num(v)}
                    </text>
                    <text x={L + iw + 10} y={(y + 12).toFixed(1)} className="fill-[var(--faint)] text-[11px]">
                      {t(s.label)}
                    </text>
                  </g>
                ))}

              {hover != null && (
                <g>
                  <line x1={hx} x2={hx} y1={T} y2={T + ih} stroke="var(--mute)" strokeDasharray="3 3" />
                  {shown.map((s) => (
                    <g key={s.key}>
                      <circle cx={hx} cy={Y(value(s.key, hover))} r={7} fill={s.color} opacity={0.18} />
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
            {tags.map(({ s, v, y }) => (
              <span
                key={s.key}
                className="absolute flex w-[150px] -translate-y-1/2 items-center gap-1.5 rounded-md border border-line bg-raise px-2 py-1 text-xs shadow-[var(--tip-shadow)] dark:bg-grid"
                style={{ left: tagLeft, top: y }}
              >
                <i className="size-1.5 shrink-0 rounded-full" style={{ background: s.color }} />
                <span className="truncate text-mute">{t(s.label)}</span>
                <b className="num ml-auto font-medium text-ink">{num(v)}</b>
              </span>
            ))}
          </div>
        )}
      </div>
      <p id="flow-hint" className="sr-only">
        {t("chart_hint")} {t("drag_hint")}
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
