-- One row per hour: the newest forecast made for that hour.
-- raw.weather_forecast keeps every hourly fetch (append-only, profiling + design note);
-- a forecast made at 13:00 for 14:00 replaces the one made at 08:00.

with source as (

    select * from {{ source('raw', 'weather_forecast') }}

)

select distinct on (ts)
    ts,
    fetched_at                  as forecast_made_at,
    temperature_2m              as temp_c,
    apparent_temperature        as feels_like_c,
    precipitation_probability   as precip_prob_pct,
    precipitation               as precip_mm,
    weather_code
from source
order by ts, fetched_at desc
