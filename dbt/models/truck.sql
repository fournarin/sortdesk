-- TODO(Narinthon): PLACEHOLDER KPI SQL, just enough for the whole path to run.
-- One row per outbound truck, with only what is known before it leaves. The final
-- status and load stay out, so an "as of" question cannot see the future.
select
    t.trip_id,
    h.name_en as hub_en,
    h.name_th as hub_th,
    t.cutoff
from ops.outbound_trip t
join ref.dest_hub h on h.hub_id = t.dest_hub_id
