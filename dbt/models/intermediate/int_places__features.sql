-- The four stroller_score features for every place, as facts (counts, metres,
-- yes/no/unknown). Turning them into a score is marts.places' job, so the score
-- rules can change without recomputing the spatial joins' logic.

with places as (

    select * from {{ ref('int_places__candidates') }}

),

steps as (

    select * from {{ ref('int_osm__steps') }}

),

-- Step-free rail stations only: bus stops are everywhere and would make this
-- feature say nothing (milestone 1: the 19e metro is not step-free, tram and RER E are)
stations as (

    select station_name, mode, ST_Transform(geom, 2154) as geom_2154
    from {{ ref('station_access') }}
    where step_free and mode in ('metro', 'rail', 'tram')

),

changing_toilets as (

    select shape_2154
    from places
    where category = 'toilet' and has_changing_table

)

select
    p.place_id,
    p.name,
    p.category,
    p.is_indoor,
    p.entry_label,
    p.opening_hours,
    p.source,
    p.geom,
    p.area_geom,
    (
        select count(*)
        from steps as s
        where ST_DWithin(s.geom_2154, p.shape_2154, 50)
    )                                                                 as steps_within_50m,
    nearest.station_name                                              as nearest_step_free_station,
    nearest.mode                                                      as nearest_step_free_mode,
    nearest.distance_m                                                as nearest_step_free_station_m,
    case
        when p.has_changing_table is not null then p.has_changing_table
        when exists (
            select 1 from changing_toilets as t
            where ST_DWithin(t.shape_2154, p.shape_2154, 150)
        ) then true
    end                                                               as changing_table,
    case
        when p.has_changing_table is not null then 'place'
        when exists (
            select 1 from changing_toilets as t
            where ST_DWithin(t.shape_2154, p.shape_2154, 150)
        ) then 'toilet within 150 m'
    end                                                               as changing_table_source
from places as p
left join lateral (
    -- nearest by the <-> index operator, then the exact distance in metres
    select s.station_name, s.mode, ST_Distance(s.geom_2154, ST_Transform(p.geom, 2154)) as distance_m
    from stations as s
    order by s.geom_2154 <-> ST_Transform(p.geom, 2154)
    limit 1
) as nearest on true
