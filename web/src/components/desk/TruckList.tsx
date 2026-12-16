"use client"

// The trucks, one line each, in two lists the header switches between.
// Leaving: the next trucks by cut-off time. When it cuts off and how long is left, where it goes,
// how much of what it carries is sorted, and whether the rest will be sorted in time if the line
// keeps its current pace and parcels go through in the order they arrived (lib/pace.ts). The header says whether any truck left late.
// Arriving: trucks at a dock with parcels still on board, then those due in the next two hours.
// When it arrived or is due, where from and which door, how much is off it, and its state: being
// unloaded, waiting for a door crew, due, or overdue.
import { useState } from "react"
import type { Board, InboundTruck, LateTruck, Trip } from "@/lib/api"
import { hhmm, minutesBetween, num } from "@/lib/format"
import { useI18n } from "@/lib/i18n"
import { onTime, sortPace, type OnTime } from "@/lib/pace"
import { cx } from "@/lib/utils"

type Tone = "red" | "amber" | "plain" | "faint"
const DOT: Record<Tone, string> = { red: "var(--red)", amber: "var(--acc)", plain: "var(--mute)", faint: "var(--faint)" }
const TONE: Record<OnTime, Tone> = { late: "red", stopped: "red", tight: "amber", short: "amber", ok: "plain", done: "faint" }
/** a truck waiting this long at a door for its unload to start is worth a look, twice this is a problem */
const DOOR_WAIT = 20
const ink = (x: Tone) => (x === "red" ? "text-[var(--red)]" : x === "amber" ? "text-[var(--acc-ink)]" : x === "faint" ? "text-faint" : "text-ink")

export function TruckList({
  trips,
  inbound,
  ahead,
  late,
  board,
  asOf,
  className,
}: {
  trips: Trip[]
  inbound: InboundTruck[]
  ahead: Record<string, number>
  late: LateTruck[]
  board: Board
  asOf: string
  className?: string
}) {
  const { t } = useI18n()
  const [list, setList] = useState<"out" | "in">("out")
  const seg = "h-7 px-2.5 text-[13px] text-mute transition-colors hover:text-ink aria-pressed:bg-grid aria-pressed:font-medium aria-pressed:text-ink"
  const waitingAtDoor = inbound.filter((x) => x.arrived_at && !x.unload_start).length
  const pace = sortPace(board)
  const missing = trips.filter((x) => {
    const s = onTime(x, pace, asOf, ahead[x.trip_id]).state
    return s === "late" || s === "stopped"
  }).length

  return (
    <section id="trips" className={cx("trucks flex min-h-0 flex-col rounded-xl border border-line bg-raise p-4", className)}>
      <header className="flex flex-wrap items-center gap-x-2 gap-y-2">
        <h2 className="sr-only">{t(list === "out" ? "trucks_next" : "trucks_in")}</h2>
        <div
          role="group"
          aria-label={t("trucks_pick")}
          className="flex overflow-hidden rounded-lg border border-line [&>button+button]:border-l [&>button+button]:border-line"
        >
          <button type="button" className={seg} aria-pressed={list === "out"} onClick={() => setList("out")}>
            {t("trucks_tab_out")}
          </button>
          <button type="button" className={seg} aria-pressed={list === "in"} onClick={() => setList("in")}>
            {t("trucks_tab_in")}
          </button>
        </div>
        {list === "out" ? (
          <Badge on={missing > 0 || late.length > 0} title={late.map((x) => t("late_row", { hub: x.destination, n: x.late_minutes })).join("\n")}>
            {missing ? t("ot_missing", { n: missing }) : late.length ? t("late_some", { n: late.length }) : t("ot_all_ok")}
          </Badge>
        ) : (
          <Badge on={waitingAtDoor > 0}>{waitingAtDoor ? t("in_waiting_some", { n: waitingAtDoor }) : t("in_waiting_none")}</Badge>
        )}
      </header>
      {list === "out" ? <Leaving trips={trips} ahead={ahead} late={late} board={board} asOf={asOf} /> : <Arriving trucks={inbound} asOf={asOf} />}
    </section>
  )
}

function Badge({ on, title, children }: { on: boolean; title?: string; children: React.ReactNode }) {
  return (
    <span
      className={cx("late-badge ml-auto inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs", on ? "bg-[var(--band)] text-[var(--red)]" : "text-faint")}
      title={title || undefined}
    >
      <span aria-hidden="true" className="size-1.5 rounded-full" style={{ background: on ? "var(--red)" : "var(--faint)" }} />
      {children}
    </span>
  )
}

/** One line of either list: a time over a note, a name over details, a bar, its percent, a state. */
function Row(p: {
  time: string
  timeTone: Tone
  note: string
  noteTone: Tone
  name: string
  more: React.ReactNode
  share: number
  barLabel: string
  tone: Tone
  state: string
  sub?: string
  title?: string
}) {
  const pct = Math.round(p.share * 100)
  return (
    <li className="truck-row border-t border-line py-2 text-[13px] first:border-t-0" title={p.title}>
      <span className="flex flex-col leading-tight">
        <span className={cx("num font-medium", ink(p.timeTone))}>{p.time}</span>
        <span className={cx("num text-[11px]", ink(p.noteTone))}>{p.note}</span>
      </span>
      <span className="flex min-w-0 flex-col leading-tight">
        <span className="truncate text-ink">{p.name}</span>
        <span className="truck-more num truncate text-[11px] text-faint">{p.more}</span>
      </span>
      <span
        className="truck-bar block h-1.5 overflow-hidden rounded-full bg-grid"
        role="meter"
        aria-label={p.barLabel}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
      >
        <span className="block h-full rounded-full" style={{ width: `${Math.min(100, pct)}%`, background: p.tone === "red" ? "var(--red)" : "var(--acc)" }} />
      </span>
      <span className="truck-pct num text-right text-mute">{pct}%</span>
      <span className="truck-state inline-flex items-center justify-end gap-1.5 text-xs">
        <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full" style={{ background: DOT[p.tone] }} />
        <span className="flex flex-col items-end leading-tight">
          <span className={p.tone === "red" || p.tone === "amber" ? ink(p.tone) : "text-mute"}>{p.state}</span>
          {p.sub && <span className="num text-[11px] text-faint">{p.sub}</span>}
        </span>
      </span>
    </li>
  )
}

