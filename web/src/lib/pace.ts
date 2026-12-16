import type { Board } from "@/lib/api"

/** Look back over this much running time for the sort rate. */
const LOOK_BACK = 15 * 60

/**
 * How fast the line is sorting now: parcels per minute over the last 15 minutes it was running.
 * Minutes inside a sorter stop are skipped, so a stop that just ended doesn't drag the rate down.
 * `waiting` is what is waiting to be sorted at the last point of the shift.
 * `down` is true when the sorter is stopped right now.
 */
export function sortPace(board: Board): { perMin: number; waiting: number; down: boolean } {
  const flow = board.flow
  if (!flow.length) return { perMin: 0, waiting: 0, down: false }
  const t0 = new Date(flow[0].at).getTime()
  const S = Math.round((new Date(flow[flow.length - 1].at).getTime() - t0) / 1000)
  const stops = board.outages
    .filter((o) => o.state === "down")
    .map((o) => [(new Date(o.start).getTime() - t0) / 1000, (new Date(o.end).getTime() - t0) / 1000] as const)
  const stopped = (sec: number) => stops.some(([a, b]) => sec > a && sec <= b)
  const down = board.outages.some((o) => o.ongoing && o.state === "down")

  const perSec = new Map<number, number>()
  for (const [sec, n] of board.ticks?.sort ?? []) perSec.set(sec, (perSec.get(sec) ?? 0) + n)
  let run = 0
  let sorted = 0
  for (let sec = S; sec > 0 && run < LOOK_BACK; sec--) {
    if (stopped(sec)) continue
    run++
    sorted += perSec.get(sec) ?? 0
  }
  return { perMin: run ? (sorted * 60) / run : 0, waiting: flow[flow.length - 1].waiting, down }
}

export type OnTime = "late" | "tight" | "ok" | "done" | "short" | "stopped"
/** A truck is tight when its parcels are estimated to be sorted less than this long before cut-off. */
const TIGHT_MIN = 10

/**
 * Whether a truck's parcels will be sorted before it cuts off, if the line keeps sorting as it does
 * now. Parcels go through roughly in the order they reached the centre, so the last of a truck's
 * waiting parcels is sorted once `ahead` parcels have been (from the API's queue_ahead; without it,
 * the whole waiting queue): `ahead / perMin` minutes from now. `done`: nothing left to sort.
 * `short`: everything here is sorted, but some of its parcels have not reached the centre yet.
 * `stopped`: parcels wait and the sorter isn't sorting, so there is no estimate.
 * `finish` is null when there is nothing to estimate.
 */
export function onTime(
  trip: { cutoff: string; waiting_sort: number; not_arrived: number },
  pace: { perMin: number; waiting: number; down: boolean },
  asOf: string,
  ahead?: number,
): { state: OnTime; finish: number | null } {
  if (trip.waiting_sort === 0) return { state: trip.not_arrived > 0 ? "short" : "done", finish: null }
  const cut = new Date(trip.cutoff).getTime()
  if (pace.down || pace.perMin <= 0) return { state: "stopped", finish: null }
  const finish = new Date(asOf).getTime() + ((ahead ?? pace.waiting) / pace.perMin) * 60000
  const state = finish > cut ? "late" : finish > cut - TIGHT_MIN * 60000 ? "tight" : "ok"
  return { state, finish }
}
