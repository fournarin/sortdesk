-- One row per parcel: when it reached each stage.
-- scan_event has one row per scan, so this pivots ~18M rows into ~3M.

select
    parcel_id,
    min(scanned_at) filter (where scan_type = 'arrive')   as arrived_at,
    min(scanned_at) filter (where scan_type = 'unload')   as unloaded_at,
    min(scanned_at) filter (where scan_type = 'induct')   as inducted_at,
    -- A missorted parcel is sorted twice. The first sort shows when the sorter
    -- touched it; the last one shows when it reached the right chute, which is
    -- what decides whether it can make the truck.
    min(scanned_at) filter (where scan_type = 'sort')     as first_sorted_at,
    max(scanned_at) filter (where scan_type = 'sort')     as sorted_at,
    max(scanned_at) filter (where scan_type = 'load')     as loaded_at,
    max(scanned_at) filter (where scan_type = 'depart')   as departed_at,
    max(outbound_trip_id) filter (where scan_type = 'depart') as outbound_trip_id,
    count(*) filter (where scan_type = 'sort')            as n_sorts,
    count(*) filter (where scan_type = 'missort')         as n_missorts,
    count(*) filter (where scan_type = 'noread')          as n_noreads,
    count(*) filter (where scan_type = 'rework')          as n_reworks
from {{ ref('stg_scan_event') }}
group by parcel_id
