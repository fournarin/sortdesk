select
    trip_id                     as outbound_trip_id,
    route_id,
    dest_hub_id,
    cutoff                      as cutoff_at,
    planned_departure,
    actual_departure,
    case when status = 'departed'
         then extract(epoch from actual_departure - planned_departure)::int / 60
    end                         as departure_delay_min,
    capacity,
    loaded_count,
    status
from {{ source('ops', 'outbound_trip') }}
