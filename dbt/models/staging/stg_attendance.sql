select
    staff_id,
    shift_date,
    shift,
    status,
    minutes_worked
from {{ source('ops', 'attendance') }}
