{{ config(
    post_hook=[
        "create index if not exists fct_parcel_journey_arrival_date on {{ this }} (arrival_date)",
        "create index if not exists fct_parcel_journey_outbound_trip on {{ this }} (outbound_trip_id)",
        "create index if not exists fct_parcel_journey_promised_trip on {{ this }} (promised_trip_id)"
    ]
) }}

-- One row per parcel, from arrival at the hub to departure on a truck.
-- This is the table most KPIs and the agent's questions start from.

with stages as (
    select * from {{ ref('int_parcel_stage_times') }}
),

parcels as (
    select * from {{ ref('stg_parcel') }}
),

trips as (
    select * from {{ ref('stg_outbound_trip') }}
),

hubs as (
    select * from {{ ref('stg_dest_hub') }}
)

select
    p.parcel_id,
    p.inbound_trip_id,
    p.dest_hub_id,
    h.hub_code,
    h.region,
    p.size_class,
    p.seller_id,

    s.arrived_at,
    (s.arrived_at at time zone 'Asia/Bangkok')::date             as arrival_date,
    extract(hour from s.arrived_at at time zone 'Asia/Bangkok')::int as arrival_hour,
    s.unloaded_at,
    s.inducted_at,
    s.first_sorted_at,
    s.sorted_at,
    s.loaded_at,
    s.departed_at,

    -- minutes spent in each part of the hub
    extract(epoch from s.unloaded_at - s.arrived_at) / 60       as yard_wait_min,
    extract(epoch from s.inducted_at - s.unloaded_at) / 60      as induct_wait_min,
    extract(epoch from s.sorted_at - coalesce(s.inducted_at, s.unloaded_at)) / 60 as sort_min,
    extract(epoch from s.departed_at - s.sorted_at) / 60        as chute_to_truck_min,
    extract(epoch from s.departed_at - s.arrived_at) / 60       as dwell_min,

    s.n_sorts,
    s.n_missorts,
    s.n_noreads,
    s.n_reworks,
    (s.inducted_at is null)                                      as went_manual,

    p.promised_trip_id,
    pt.cutoff_at                                                 as promised_cutoff_at,
    pt.planned_departure                                         as promised_departure,
    s.outbound_trip_id,
    ot.planned_departure                                         as actual_trip_departure,

    -- on_time: left on the promised truck or an earlier one
    -- missed:  left on a later truck, or had not left when the data ends
    -- not_due: the promised truck leaves after the data ends
    case
        when p.promised_trip_id is null          then 'not_due'
        when pt.status = 'scheduled'             then 'not_due'
        when ot.planned_departure <= pt.planned_departure then 'on_time'
        else 'missed'
    end                                                          as sla_status
from parcels p
join stages s           on s.parcel_id = p.parcel_id
join hubs h             on h.dest_hub_id = p.dest_hub_id
left join trips pt      on pt.outbound_trip_id = p.promised_trip_id
left join trips ot      on ot.outbound_trip_id = s.outbound_trip_id
