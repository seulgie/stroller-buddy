-- OSM cafés, toilets, libraries, parks, playgrounds, gardens: one point per place,
-- plus the area for places mapped as polygons. Limited to the MVP area.

with source as (

    select * from {{ source('raw', 'osm_places') }}

),

typed as (

    select
        'osm:'
            || case osm_type when 'N' then 'node' when 'W' then 'way' when 'R' then 'relation' end
            || '/' || osm_id                                           as place_id,
        kind,
        nullif(trim(tags ->> 'name'), '')                              as name,
        {{ osm_wheelchair("tags ->> 'wheelchair'") }}                  as wheelchair,
        {{ osm_bool("tags ->> 'changing_table'") }}                    as has_changing_table,
        nullif(trim(tags ->> 'opening_hours'), '')                     as opening_hours,
        ST_Dimension(geom) = 2                                         as is_area,
        -- A point that is always inside the shape (a centroid can fall outside an L-shape)
        (case when ST_Dimension(geom) = 2 then ST_PointOnSurface(geom) else geom end)
            ::geometry(Point, 4326)                                    as geom,
        (case when ST_Dimension(geom) = 2
              then ST_Multi(ST_CollectionExtract(ST_MakeValid(geom), 3)) end)
            ::geometry(MultiPolygon, 4326)                             as area_geom,
        tags
    from source

)

select *
from typed
where ST_Within(geom, {{ paris_envelope() }})
