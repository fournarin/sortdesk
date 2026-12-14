-- Placeholder KPI model so the whole path runs end to end.
-- The real KPI models are Narinthon's to write; replace this when they exist.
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
