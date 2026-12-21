-- Ville de Paris green spaces (parks, squares, gardens), one row per space, as areas.
-- Main source for parks (profiling: richer than OSM: category, real area, fencing).
-- The city also manages spaces outside Paris (e.g. its cemeteries in the suburbs):
-- they are real, but outside the MVP area, so they are filtered here.

with source as (

    select * from {{ source('raw', 'paris_green_spaces') }}

),

typed as (

    select
        -- the export stores the id as a number: 12345.0 -> '12345'
        'paris:green/' || regexp_replace(nsq_espace_vert::text, '\.0+$', '') as green_space_id,
        nullif(trim(nom_ev), '')                                     as name,
        nullif(trim(type_ev), '')                                    as space_type,
        nullif(trim(categorie), '')                                  as category,
        nullif(trim(adresse_codepostal::text), '')                   as postcode,
        surface_totale_reelle::double precision                      as area_m2,
        {{ oui_non('presence_cloture') }}                            as is_fenced,
        nullif(trim(ouvert_ferme::text), '')                         as open_status,
        -- Polygons only, valid, always MultiPolygon: one column type for the marts
        ST_Multi(
            ST_CollectionExtract(ST_MakeValid(geometry), 3)
        )::geometry(MultiPolygon, 4326)                              as geom
    from source
    where geometry is not null
      and nsq_espace_vert is not null

)

select *
from typed
where not ST_IsEmpty(geom)
  and ST_Intersects(geom, {{ paris_envelope() }})
