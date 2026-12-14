-- TODO(Narinthon): PLACEHOLDER KPI SQL, just enough for the whole path to run.
-- The real KPI models are mine to write. Known gap: a parcel that already missed
-- an earlier truck is not counted against the truck it rolls over to.
--
-- One row per parcel: which truck it was promised, when it reached the hub, when
-- it was last sorted into its chute, and which truck it actually left on. "Last"
-- sort because a parcel that was mis-sorted gets sorted again after rework.
with scans as (
    select
        parcel_id,
        min(ts) filter (where event = 'arrive') as arrived_at,
        max(ts) filter (where event = 'sort') as sorted_at,
        max(trip_id) filter (where event = 'depart') as departed_trip_id
    from ops.scan_event
    group by parcel_id
)

select
    p.parcel_id,
    p.dest_hub_id,
    p.promised_trip_id,
    s.arrived_at,
    s.sorted_at,
    s.departed_trip_id
from ops.parcel p
left join scans s using (parcel_id)
