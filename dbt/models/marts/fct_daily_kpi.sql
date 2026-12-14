-- One row per operating day (by arrival date, Bangkok time).

with journey as (
    select * from {{ ref('fct_parcel_journey') }}
),

parcels as (
    select
        arrival_date                                              as op_date,
        count(*)                                                  as parcels_arrived,
        count(*) filter (where sla_status in ('on_time', 'missed')) as parcels_due,
        count(*) filter (where sla_status = 'on_time')            as parcels_on_time,
        count(*) filter (where sla_status = 'missed')             as parcels_missed,
        percentile_cont(0.5) within group (order by dwell_min)    as dwell_p50_min,
        percentile_cont(0.9) within group (order by dwell_min)    as dwell_p90_min,
        count(*) filter (where n_missorts > 0)                    as parcels_missorted,
        count(*) filter (where n_noreads > 0)                     as parcels_noread
    from journey
    group by 1
),

hourly as (
    select
        op_date,
        sum(forecast_parcels) as forecast_parcels,
        sum(sorter_down_min)  as sorter_down_min,
        sum(sorter_slow_min)  as sorter_slow_min,
        max(unsorted_backlog) as peak_unsorted_backlog
    from {{ ref('fct_hourly_flow') }}
    group by 1
),

trucks as (
    select
        departure_date as op_date,
        count(*) filter (where status = 'cancelled') as trucks_cancelled,
        count(*) filter (where departure_delay_min > 15) as trucks_late_over_15min
    from {{ ref('fct_outbound_trip') }}
    group by 1
)

select
    p.op_date,
    extract(isodow from p.op_date)::int                                as iso_weekday,
    p.parcels_arrived,
    h.forecast_parcels,
    round((p.parcels_arrived - h.forecast_parcels)::numeric / nullif(h.forecast_parcels, 0), 3) as forecast_error,
    p.parcels_due,
    p.parcels_on_time,
    p.parcels_missed,
    round(p.parcels_on_time::numeric / nullif(p.parcels_due, 0), 4)    as on_time_rate,
    round(p.dwell_p50_min::numeric, 1)                                 as dwell_p50_min,
    round(p.dwell_p90_min::numeric, 1)                                 as dwell_p90_min,
    round(p.parcels_missorted::numeric / p.parcels_arrived, 4)         as missort_rate,
    round(p.parcels_noread::numeric / p.parcels_arrived, 4)            as noread_rate,
    round(h.sorter_down_min::numeric, 1)                               as sorter_down_min,
    round(h.sorter_slow_min::numeric, 1)                               as sorter_slow_min,
    h.peak_unsorted_backlog,
    coalesce(t.trucks_cancelled, 0)                                    as trucks_cancelled,
    coalesce(t.trucks_late_over_15min, 0)                              as trucks_late_over_15min
from parcels p
left join hourly h using (op_date)
left join trucks t using (op_date)
