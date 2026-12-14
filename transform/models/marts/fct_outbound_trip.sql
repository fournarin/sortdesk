-- One row per outbound truck, with how many of the parcels promised to it
-- actually made it. A shift lead looks at this to see which trucks are at risk.

with trips as (
    select * from {{ ref('stg_outbound_trip') }}
),

promised as (
    select
        promised_trip_id                               as outbound_trip_id,
        count(*)                                       as promised_parcels,
        count(*) filter (where sla_status = 'on_time') as promised_on_time,
        count(*) filter (where sla_status = 'missed')  as promised_missed
    from {{ ref('fct_parcel_journey') }}
    where promised_trip_id is not null
    group by 1
)

select
    t.outbound_trip_id,
    t.route_id,
    t.dest_hub_id,
    h.hub_code,
    h.hub_name_en,
    h.region,
    t.cutoff_at,
    t.planned_departure,
    t.actual_departure,
    (t.planned_departure at time zone 'Asia/Bangkok')::date as departure_date,
    t.departure_delay_min,
    t.status,
    t.capacity,
    t.loaded_count,
    round(t.loaded_count::numeric / nullif(t.capacity, 0), 3)  as fill_rate,
    coalesce(pr.promised_parcels, 0)                           as promised_parcels,
    coalesce(pr.promised_on_time, 0)                           as promised_on_time,
    coalesce(pr.promised_missed, 0)                            as promised_missed,
    round(pr.promised_on_time::numeric
          / nullif(pr.promised_on_time + pr.promised_missed, 0), 4) as on_time_rate
from trips t
join {{ ref('stg_dest_hub') }} h on h.dest_hub_id = t.dest_hub_id
left join promised pr on pr.outbound_trip_id = t.outbound_trip_id
