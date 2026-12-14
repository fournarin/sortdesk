select
    parcel_id,
    ts           as scanned_at,
    event::text  as scan_type,
    station_id,
    chute_id,
    staff_id,
    trip_id      as outbound_trip_id
from {{ source('ops', 'scan_event') }}
