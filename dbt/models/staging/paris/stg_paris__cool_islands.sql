-- Ville de Paris "îlots de fraîcheur": green spaces that stay cool, with opening rules
-- and day-by-day hours. Used for heatwave recommendations. Linked to the green spaces
-- through nsq_espace_vert (same id as stg_paris__green_spaces).
--
-- One source id can come as several rows, for two different reasons (seen 2026-12-21):
--   * one space split into several polygons (same name): union the shapes; if any other
--     attribute differs, the attribute_variants test fails the build (Hive parcel rule);
--   * unrelated spaces reusing the same id (different names, e.g. ID1598 is both a
--     boulevard flower bed and a school courtyard): kept apart, the name hash is
--     appended to the id so each place has its own.

with source as (

    select * from {{ source('raw', 'paris_cool_islands') }}

),

typed as (

    select
        'paris:cool/' || trim(identifiant)                                   as cool_island_id,
        trim(identifiant)                                                    as source_id,
        'paris:green/' || regexp_replace(nsq_espace_vert::text, '\.0+$', '') as green_space_id,
        nullif(trim(nom), '')                                                as name,
        nullif(trim(type), '')                                               as space_type,
        nullif(trim(categorie), '')                                          as category,
        nullif(trim(statut_ouverture), '')                                   as open_status,
        {{ oui_non('ouvert_24h') }}                                          as is_open_24h,
        {{ oui_non('canicule_ouverture') }}                                  as opens_longer_in_heatwave,
        {{ oui_non('ouverture_estivale_nocturne') }}                         as opens_at_night_in_summer,
        nullif(trim(horaires_periode), '')                                   as hours_period,
        -- one JSON object instead of seven columns: the API returns it as is
        jsonb_strip_nulls(jsonb_build_object(
            'mon', nullif(trim(horaires_lundi), ''),
            'tue', nullif(trim(horaires_mardi), ''),
            'wed', nullif(trim(horaires_mercredi), ''),
            'thu', nullif(trim(horaires_jeudi), ''),
            'fri', nullif(trim(horaires_vendredi), ''),
            'sat', nullif(trim(horaires_samedi), ''),
            'sun', nullif(trim(horaires_dimanche), '')
        ))                                                                   as hours,
        proportion_vegetation_haute                                          as high_vegetation_share,
        ST_Multi(
            ST_CollectionExtract(ST_MakeValid(geometry), 3)
        )::geometry(MultiPolygon, 4326)                                      as geom
    from source
    where geometry is not null
      and nullif(trim(identifiant), '') is not null

),

in_area as (

    select *
    from typed
    where not ST_IsEmpty(geom)
      and ST_Intersects(geom, {{ paris_envelope() }})

),

-- how many different places share each source id
-- (a CTE: PostgreSQL has no count(distinct ...) as a window function)
names as (

    select cool_island_id, count(distinct coalesce(lower(name), '')) as names_per_id
    from in_area
    group by cool_island_id

),

parts as (

    select in_area.*, names.names_per_id
    from in_area
    join names using (cool_island_id)

),

keyed as (

    select
        case when names_per_id = 1 then cool_island_id
             else cool_island_id || '-' || left(md5(coalesce(lower(name), '')), 6)
        end                                                            as place_key,
        names_per_id > 1                                               as source_id_is_shared,
        parts.*
    from parts

)

select
    place_key                                                          as cool_island_id,
    (array_agg(source_id))[1]                                          as source_id,
    bool_or(source_id_is_shared)                                       as source_id_is_shared,
    count(*)                                                           as source_rows,
    -- every descriptive attribute, so a conflict on any of them is caught
    count(distinct md5(jsonb_build_array(
        green_space_id, name, space_type, category, open_status, is_open_24h,
        opens_longer_in_heatwave, opens_at_night_in_summer, hours_period, hours
    )::text))                                                          as attribute_variants,
    (array_agg(green_space_id))[1]                                     as green_space_id,
    (array_agg(name))[1]                                               as name,
    (array_agg(space_type))[1]                                         as space_type,
    (array_agg(category))[1]                                           as category,
    (array_agg(open_status))[1]                                        as open_status,
    (array_agg(is_open_24h))[1]                                        as is_open_24h,
    (array_agg(opens_longer_in_heatwave))[1]                           as opens_longer_in_heatwave,
    (array_agg(opens_at_night_in_summer))[1]                           as opens_at_night_in_summer,
    (array_agg(hours_period))[1]                                       as hours_period,
    (array_agg(hours))[1]                                              as hours,
    -- vegetation differs per part: weight each part by its area
    sum(high_vegetation_share * ST_Area(geom::geography))
        / nullif(sum(ST_Area(geom::geography)) filter (where high_vegetation_share is not null), 0)
                                                                       as high_vegetation_share,
    ST_Multi(ST_CollectionExtract(ST_Union(geom), 3))::geometry(MultiPolygon, 4326)
                                                                       as geom
from keyed
group by place_key
