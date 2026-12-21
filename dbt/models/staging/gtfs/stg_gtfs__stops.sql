-- IDFM GTFS stops, typed. Raw keeps text (ids like '0123' must stay text); here the
-- codes become numbers and an empty code becomes GTFS's documented default.

with source as (

    select * from {{ source('raw', 'gtfs_stops') }}

)

select
    stop_id,
    nullif(trim(stop_name), '')                                         as stop_name,
    -- empty location_type means 0 (stop / platform) in the GTFS spec
    coalesce(nullif(trim(location_type), ''), '0')::smallint            as location_type,
    nullif(trim(parent_station), '')                                    as parent_station,
    -- empty or 0 = no information, 1 = accessible, 2 = not accessible
    coalesce(nullif(trim(wheelchair_boarding), ''), '0')::smallint      as wheelchair_boarding,
    ST_SetSRID(ST_MakePoint(stop_lon::double precision, stop_lat::double precision), 4326)
        ::geometry(Point, 4326)                                         as geom
from source
