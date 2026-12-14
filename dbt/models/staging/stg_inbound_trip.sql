select
    trip_id                                                          as inbound_trip_id,
    origin_code,
    planned_arrival,
    actual_arrival,
    extract(epoch from actual_arrival - planned_arrival)::int / 60  as arrival_delay_min,
    dock_station_id,
    unload_start,
    parcel_count
from {{ source('ops', 'inbound_trip') }}
