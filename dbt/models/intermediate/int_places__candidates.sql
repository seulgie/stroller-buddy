{{ config(post_hook="create index on {{ this }} using gist (shape_2154)") }}

-- Every place the map can show, from the source chosen per category in milestone 1:
--   cafés, libraries, playgrounds -> OSM (only source)
--   toilets -> Paris sanisettes (acces_pmr, relais_bebe), plus OSM toilets that have no
--              Paris toilet within 20 m (other toilets: in parks, stations...)
--   parks   -> Paris green spaces (richer than OSM)
-- shape_2154 is the place itself (area or point) in Lambert-93 metres, for distances.

with osm as (

    select * from {{ ref('stg_osm__places') }}

),

paris_toilets as (

    select * from {{ ref('stg_paris__toilets') }}

),

osm_points as (

    select
        place_id,
        name,
        kind                                                          as category,
        kind in ('cafe', 'library')                                   as is_indoor,
        wheelchair                                                    as entry_label,
        has_changing_table,
        opening_hours,
        geom,
        area_geom,
        'osm'                                                         as source
    from osm
    where kind in ('cafe', 'library', 'playground')

),

toilets_from_paris as (

    select
        toilet_id                                                     as place_id,
        coalesce(address, 'Toilettes publiques')                      as name,
        'toilet'                                                      as category,
        false                                                         as is_indoor,
        case wheelchair_accessible when true then 'yes' when false then 'no' end as entry_label,
        has_changing_table,
        opening_hours_text                                            as opening_hours,
        geom,
        null::geometry(MultiPolygon, 4326)                            as area_geom,
        'paris'                                                       as source
    from paris_toilets

),

toilets_from_osm as (

    select
        o.place_id,
        coalesce(o.name, 'Toilettes')                                 as name,
        'toilet'                                                      as category,
        false                                                         as is_indoor,
        o.wheelchair                                                  as entry_label,
        o.has_changing_table,
        o.opening_hours,
        o.geom,
        o.area_geom,
        'osm'                                                         as source
    from osm as o
    where o.kind = 'toilets'
      and not exists (
          select 1
          from paris_toilets as p
          where ST_DWithin(o.geom::geography, p.geom::geography, 20)  -- same toilet
      )

),

parks as (

    select
        green_space_id                                                as place_id,
        coalesce(name, 'Espace vert')                                 as name,
        'park'                                                        as category,
        false                                                         as is_indoor,
        null::text                                                    as entry_label,
        null::boolean                                                 as has_changing_table,
        null::text                                                    as opening_hours,
        ST_PointOnSurface(geom)::geometry(Point, 4326)                as geom,
        geom                                                          as area_geom,
        'paris'                                                       as source
    from {{ ref('stg_paris__green_spaces') }}
    -- Real data (stage 6 check): half the "green spaces" are planters, green walls,
    -- ring-road verges and cemeteries. A parent can only go to the open ones.
    where space_type in ('Promenades ouvertes', 'Bois')
      and (area_m2 is null or area_m2 >= 500)

),

all_places as (

    select * from osm_points
    union all select * from toilets_from_paris
    union all select * from toilets_from_osm
    union all select * from parks

)

select
    *,
    ST_Transform(coalesce(area_geom, geom), 2154) as shape_2154
from all_places
