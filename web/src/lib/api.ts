// Shapes of what the FastAPI app returns (app/sortdesk_app/api.py, summary.py).

export type Trip = {
  trip_id: number;
  hub_en: string;
  hub_th: string;
  cutoff: string;
  promised: number;
  not_arrived: number;
  waiting_sort: number;
  sorted: number;
};

export type NumberSource = { value: string; source: string };

export type Answer = {
  question: string;
  as_of: string;
  text: string;
  trips: Trip[];
  source: string;
  model: string | null;
  kind: "answer" | "refuse" | "out_of_scope";
  numbers: NumberSource[];
  simulated: boolean;
  thread_id: string;
  draft: string | null;
};

export type Move = {
  from_role: string;
  to_role: string;
  people: number;
  hours_before: number | null;
  hours_after: number;
};

export type Moves = {
  as_of: string;
  text: string;
  moves: Move[];
  queues: Record<string, number>;
  heads: Record<string, number>;
  source: string;
  model: string | null;
  simulated: boolean;
  thread_id: string;
  draft: string | null;
};

export type LateTruck = {
  trip_id: number;
  destination: string;
  planned_departure: string;
  departed_at: string | null;
  late_minutes: number;
  causes: { text: string; source: string }[];
};

export type Summary = {
  shift_start: string;
  shift_end: string;
  as_of: string;
  received: number;
  dispatched: number;
  backlog: number;
  queues: Record<string, number>;
  staffing_gaps: string[];
  late_trucks: LateTruck[];
  moves: Move[];
  confirmations: number;
  text: string;
  sources: string[];
  simulated: boolean;
};

export type Health = { first_cutoff: string; last_cutoff: string; simulated: boolean };
export type OutboxRow = { message: string };

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${r.status}`);
  return body as T;
}

const post = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => call<Health>("/api/health"),
  ask: (question: string, as_of: string) => call<Answer>("/api/ask", post({ question, as_of })),
  moves: (as_of: string) => call<Moves>("/api/moves", post({ as_of })),
  overview: (as_of: string) => call<Overview>(`/api/overview?as_of=${encodeURIComponent(as_of)}`),
  hourly: (as_of: string, hours: number) =>
    call<HourPoint[]>(`/api/hourly?as_of=${encodeURIComponent(as_of)}&hours=${hours}`),
  summary: (as_of: string) => call<Summary>(`/api/summary?as_of=${encodeURIComponent(as_of)}`),
  decide: (threadId: string, approve: boolean) =>
    call<{ status: string; outbox_id: number | null }>(`/api/approvals/${threadId}`, post({ approve })),
  outbox: () => call<OutboxRow[]>("/api/outbox"),
};

export type HourPoint = { hour: string; received: number; dispatched: number; backlog: number }
/** The shift every 5 minutes from its start, the last point at the chosen time. */
export type FlowPoint = { at: string; received: number; sorted: number; dispatched: number; waiting: number }
export type Outage = { start: string; end: string; ongoing: boolean; state: "down" | "slow" }
export type Board = {
  flow: FlowPoint[]
  /** parcels the plan expected to arrive by now */
  forecast: number
  /** parcels promised to trucks planned to have left by now */
  due_out: number
  /** sorted, not yet on a truck */
  to_load: number
  /** waiting to be sorted at this minute yesterday */
  waiting_yesterday: number
  planned_heads: Record<string, number>
  outages: Outage[]
  /** events of the shift to the second: [seconds after the shift start, count] */
  ticks: Record<"arrive" | "unload" | "induct" | "sort" | "depart", [number, number][]>
  /** what the chart's targets come from: the hourly forecast, and the trucks planned to leave */
  plan?: { hours: { hour: string; parcels: number }[]; trucks: { planned_departure: string; promised: number }[] }
}
/** An inbound truck at a dock with parcels still on it, or one due soon. Times after `as_of` are null. */
export type InboundTruck = {
  trip_id: number
  origin_code: string
  planned_arrival: string
  arrived_at: string | null
  dock: string | null
  unload_start: string | null
  parcel_count: number
  unloaded: number
}
export type Overview = {
  as_of: string
  summary: Summary
  trips: Trip[]
  inbound?: InboundTruck[]
  /** per truck id: parcels waiting to be sorted up to and including that truck's last one */
  queue_ahead?: Record<string, number>
  hourly: HourPoint[]
  first_departure: string | null
  heads: Record<string, number>
  board: Board
  simulated: boolean
}
