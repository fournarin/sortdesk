-- sortdesk: one simulated parcel sort center.
-- ref   = reference data, ops = what happened on the floor,
-- truth = injected incidents (answer key, hidden from the agent),
-- mart  = reserved for the full dbt models,
-- kpi   = dbt models the agent is allowed to read,
-- app   = what the app itself writes (approved outgoing messages).

do $$ begin
  execute format('alter database %I set timezone to %L', current_database(), 'Asia/Bangkok');
end $$;
set timezone to 'Asia/Bangkok';

create schema if not exists ref;
create schema if not exists ops;
create schema if not exists truth;
create schema if not exists mart;
create schema if not exists kpi;
create schema if not exists app;

do $$ begin
  create type ops.scan_type as enum
    ('arrive', 'unload', 'induct', 'noread', 'sort', 'missort', 'rework', 'load', 'depart');
exception when duplicate_object then null; end $$;

create table if not exists ref.dest_hub (
  hub_id      int primary key,
  code        text not null unique,
  name_th     text not null,
  name_en     text not null,
  region      text not null
);

create table if not exists ref.chute (
  chute_id         int primary key,
  hub_id           int not null references ref.dest_hub,
  capacity_parcels int not null
);

create table if not exists ref.station (
  station_id   int primary key,
  station_type text not null,   -- dock, induct, manual_sort
  code         text not null unique,
  rated_pph    int not null      -- parcels per hour at full staffing
);

create table if not exists ref.staff (
  staff_id    int primary key,
  role        text not null,     -- unload, induct, manual_sort, load
  home_shift  text not null,     -- day 07-15, evening 15-23, night 23-07
  skill_level int not null       -- 1..3
);

create table if not exists ref.outbound_route (
  route_id        int primary key,
  hub_id          int not null references ref.dest_hub,
  depart_time     time not null,
  cutoff_time     time not null,  -- last sort time to make the truck
  departs_next_day boolean not null, -- true when the truck leaves after midnight of the operating day
  capacity        int not null    -- parcels per truck
);

create table if not exists ops.inbound_trip (
  trip_id           int primary key,
  origin_code       text not null,
  planned_arrival   timestamptz not null,
  actual_arrival    timestamptz not null,
  dock_station_id   int references ref.station,
  unload_start      timestamptz,
  parcel_count      int not null
);

create table if not exists ops.parcel (
  parcel_id        bigint primary key,
  inbound_trip_id  int not null references ops.inbound_trip,
  dest_hub_id      int not null references ref.dest_hub,
  seller_id        int not null,
  size_class       char(1) not null,  -- S, M, L (L goes to manual sort)
  planned_chute_id int not null references ref.chute,
  promised_trip_id int               -- first truck it should make (cut-off >= arrival + 2.5 h)
);

create table if not exists ops.outbound_trip (
  trip_id           int primary key,
  route_id          int not null references ref.outbound_route,
  dest_hub_id       int not null references ref.dest_hub,
  cutoff            timestamptz not null,
  planned_departure timestamptz not null,
  actual_departure  timestamptz,
  capacity          int not null,
  loaded_count      int not null,
  status            text not null     -- departed, cancelled, scheduled
);

create table if not exists ops.scan_event (
  parcel_id  bigint not null,
  ts         timestamptz not null,
  event      ops.scan_type not null,
  station_id int,
  chute_id   int,
  staff_id   int,
  trip_id    int                      -- outbound trip, on load and depart
);

create table if not exists ops.sorter_state (
  start_ts    timestamptz not null,
  end_ts      timestamptz not null,
  state       text not null,          -- down, slow (running otherwise)
  reason_code text not null
);

create table if not exists ops.attendance (
  staff_id       int not null references ref.staff,
  shift_date     date not null,       -- date the shift starts
  shift          text not null,
  status         text not null,       -- present, late, absent, overtime
  minutes_worked int not null
);

create table if not exists ops.labor_plan (
  shift_date    date not null,
  shift         text not null,
  role          text not null,
  planned_heads int not null,
  primary key (shift_date, shift, role)
);

create table if not exists ops.volume_forecast (
  forecast_hour timestamptz primary key,
  parcels       int not null           -- inbound parcels expected in the hour, made the day before
);

create table if not exists truth.incident (
  incident_id       int primary key,
  type              text not null,
  start_ts          timestamptz not null,
  end_ts            timestamptz not null,
  target            text,
  params            jsonb not null,
  expected_symptoms text not null
);

create table if not exists truth.parcel_cause (
  parcel_id   bigint not null,
  incident_id int not null references truth.incident
);

-- Messages the shift lead approved. Nothing delivers them yet (sent_at stays null).
create table if not exists app.outbox (
  outbox_id   bigint generated always as identity primary key,
  thread_id   text not null unique,   -- one approval pause can queue one message
  channel     text not null,
  message     text not null,
  approved_at timestamptz not null default now(),
  sent_at     timestamptz
);
