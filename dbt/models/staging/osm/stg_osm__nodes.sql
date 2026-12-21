-- OSM points that matter for a stroller: kerbs, crossings, public lifts, entrances.
-- In OSM a kerb is a node, not a way attribute (profiling 04): milestone 4 moves it
-- onto the edges that touch the node.

with source as (

    select * from {{ source('raw', 'osm_nodes') }}

)

select
    node_id,
    {{ osm_kerb("tags ->> 'kerb'", "tags ->> 'barrier'") }}            as kerb,
    -- coalesce: a node without a highway tag gives NULL = 'crossing' -> NULL, not false
    coalesce(tags ->> 'highway' = 'crossing', false) or tags ? 'crossing' as is_crossing,
    coalesce(tags ->> 'highway' = 'elevator', false)                   as is_elevator,
    nullif(trim(tags ->> 'entrance'), '')                              as entrance,
    {{ osm_wheelchair("tags ->> 'wheelchair'") }}                      as wheelchair,
    geom::geometry(Point, 4326)                                        as geom,
    tags
from source
