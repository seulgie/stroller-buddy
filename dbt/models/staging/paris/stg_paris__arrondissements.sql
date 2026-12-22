-- The 20 arrondissements of Paris. commune_code matches INSEE's (75101..75120), so
-- census counts by IRIS can be summed per arrondissement and given a shape.

with source as (

    select * from {{ source('raw', 'paris_arrondissements') }}

)

select
    regexp_replace(c_arinsee::text, '\.0+$', '')               as commune_code,
    nullif(trim(l_ar), '')                                     as name,
    ST_Multi(
        ST_CollectionExtract(ST_MakeValid(geometry), 3)
    )::geometry(MultiPolygon, 4326)                            as geom
from source
where geometry is not null
