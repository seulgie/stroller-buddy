-- Places parents can meet at, in metres (EPSG:2154) with a GiST index, so the matching
-- can ask "within X m of both homes" with an index lookup per pair.

{{ config(post_hook="create index if not exists {{ this.name }}_g on {{ this }} using gist (g)") }}

select
    place_id,
    name,
    category,
    is_indoor,
    stroller_score,
    rank_score,
    ST_Transform(geom, 2154) as g
from {{ ref('places') }}
where category in ('park', 'playground', 'cafe', 'library')
