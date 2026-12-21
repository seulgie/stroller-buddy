-- One row per (station, mode): can a stroller reach the platforms of this mode?
--
-- Profiling (notebook 02) decided the rules:
--   * the station row's wheelchair_boarding is always 0 in IDFM GTFS, so access is
--     derived from the platforms, never from the station;
--   * per mode, because one station can be step-free for the tram and not for the metro.
-- step_free: TRUE if every platform of that mode is accessible (1), FALSE if any is not
-- (2), NULL (unknown) otherwise. Unknown never reads as yes.

with platforms as (

    select distinct platform_id, station_id, mode, wheelchair_boarding
    from {{ ref('int_gtfs__platform_routes') }}

),

per_mode as (

    select
        station_id,
        mode,
        count(*)                                                  as platforms,
        count(*) filter (where wheelchair_boarding = 1)           as platforms_accessible,
        count(*) filter (where wheelchair_boarding = 2)           as platforms_not_accessible,
        count(*) filter (where wheelchair_boarding = 0)           as platforms_unknown
    from platforms
    group by station_id, mode

),

lines as (

    select station_id, mode, array_agg(distinct route_short_name order by route_short_name) as lines
    from {{ ref('int_gtfs__platform_routes') }}
    where route_short_name is not null
    group by station_id, mode

),

entrances as (

    select parent_station as station_id, count(*) as entrances
    from {{ ref('stg_gtfs__stops') }}
    where location_type = 2
    group by parent_station

)

select
    per_mode.station_id || ':' || per_mode.mode                  as station_mode_id,
    per_mode.station_id,
    s.stop_name                                                   as station_name,
    per_mode.mode,
    lines.lines,
    per_mode.platforms,
    per_mode.platforms_accessible,
    per_mode.platforms_not_accessible,
    per_mode.platforms_unknown,
    case
        when per_mode.platforms_accessible = per_mode.platforms then true
        when per_mode.platforms_not_accessible > 0 then false
    end                                                           as step_free,
    coalesce(entrances.entrances, 0)                              as entrances,
    s.geom
from per_mode
join {{ ref('stg_gtfs__stops') }} as s on s.stop_id = per_mode.station_id
left join lines using (station_id, mode)
left join entrances using (station_id)
-- Platforms were picked by their own position; the station point can sit just outside
-- the area (seen on 11 stations at the edge of the buffer). Keep the station's rule.
where ST_Intersects(s.geom, {{ paris_envelope() }})
