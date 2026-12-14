-- A parcel cannot reach a stage before the one before it.
-- Returns the parcels where that happens; the test passes when there are none.
select parcel_id, arrived_at, unloaded_at, inducted_at, sorted_at, loaded_at, departed_at
from {{ ref('fct_parcel_journey') }}
where unloaded_at < arrived_at
   or inducted_at < unloaded_at
   or sorted_at   < coalesce(inducted_at, unloaded_at)
   or loaded_at   < sorted_at
   or departed_at < loaded_at
