{{ config(post_hook="create index on {{ this }} using gist (geom_2154)") }}

-- Steps in Lambert-93 metres, indexed: "steps within 50 m of every place" is a
-- spatial join, and the GiST index turns it from places x steps into a lookup.

select
    way_id,
    step_count,
    ST_Transform(geom, 2154) as geom_2154
from {{ ref('stg_osm__ways') }}
where highway = 'steps'
