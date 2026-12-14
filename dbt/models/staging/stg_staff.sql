select
    staff_id,
    role,
    home_shift,
    skill_level
from {{ source('ref', 'staff') }}
