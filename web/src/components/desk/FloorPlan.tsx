"use client"

// The sort line seen from above, drawn small: trucks at the inbound doors, unloading, the induct belt
// running into the sorter loop, manual sort under it, loading, and the next trucks at the outbound
// doors. Every number on it is real: people here against the staffing plan, parcels waiting at each
// stage, the sorter's state from its outage log, and the cut-off times of the next trucks. The
// trucks at the inbound doors are the latest arrivals whose parcels are still waiting to be
// unloaded, first in first out; an outbound door is red for a truck whose parcels won't be sorted
// by its cut-off at the line's current pace, orange for a tight one and green for the rest, as in
// the truck list. Belts, rollers and chutes are only the
// drawing. As the card gets narrower the drawing drops detail (trucks, then the doors) and shrinks
// its parts, rather than squeezing the text. Its height follows the window, so the desk fits one screen.
import { useEffect, useRef, useState } from "react"
import type { Overview } from "@/lib/api"
import { hhmm, minutesBetween, num } from "@/lib/format"
import { useI18n } from "@/lib/i18n"
import { onTime, sortPace } from "@/lib/pace"
import { cx } from "@/lib/utils"

const H = "clamp(170px, calc(45dvh - 160px), 220px)" // on screen: shorter on a short window
const VH = 204 // the drawing's own height
const MIN_PX = 560 // narrower than this the drawing scrolls sideways inside its card

type Parts = { uw: number; L: number; sw: number; g: number; lw: number }
type Tier = { outT: boolean; noDoors: boolean; m: Parts }

const roomy: Parts = { uw: 116, L: 196, sw: 236, g: 30, lw: 120 }
const TIERS: Tier[] = [
  { outT: true, noDoors: false, m: roomy },
  { outT: false, noDoors: false, m: roomy },
  { outT: false, noDoors: false, m: { uw: 104, L: 176, sw: 224, g: 24, lw: 112 } },
  { outT: false, noDoors: false, m: { uw: 92, L: 150, sw: 200, g: 18, lw: 96 } },
  { outT: false, noDoors: true, m: { uw: 80, L: 128, sw: 184, g: 14, lw: 88 } },
]
const IN_T = 40 // room for the trucks at the inbound doors
const MAX: Parts = { uw: 190, L: 560, sw: 340, g: 80, lw: 190 }
const SHARE: Parts = { uw: 0.15, L: 0.45, sw: 0.15, g: 0.1, lw: 0.15 }
const need = (o: Tier) => {
  const m = o.m
  return o.noDoors ? 4 + m.uw + 10 + m.L + m.sw + m.g + m.lw + 4 : 54 + (o.outT ? IN_T : 0) + m.uw + 10 + m.L + m.sw + m.g + m.lw + 16 + (o.outT ? 82 : 58)
}

/** The richest tier that fits, with the spare width shared out (each part up to its own maximum). */
export function layout(W: number): { o: Tier; v: Parts } {
  const o = TIERS.find((x) => need(x) <= W) ?? TIERS[TIERS.length - 1]
  const v = { ...o.m }
  let spare = W - need(o)
  const keys = Object.keys(v) as (keyof Parts)[]
  for (let i = 0; i < 3 && spare > 0.5; i++) {
    const open = keys.filter((k) => v[k] < MAX[k])
    const total = open.reduce((s, k) => s + SHARE[k], 0)
    if (!total) break
    let used = 0
    for (const k of open) {
      const add = Math.min((spare * SHARE[k]) / total, MAX[k] - v[k])
      v[k] += add
      used += add
    }
    spare -= used
  }
  return { o, v }
}

const r = (n: number) => Math.round(n * 10) / 10

function Person({ x, y, missing }: { x: number; y: number; missing?: boolean }) {
  return (
    <g className={missing ? "pd-miss" : "pd"} transform={`translate(${r(x)} ${r(y)})`}>
      <circle cx={0} cy={-3.6} r={2.7} />
      <path d="M-5 6.4 V4.6 A5 4.4 0 0 1 5 4.6 V6.4 Z" />
    </g>
  )
}

