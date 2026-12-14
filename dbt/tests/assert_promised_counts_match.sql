-- Every parcel with a promised truck must be counted on that truck exactly once.
with from_parcels as (
    select count(*) as n from {{ ref('fct_parcel_journey') }} where promised_trip_id is not null
),
from_trips as (
    select sum(promised_parcels) as n from {{ ref('fct_outbound_trip') }}
)
select * from from_parcels, from_trips where from_parcels.n <> from_trips.n
