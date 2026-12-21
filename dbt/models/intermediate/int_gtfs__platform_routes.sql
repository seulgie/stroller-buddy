-- Which routes stop at each platform of the MVP area: (platform, route) pairs.
--
-- stop_times (12 M rows) is read straight from raw, not from a staging copy: only two
-- columns are needed, and only for the ~few thousand platforms in the area, so the
-- join is filtered first and uses the raw.gtfs_stop_times (stop_id) index.

with area_platforms as (

    select stop_id, parent_station, wheelchair_boarding
    from {{ ref('stg_gtfs__stops') }}
    where location_type = 0
      and ST_Intersects(geom, {{ paris_envelope() }})

),

served as (

    select distinct st.stop_id, st.trip_id
    from {{ source('raw', 'gtfs_stop_times') }} as st
    join area_platforms using (stop_id)

)

select distinct
    p.stop_id                                   as platform_id,
    coalesce(p.parent_station, p.stop_id)       as station_id,
    p.wheelchair_boarding,
    r.route_id,
    r.route_short_name,
    r.mode
from served as s
join {{ ref('stg_gtfs__trips') }}  as t using (trip_id)
join {{ ref('stg_gtfs__routes') }} as r using (route_id)
join area_platforms               as p using (stop_id)
