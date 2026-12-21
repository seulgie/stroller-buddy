-- OSM highway ways with the tags the walk graph needs, typed. Every way is kept here;
-- the routing rules (drop streets whose sidewalks are mapped separately, drop foot=no...)
-- are applied when the graph is built in milestone 4, so they stay visible in one place.

with source as (

    select * from {{ source('raw', 'osm_ways') }}

)

select
    way_id,
    tags ->> 'highway'                                                  as highway,
    nullif(trim(tags ->> 'footway'), '')                               as footway,
    nullif(trim(tags ->> 'name'), '')                                  as name,
    nullif(lower(trim(tags ->> 'surface')), '')                        as surface,
    nullif(lower(trim(tags ->> 'smoothness')), '')                     as smoothness,
    case when tags ->> 'step_count' ~ '^\s*\d+\s*$'
         then trim(tags ->> 'step_count')::int end                     as step_count,
    nullif(lower(trim(tags ->> 'incline')), '')                        as incline,
    {{ osm_wheelchair("tags ->> 'wheelchair'") }}                      as wheelchair,
    nullif(lower(trim(tags ->> 'foot')), '')                           as foot,
    nullif(lower(trim(tags ->> 'access')), '')                         as access,
    -- sidewalk=separate on any side: the sidewalk is its own way (profiling 04)
    'separate' in (
        tags ->> 'sidewalk', tags ->> 'sidewalk:both',
        tags ->> 'sidewalk:left', tags ->> 'sidewalk:right'
    ) is true                                                          as has_separate_sidewalk,
    nodes,
    geom::geometry(LineString, 4326)                                   as geom,
    ST_Length(geom::geography)                                         as length_m,
    tags
from source
