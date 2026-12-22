{{ config(post_hook="create index on {{ this }} using gist (geom)") }}

-- Graph vertices (OSM node ids) with their position, to snap a clicked point or a
-- place to the nearest vertex before routing.

with ends as (

    select source as vertex_id, ST_StartPoint(geom) as geom from {{ ref('walk_edges') }}
    union all
    select target, ST_EndPoint(geom) from {{ ref('walk_edges') }}

)

select distinct on (vertex_id)
    vertex_id,
    geom::geometry(Point, 2154) as geom
from ends
order by vertex_id
