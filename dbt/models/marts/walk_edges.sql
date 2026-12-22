{{ config(post_hook=[
    "create index on {{ this }} using gist (geom)",
    "create index on {{ this }} (source)",
    "create index on {{ this }} (target)",
]) }}

-- The stroller walk graph for pgRouting: one row per edge, EPSG:2154 (metres).
-- Two costs on the same graph: length_m (shortest path) and stroller_cost (avoids
-- steps, rough surfaces and raised kerbs). Comparing the two routes is the demo.
--
-- Kerbs are OSM *node* tags (milestone 1): an edge gets the worst kerb found at either
-- of its two ends, since crossing that node means getting over that kerb.

{% set c = var('walk_cost') %}

with segments as (

    select * from {{ ref('int_walk__segments') }}

),

ways as (

    select way_id, highway, surface, step_count, incline from {{ ref('int_walk__ways') }}

),

kerbs as (

    select
        node_id,
        case kerb when 'raised' then 3 when 'unknown' then 2 when 'lowered' then 1 when 'flush' then 0 end
            as kerb_rank
    from {{ ref('stg_osm__nodes') }}
    where kerb is not null

),

edges as (

    select
        s.way_id                                                        as osm_way_id,
        s.source,
        s.target,
        s.from_seq,
        ST_Transform(s.geom, 2154)::geometry(LineString, 2154)          as geom,
        w.highway,
        w.highway = 'steps'                                             as has_steps,
        w.step_count,
        w.surface,
        w.incline,
        greatest(ks.kerb_rank, kt.kerb_rank)                            as kerb_rank
    from segments as s
    join ways as w using (way_id)
    left join kerbs as ks on ks.node_id = s.source
    left join kerbs as kt on kt.node_id = s.target

),

costed as (

    select
        *,
        ST_Length(geom)                                                 as length_m,
        case surface
            {% for name, penalty in c.surface_penalty.items() -%}
            when '{{ name }}' then {{ penalty }}
            {% endfor -%}
            else 0
        end                                                             as surface_penalty,
        case kerb_rank when 3 then 'raised' when 2 then 'unknown' when 1 then 'lowered'
                       when 0 then 'flush' end                          as kerb
    from edges

)

select
    row_number() over (order by osm_way_id, from_seq)                  as edge_id,
    source,
    target,
    osm_way_id,
    highway,
    has_steps,
    step_count,
    kerb,
    surface,
    incline,
    length_m,
    length_m
        * (1 + surface_penalty)
        * case when has_steps then {{ c.steps_multiplier }} else 1 end
        + case kerb when 'raised' then {{ c.kerb_raised_m }}
                    when 'unknown' then {{ c.kerb_unknown_m }} else 0 end
                                                                        as stroller_cost,
    geom
from costed
