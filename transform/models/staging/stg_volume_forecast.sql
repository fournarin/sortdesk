select
    forecast_hour,
    parcels  as forecast_parcels
from {{ source('ops', 'volume_forecast') }}
