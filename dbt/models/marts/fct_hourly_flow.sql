-- One row per hour: parcels in, parcels through each stage, backlog, and how
-- many minutes the sorter was down or slow. This is the shift board's main feed.

with journey as (
    select arrived_at, inducted_at, sorted_at, departed_at
    from {{ ref('fct_parcel_journey') }}
),

bounds as (
    select date_trunc('hour', min(arrived_at)) as first_hour,
           date_trunc('hour', max(arrived_at)) as last_hour
    from journey
),

hours as (
    select generate_series(first_hour, last_hour, interval '1 hour') as hour_start
    from bounds
),

arrived  as (select date_trunc('hour', arrived_at)  as hour_start, count(*) as n from journey group by 1),
inducted as (select date_trunc('hour', inducted_at) as hour_start, count(*) as n from journey where inducted_at is not null group by 1),
sorted   as (select date_trunc('hour', sorted_at)   as hour_start, count(*) as n from journey where sorted_at   is not null group by 1),
departed as (select date_trunc('hour', departed_at) as hour_start, count(*) as n from journey where departed_at is not null group by 1),

-- minutes of each hour that overlap a down or slow period
sorter as (
    select
        h.hour_start,
        sum(extract(epoch from least(s.ended_at, h.hour_start + interval '1 hour')
                             - greatest(s.started_at, h.hour_start)) / 60)
            filter (where s.state = 'down') as down_min,
        sum(extract(epoch from least(s.ended_at, h.hour_start + interval '1 hour')
                             - greatest(s.started_at, h.hour_start)) / 60)
            filter (where s.state = 'slow') as slow_min
    from hours h
    join {{ ref('stg_sorter_state') }} s
      on s.started_at < h.hour_start + interval '1 hour'
     and s.ended_at   > h.hour_start
    group by 1
),

flow as (
    select
        h.hour_start,
        coalesce(a.n, 0)  as parcels_arrived,
        coalesce(i.n, 0)  as parcels_inducted,
        coalesce(s.n, 0)  as parcels_sorted,
        coalesce(d.n, 0)  as parcels_departed,
        f.forecast_parcels,
        round(coalesce(so.down_min, 0), 1) as sorter_down_min,
        round(coalesce(so.slow_min, 0), 1) as sorter_slow_min
    from hours h
    left join arrived  a  using (hour_start)
    left join inducted i  using (hour_start)
    left join sorted   s  using (hour_start)
    left join departed d  using (hour_start)
    left join sorter   so using (hour_start)
    left join {{ ref('stg_volume_forecast') }} f on f.forecast_hour = h.hour_start
)

select
    hour_start,
    (hour_start at time zone 'Asia/Bangkok')::date             as op_date,
    extract(hour from hour_start at time zone 'Asia/Bangkok')::int as hour_of_day,
    parcels_arrived,
    forecast_parcels,
    parcels_inducted,
    parcels_sorted,
    parcels_departed,
    -- arrived but not yet in a chute at the end of the hour
    sum(parcels_arrived - parcels_sorted) over (order by hour_start)   as unsorted_backlog,
    -- arrived but not yet on a truck that left
    sum(parcels_arrived - parcels_departed) over (order by hour_start) as parcels_in_hub,
    sorter_down_min,
    sorter_slow_min
from flow
