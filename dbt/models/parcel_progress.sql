-- TODO(Narinthon): PLACEHOLDER KPI SQL, just enough for the whole path to run.
-- The real KPI models are mine to write. Known gap: a parcel that already missed
-- an earlier truck is not counted against the truck it rolls over to.
--
-- One row per parcel: which truck it was promised, when it reached the hub, when
-- it was sorted into a chute, and which truck it actually left on. First and last
-- sort differ when a parcel was mis-sorted and sorted again after rework.
with scans as (
    select
        parcel_id,
        min(ts) filter (where event = 'arrive') as arrived_at,
        min(ts) filter (where event = 'sort') as first_sorted_at,
        max(ts) filter (where event = 'sort') as sorted_at,
        max(trip_id) filter (where event = 'depart') as departed_trip_id,
        min(ts) filter (where event = 'depart') as departed_at,
        min(ts) filter (where event = 'unload') as unloaded_at,
        min(ts) filter (where event = 'induct') as inducted_at,
        -- from this moment the parcel is waiting for a person at manual sort
        min(ts) filter (where event in ('noread', 'missort')) as exception_at
    from ops.scan_event
    group by parcel_id
)

select
    p.parcel_id,
    p.inbound_trip_id,
    p.dest_hub_id,
    p.promised_trip_id,
    s.arrived_at,
    s.first_sorted_at,
    s.sorted_at,
    s.departed_trip_id,
    s.departed_at,
    s.unloaded_at,
    s.inducted_at,
    s.exception_at,
    p.size_class = 'L' as is_large
from ops.parcel p
left join scans s using (parcel_id)