/** People in a grid: the first `have` drawn solid, the rest of the plan as dashed outlines. */
function People({ x, y, have, plan, cols, gap = 17, cap = 16 }: { x: number; y: number; have: number; plan: number; cols: number; gap?: number; cap?: number }) {
  const n = Math.min(cap, Math.max(have, plan))
  return (
    <>
      {Array.from({ length: n }, (_, k) => (
        <Person key={k} x={x + (k % cols) * gap} y={y + Math.floor(k / cols) * 17} missing={k >= have} />
      ))}
    </>
  )
}

function Truck({ x, cy, tone, flip }: { x: number; cy: number; tone?: "red" | "watch" | "good"; flip?: boolean }) {
  // top-down, backed onto a door on its left: trailer at the door, cab beyond, wheels showing at the sides
  const tl = 26, th = 16, cw = 9, ch = 14
  const cx0 = x + tl + 2
  const wheels = [x + 3, x + 8, cx0 + 2.5]
  return (
    // flipped, it backs onto a door on its right instead: mirrored about x
    <g className="truck" transform={flip ? `translate(${r(2 * x)} 0) scale(-1 1)` : undefined} style={{ fill: tone ? `var(--${tone === "watch" ? "acc" : tone})` : "var(--faint)", opacity: tone ? 0.8 : 0.55 }}>
      {wheels.map((wx, i) => {
        const h = i < 2 ? th : ch
        return <rect key={i} x={r(wx)} y={r(cy - h / 2 - 1.6)} width={4} height={r(h + 3.2)} rx={1} style={{ fill: "var(--ink)", opacity: 0.55 }} />
      })}
      <rect x={x} y={cy - th / 2} width={tl} height={th} rx={2} />
      <rect x={cx0} y={cy - ch / 2} width={cw} height={ch} rx={3} />
      <rect x={r(cx0 + cw - 2.6)} y={cy - ch / 2 + 2.5} width={2} height={ch - 5} rx={1} style={{ fill: "var(--raise)", opacity: 0.9 }} />
    </g>
  )
}

const Arrow = ({ x1, x2, y }: { x1: number; x2: number; y: number }) => (
  <line className="conv" x1={r(x1)} y1={y} x2={r(x2)} y2={y} markerEnd="url(#plan-arrow)" />
)

// approximate width of an 11 px label, to keep two labels on one line from running into each other
const textWidth = (s: string) => s.length * 6.4