const left = (t: ReturnType<typeof useI18n>["t"], n: number) =>
  n < 60 ? t("truck_left", { n }) : t("truck_left_h", { h: Math.floor(n / 60), m: n % 60 })

function Leaving({
  trips,
  ahead,
  late,
  board,
  asOf,
}: {
  trips: Trip[]
  ahead: Record<string, number>
  late: LateTruck[]
  board: Board
  asOf: string
}) {
  const { t, lang } = useI18n()
  const pace = sortPace(board)
  const rows = [...trips].sort((a, b) => a.cutoff.localeCompare(b.cutoff))
  const label: Record<OnTime, string> = {
    late: t("ot_late"),
    tight: t("ot_tight"),
    ok: t("ot_ok"),
    done: t("ot_done"),
    short: t("ot_short"),
    stopped: t("ot_stopped"),
  }
  const at = (ms: number) => hhmm(new Date(ms).toISOString())

  return (
    <>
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
        <>
          <ul className="mt-2 flex min-h-0 flex-1 flex-col overflow-y-auto">
            {rows.map((x) => {
              const est = onTime(x, pace, asOf, ahead[x.trip_id])
              const tone = TONE[est.state]
              const hub = lang === "th" ? x.hub_th : x.hub_en
              const mins = minutesBetween(asOf, x.cutoff)
              return (
                <Row
                  key={x.trip_id}
                  time={hhmm(x.cutoff)}
                  timeTone={tone === "red" ? "red" : "plain"}
                  note={mins < 0 ? t("truck_past", { n: -mins }) : left(t, mins)}
                  noteTone={mins <= 30 ? "amber" : "faint"}
                  name={hub}
                  more={
                    <>
                      {t("truck_waiting", { n: num(x.waiting_sort) })}
                      {x.not_arrived > 0 && <> · {t("truck_not_arrived", { n: num(x.not_arrived) })}</>}
                    </>
                  }
                  share={x.promised ? x.sorted / x.promised : 0}
                  barLabel={hub}
                  tone={tone}
                  state={label[est.state]}
                  sub={est.finish != null ? t("ot_finish", { at: at(est.finish) }) : undefined}
                />
              )
            })}
          </ul>
          <p className="mt-1 shrink-0 truncate text-[11px] text-faint" title={t("pace_how")}>
            {pace.down ? t("pace_down") : t("pace_note", { n: num(Math.round(pace.perMin)) })}
          </p>
        </>
      )}
    </>
  )
}

function Arriving({ trucks, asOf }: { trucks: InboundTruck[]; asOf: string }) {
  const { t } = useI18n()
  if (!trucks.length) return <p className="py-6 text-[13px] text-mute">{t("in_none")}</p>
  const door = (d: string | null) => (d ? t("in_door", { n: Number(d.replace(/\D/g, "")) || d }) : "")

  return (
    <ul className="mt-2 flex min-h-0 flex-1 flex-col overflow-y-auto">
      {trucks.map((x) => {
        let tone: Tone
        let state: string
        let time: string
        let note: string
        let noteTone: Tone = "faint"
        if (x.arrived_at && x.unload_start) {
          tone = "plain"
          state = t("in_unloading")
          time = hhmm(x.arrived_at)
          note = t("in_since", { at: hhmm(x.unload_start) })
        } else if (x.arrived_at) {
          const wait = minutesBetween(x.arrived_at, asOf)
          tone = wait >= DOOR_WAIT * 2 ? "red" : wait >= DOOR_WAIT ? "amber" : "plain"
          state = t("in_waiting", { n: wait })
          time = hhmm(x.arrived_at)
          note = t("in_arrived")
        } else {
          const due = minutesBetween(asOf, x.planned_arrival)
          tone = due < -15 ? "red" : due < 0 ? "amber" : "faint"
          state = due < 0 ? t("in_overdue", { n: -due }) : t("in_due")
          time = hhmm(x.planned_arrival)
          note = due < 0 ? t("in_planned") : left(t, due)
          noteTone = due < 0 ? tone : "faint"
        }
        const from = t("in_from", { o: x.origin_code })
        return (
          <Row
            key={x.trip_id}
            time={time}
            timeTone={x.arrived_at ? "plain" : "faint"}
            note={note}
            noteTone={noteTone}
            name={from}
            more={[door(x.dock), x.arrived_at ? t("in_left_on", { n: num(x.parcel_count - x.unloaded) }) : t("in_count", { n: num(x.parcel_count) })]
              .filter(Boolean)
              .join(" · ")}
            share={x.parcel_count ? x.unloaded / x.parcel_count : 0}
            barLabel={from}
            tone={tone}
            state={state}
          />
        )
      })}
    </ul>
  )
}
