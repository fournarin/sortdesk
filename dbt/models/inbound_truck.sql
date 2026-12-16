-- TODO(Narinthon): PLACEHOLDER KPI SQL, just enough for the desk's inbound list.
-- One row per inbound truck. The planned arrival and the parcel count come from the
-- pre-alert, so they are known before the truck turns up; the arrival and unload times
-- are filtered by "as of" in the app, which never shows a time later than that.
select
    t.trip_id,
    t.origin_code,
    t.planned_arrival,
    t.actual_arrival,
    s.code as dock,
    t.unload_start,
    t.parcel_count
from ops.inbound_trip t
left join ref.station s on s.station_id = t.dock_station_id
