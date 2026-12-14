-- One row per shift and role: heads planned vs heads who showed up.

with attendance as (
    select a.shift_date, a.shift, st.role, a.status, a.minutes_worked
    from {{ ref('stg_attendance') }} a
    join {{ ref('stg_staff') }} st on st.staff_id = a.staff_id
),

actual as (
    select
        shift_date,
        shift,
        role,
        count(*) filter (where status in ('present', 'late', 'absent')) as rostered_heads,
        count(*) filter (where status = 'present')  as on_time_heads,
        count(*) filter (where status = 'late')     as late_heads,
        count(*) filter (where status = 'absent')   as absent_heads,
        count(*) filter (where status = 'overtime') as overtime_heads,
        round(sum(minutes_worked) / 60.0, 1)        as hours_worked
    from attendance
    group by 1, 2, 3
)

select
    p.shift_date,
    p.shift,
    p.role,
    p.planned_heads,
    coalesce(a.rostered_heads, 0)  as rostered_heads,
    coalesce(a.on_time_heads, 0)   as on_time_heads,
    coalesce(a.late_heads, 0)      as late_heads,
    coalesce(a.absent_heads, 0)    as absent_heads,
    coalesce(a.overtime_heads, 0)  as overtime_heads,
    coalesce(a.on_time_heads, 0) + coalesce(a.late_heads, 0) + coalesce(a.overtime_heads, 0) as worked_heads,
    round(coalesce(a.absent_heads, 0)::numeric / nullif(a.rostered_heads, 0), 3) as absence_rate,
    coalesce(a.hours_worked, 0)    as hours_worked
from {{ ref('stg_labor_plan') }} p
left join actual a using (shift_date, shift, role)
