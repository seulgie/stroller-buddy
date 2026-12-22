-- Runtime invariant: at least 90% of the vertices sit in the largest connected piece of
-- the graph. Profiling measured 96.7% in the 19e; a big drop means a filter in
-- int_walk__ways cut the network apart (or the OSM import is broken), and routes would
-- start failing for whole neighbourhoods.

with components as (

    select *
    from pgr_connectedComponents(
        'select edge_id as id, source, target, length_m as cost, length_m as reverse_cost
         from {{ ref("walk_edges") }}'
    )

),

sizes as (

    select component, count(*) as vertices from components group by component

)

select max(vertices)::float / sum(vertices) as largest_share
from sizes
having max(vertices)::float / sum(vertices) < 0.90
