select
    shift_date,
    shift,
    role,
    planned_heads
from {{ source('ops', 'labor_plan') }}
