select
    hub_id     as dest_hub_id,
    code       as hub_code,
    name_th    as hub_name_th,
    name_en    as hub_name_en,
    region
from {{ source('ref', 'dest_hub') }}
