-- Public toilets of the Ville de Paris, cleaned and typed.
-- One row per toilet; the source has no id, so it is derived from type + address + point.

with source as (

    select * from {{ source('raw', 'paris_toilets') }}

),

typed as (

    select
        'paris:toilet/' || md5(
            coalesce(type, '') || '|' || coalesce(adresse, '') || '|' || ST_AsText(geometry)
        )                                                     as toilet_id,
        nullif(trim(type), '')                                as toilet_type,
        nullif(trim(statut), '')                              as status,
        nullif(trim(adresse), '')                             as address,
        nullif(trim(arrondissement::text), '')                as arrondissement,
        nullif(trim(horaire), '')                             as opening_hours_text,
        {{ oui_non('acces_pmr') }}                            as wheelchair_accessible,
        {{ oui_non('relais_bebe') }}                          as has_changing_table,
        geometry::geometry(Point, 4326)                       as geom
    from source
    where geometry is not null

)

-- Exact duplicates (same type, address and point) are the same toilet listed twice
select distinct on (toilet_id) *
from typed
order by toilet_id
