-- Daily totals must add up to the number of parcels.
select *
from (select sum(parcels_arrived) as n from {{ ref('fct_daily_kpi') }}) d,
     (select count(*) as n from {{ ref('stg_parcel') }}) p
where d.n <> p.n