export function FloorPlan({ data }: { data: Overview }) {
  const { t, lang } = useI18n()
  const box = useRef<HTMLDivElement>(null)
  const [px, setPx] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = box.current
    if (!el) return
    const watch = new ResizeObserver(() => setPx({ w: el.clientWidth, h: el.clientHeight }))
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  const W = (Math.max(px.w || 900, MIN_PX) * VH) / (px.h || 220)
  const { o, v } = layout(W)

  const { queues } = data.summary
  const heads = data.heads
  const plan = data.board.planned_heads
  const toLoad = data.board.to_load
  const staff = (role: string) => ({ have: heads[role] ?? 0, plan: plan[role] ?? 0 })
  const staffText = (role: string) => {
    const s = staff(role)
    return s.plan ? `${s.have}/${s.plan}` : String(s.have)
  }
  const short = (role: string) => staff(role).have < staff(role).plan
  // the stuck stage has the most parcels per person; only that queue is drawn in red
  const sorting = ["unload", "induct", "manual_sort"] as const
  const perHead = (s: string) => (queues[s] ?? 0) / Math.max(1, heads[s] ?? 0)
  const stuck = sorting.reduce((a, b) => (perHead(b) > perHead(a) ? b : a))
  const isStuck = (s: string) => s === stuck && (queues[s] ?? 0) > 0
  const longest = Math.max(1, queues.unload ?? 0, queues.induct ?? 0, queues.manual_sort ?? 0, toLoad)
  const bar = (q: number) => Math.min(1, q / longest)

  // the sorter's state from its outage log
  const stop = data.board.outages.at(-1)
  const sorterNow = stop?.ongoing ? (stop.state === "slow" ? "slow" : "down") : "run"

  // the next trucks by cut-off, for the outbound doors, coloured as the truck list colours them:
  // red when their parcels won't be sorted in time at the line's current pace
  const pace = sortPace(data.board)
  const level = (x: (typeof data.trips)[number]) => {
    const s = onTime(x, pace, data.as_of, data.queue_ahead?.[x.trip_id]).state
    return s === "late" || s === "stopped" ? "red" : s === "tight" || s === "short" ? "watch" : "good"
  }
  const next = [...data.trips].sort((a, b) => a.cutoff.localeCompare(b.cutoff)).slice(0, 4)

  // the trucks still at the inbound doors: the latest arrivals that hold the parcels waiting to be unloaded
  const startMs = data.board.flow.length ? new Date(data.board.flow[0].at).getTime() : 0
  const atDoor: number[] = []
  let held = 0
  for (const [sec, n] of [...(data.board.ticks?.arrive ?? [])].sort((a, b) => b[0] - a[0])) {
    if (held >= (queues.unload ?? 0) || atDoor.length === 4) break
    atDoor.unshift(sec)
    held += n
  }

  const P: React.ReactNode[] = []
  const left = 4
  const inOff = o.outT ? IN_T : 0
  const ux = o.noDoors ? 4 : 58 + inOff
  const uw = r(v.uw)

  if (!o.noDoors) {
    P.push(
      <text key="in-cap" className="cap" x={14} y={16}>{t("plan_in_doors")}</text>,
      ...[0, 1, 2, 3].map((k) => {
        const y = 28 + k * 44
        const sec = atDoor[k]
        return (
          <g key={`in${k}`}>
            {sec != null && <title>{t("plan_arrived", { at: hhmm(new Date(startMs + sec * 1000).toISOString()) })}</title>}
            <rect className="door" x={14 + inOff} y={y} width={8} height={34} rx={2} />
            {o.outT && sec != null && <Truck x={14 + inOff - 2} cy={y + 17} flip />}
          </g>
        )
      }),
      <Arrow key="in-arrow" x1={22 + inOff} x2={ux} y={111} />,
    )
  }

  const zone = (key: string, x: number, w: number, role: string, name: string, q: number, qLabel: string) => {
    const narrow = w < 110
    const red = isStuck(role)
    return (
      <g key={key}>
        <rect className="zf" x={x} y={26} width={w} height={170} rx={6} />
        <text className="zn" x={x + 12} y={46}>{name}</text>
        <text className={cx("zp", short(role) && "red")} x={r(x + w - 12)} y={46} textAnchor="end">{staffText(role)}</text>
        <People x={x + (narrow ? 12 : 18)} y={72} {...staff(role)} cols={role === "load" && !narrow ? 5 : 4} gap={narrow ? 15 : 17} />
        <text className="zq" x={x + 12} y={166}>{narrow ? t("plan_waiting_short") : qLabel}</text>
        <text className={cx("zq", red && "red")} x={r(x + w - 12)} y={166} textAnchor="end">
          {num(q)}
          {narrow ? "" : ` ${t("unit")}`}
        </text>
        <rect className="qb" x={x + 12} y={176} width={r(w - 24)} height={6} rx={3} />
        <rect className={cx("qf", red && "red")} x={x + 12} y={176} width={r((w - 24) * bar(q))} height={6} rx={3} />
      </g>
    )
  }

  P.push(zone("unload", ux, uw, "unload", t("stage_unload"), queues.unload ?? 0, t("plan_waiting")))

  // the induct belt runs under the sorter loop
  const ix = r(ux + uw + 10)
  const L = r(v.L)
  const sx = r(ix + L)
  const sw = r(v.sw)
  const cxs = r(sx + sw / 2)
  const induct = staff("induct")
  const missing = induct.plan - induct.have
  const f = L / 228
  const lanes: [number, number][][] = [
    [[4, 14], [21, 16], [40, 13], [56, 15], [75, 14], [98, 13], [126, 15], [160, 13], [198, 14]],
    [[6, 15], [24, 13], [40, 16], [60, 14], [82, 13], [108, 15], [140, 13], [178, 14]],
  ]
  const parcels: React.ReactNode[] = []
  lanes.forEach((lane, li) => {
    let end = 0
    lane.forEach(([x, w], k) => {
      const p = Math.max(x * f, end)
      end = p + w + 2
      if (p + w < L - 4) parcels.push(<rect key={`${li}-${k}`} className="parcel" x={r(ix + p)} y={li ? 102 : 80} width={w} height={14} rx={2} />)
    })
  })
  const slots = [0.254, 0.474, 0.693]
  const inductPeople = Math.min(6, Math.max(induct.have, induct.plan))
  P.push(
    <g key="induct">
      <text className="zn" x={ix + 4} y={42}>{t("stage_induct")}</text>
      {missing > 0 && L >= 180 && (
        <text className="note red" x={r(ix + L - 52)} y={42} textAnchor="end">{t("plan_short", { n: missing })}</text>
      )}
      <text className={cx("zp", short("induct") && "red")} x={r(ix + L - 16)} y={42} textAnchor="end">{staffText("induct")}</text>
      <rect className="belt" x={ix} y={72} width={r(L + 34)} height={52} rx={4} />
      {Array.from({ length: Math.max(0, Math.floor((sx - 2 - (ix + 8)) / 10) + 1) }, (_, k) => (
        <line key={k} className="roll" x1={r(ix + 8 + k * 10)} y1={73} x2={r(ix + 8 + k * 10)} y2={123} />
      ))}
      {parcels}
      {Array.from({ length: inductPeople }, (_, k) => (
        <Person key={k} x={ix + L * slots[k % 3]} y={k < 3 ? 58 : 138} missing={k >= induct.have} />
      ))}
      <text className="zq" x={ix + 4} y={170}>{t("plan_waiting")}</text>
      <text className={cx("zq", isStuck("induct") && "red")} x={r(ix + L - 16)} y={170} textAnchor="end">
        {num(queues.induct ?? 0)} {t("unit")}
      </text>
      <rect className="qb" x={ix + 4} y={176} width={r(L - 20)} height={6} rx={3} />
      <rect className={cx("qf", isStuck("induct") && "red")} x={ix + 4} y={176} width={r((L - 20) * bar(queues.induct ?? 0))} height={6} rx={3} />
    </g>,
  )

  // the sorter loop, with its chutes along both sides
  const chutes = 9
  const step = (sw - 88) / (chutes - 1)
  const stopped = stop ? minutesBetween(stop.start, stop.end) : 0
  const stopNote = !stop
    ? ""
    : stop.ongoing
      ? t("sorter_since", { at: hhmm(stop.start) })
      : sw >= 260
        ? t("sorter_was", { from: hhmm(stop.start), to: hhmm(stop.end) })
        : t("sorter_was_short", { n: stopped })
  P.push(
    <g key="sorter">
      <rect className={cx("loop", sorterNow !== "run" && "red")} x={sx} y={36} width={sw} height={104} rx={52} />
      {Array.from({ length: chutes }, (_, k) => {
        const x = r(sx + 44 + k * step)
        return (
          <g key={k}>
            <line className="chute" x1={x} y1={36} x2={x} y2={22} />
            <line className="chute" x1={x} y1={140} x2={x} y2={154} />
          </g>
        )
      })}
      <text className="zn" x={cxs} y={82} textAnchor="middle">{t("sorter")}</text>
      <text className={cx("note", sorterNow === "run" ? "good" : "red")} x={cxs} y={100} textAnchor="middle">
        {t(sorterNow === "run" ? "sorter_run" : sorterNow === "slow" ? "sorter_slow" : "sorter_down")}
      </text>
      {stopNote && <text className="note" x={cxs} y={116} textAnchor="middle">{stopNote}</text>}
      <path className="conv" d={`M${cxs} 140 L${cxs} 164`} markerEnd="url(#plan-arrow)" />
    </g>,
  )

  // manual sort, in a strip under the sorter: name, people, and what is waiting at the right
  const manual = staff("manual_sort")
  const waitText = `${t("plan_waiting_short")} ${num(queues.manual_sort ?? 0)}`
  const dotsFrom = sx + (sw >= 290 ? 92 : 86)
  const dotsGap = sw >= 290 ? 17 : 14
  const room = sx + sw - 12 - textWidth(waitText) - 10 - dotsFrom
  const manualPeople = Math.max(manual.have, manual.plan)
  P.push(
    <g key="manual">
      <rect className="zf" x={sx} y={164} width={sw} height={32} rx={6} />
      <text className="zn" x={sx + 12} y={185}>{t("stage_manual_sort")}</text>
      <text className={cx("zp", short("manual_sort") && "red")} x={r(sx + 56 + (lang === "en" ? 34 : 0))} y={185}>{staffText("manual_sort")}</text>
      {lang === "th" && manualPeople * dotsGap <= room && <People x={r(dotsFrom)} y={180} {...manual} cols={manualPeople} gap={dotsGap} />}
      <text className={cx("zp", isStuck("manual_sort") && "red")} x={r(sx + sw - 12)} y={185} textAnchor="end">{waitText}</text>
    </g>,
  )

  const lx = r(sx + sw + v.g)
  const lw = r(v.lw)
  P.push(<Arrow key="to-load" x1={sx + sw} x2={lx} y={88} />)
  P.push(zone("load", lx, lw, "load", t("stage_load"), toLoad, t("plan_to_load")))

  const ox = r(lx + lw + 16)
  if (!o.noDoors) {
    P.push(<Arrow key="out-arrow" x1={lx + lw} x2={ox} y={111} />, <text key="out-cap" className="cap" x={ox} y={16}>{t("plan_out_doors")}</text>)
    ;[0, 1, 2, 3].forEach((k) => {
      const y = 28 + k * 44
      const trip = next[k]
      const red = !!trip && level(trip) === "red"
      P.push(
        <g key={`out${k}`}>
          {trip && <title>{`${hhmm(trip.cutoff)} ${lang === "th" ? trip.hub_th : trip.hub_en}`}</title>}
          <rect className={cx("door", trip && level(trip))} x={ox} y={y} width={8} height={34} rx={2} />
          {trip && (
            <text className={cx("zq num", red && "red")} x={r(ox + 14)} y={y + 21}>
              {hhmm(trip.cutoff)}
            </text>
          )}
          {o.outT && trip && <Truck x={r(ox + 46)} cy={y + 17} tone={level(trip)} />}
        </g>,
      )
    })
  }
  const right = o.noDoors ? lx + lw + 4 : ox + (o.outT ? 86 : 58)

  return (
    <div ref={box} className="plan overflow-x-auto" style={{ height: H }}>
      <svg
        viewBox={`${left} 0 ${r(right - left)} ${VH}`}
        preserveAspectRatio="xMidYMid meet"
        style={{ minWidth: MIN_PX }}
        className="block h-full w-full"
        role="img"
        aria-label={t("plan_title")}
      >
        <defs>
          <marker id="plan-arrow" viewBox="0 0 8 8" refX={7} refY={4} markerWidth={7} markerHeight={7} orient="auto">
            <path d="M0 0 L8 4 L0 8 Z" fill="context-stroke" />
          </marker>
        </defs>
        {P}
      </svg>
    </div>
  )
}
