select
    parcel_id,
    inbound_trip_id,
    dest_hub_id,
    seller_id,
    case size_class
        when 'S' then 'small'
        when 'M' then 'medium'
        when 'L' then 'large'
    end              as size_class,
    planned_chute_id,
    promised_trip_id
from {{ source('ops', 'parcel') }}
