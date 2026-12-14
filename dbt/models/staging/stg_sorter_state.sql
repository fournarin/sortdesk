select
    start_ts                                              as started_at,
    end_ts                                                as ended_at,
    extract(epoch from end_ts - start_ts)::numeric / 60  as duration_min,
    state,
    reason_code
from {{ source('ops', 'sorter_state') }}
