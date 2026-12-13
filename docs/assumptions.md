# Assumptions

Numbers with a source are cited. Everything else is my own assumption, chosen to be
plausible, and can be changed in `sim/sortdesk_sim/`.

| value | used | source |
| --- | --- | --- |
| Thai parcel market | 10-12 million parcels/day | [Nation Thailand, Jun 2025](https://www.nationthailand.com/business/corporate/40050725) |
| hub volume | ~100,000 parcels/day | assumption, a mid-size hub |
| cross-belt sorter speed | 13,000 parcels/hour rated, 85% usable | [Körber VarioSort Parcel](https://www.koerber.com/en/solutions/logistics/sorting/variosort-parcel) for the rating; 85% is an assumption |
| manual unloading | ~1,500 parcels/hour per dock | derived from [Körber ErgoUnload](https://www.koerber.com/en/solutions/logistics/unloading/ergounload), which claims 3,000/hour and "double" the manual rate |
| induct operator | 1,500 / 1,700 / 1,900 parcels/hour by skill | assumption |
| manual sort | 500 parcels/hour per person | assumption |
| large parcels sent to manual sort | 5% | assumption |
| mis-sort rate | 0.2% normally, 15% for a full chute | assumption |
| no-read rate | 0.3% normally | assumption |
| absence | 5% per shift, late 4% | assumption |
| 12.12 effect at the hub | 2.0x on 13 Dec, 1.8x on 14 Dec | assumption; sellers ship one to two days after the sale |
| weekday pattern | Monday 1.15x ... Sunday 0.8x | assumption |
| arrival curve | peak 19:00-21:00 | assumption: first-mile pickups in the afternoon |
| departures | south first (20:30) to Bangkok last (04:00), cut-off 40 min before | assumption |
| promise | first truck whose cut-off is 2.5 h after planned arrival | assumption |

## Staffing

Shift plans are made the day before from the forecast, hour by hour, carrying the
backlog the planner expects. When a shift starts with a large backlog, the lead
calls in up to three more induct staff and enough unloaders to open more docks
(only one extra on a shift that already has a no-show problem). Those people are
recorded as `overtime` in `ops.attendance`.
