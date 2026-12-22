-- OSM ways cut into graph edges at every node shared by two walkable ways (and at the
-- way's ends). Source and target are OSM node ids, so no extra topology step is needed:
-- two edges meet exactly where they share a node.
--
-- Relies on the loader invariant tested in milestone 2: nodes[i] is the i-th point of
-- geom, for every way.

with points as (

    select
        w.way_id,
        p.seq::int                                   as seq,
        p.node_id,
        ST_PointN(w.geom, p.seq::int)                as pt,
        cardinality(w.nodes)                         as n_points
    from {{ ref('int_walk__ways') }} as w
    cross join lateral unnest(w.nodes) with ordinality as p(node_id, seq)

),

usage as (

    select node_id, count(distinct way_id) as ways
    from points
    group by node_id

),

marked as (

    select
        points.*,
        usage.ways > 1 or seq = 1 or seq = n_points as is_split
    from points
    join usage using (node_id)

),

numbered as (

    -- segment number = how many cut points we have passed (running count)
    select
        marked.*,
        sum(case when is_split then 1 else 0 end) over (
            partition by way_id order by seq
        )                                            as seg
    from marked

),

segment_points as (

    -- a cut point closes the previous segment and opens the next one, so it belongs
    -- to both: one pass over the points, no point x cut join
    select way_id, seg, seq, node_id, pt from numbered
    union all
    select way_id, seg - 1, seq, node_id, pt from numbered where is_split and seg > 1

),

segments as (

    select
        way_id,
        seg,
        min(seq)                                     as from_seq,
        (array_agg(node_id order by seq))[1]         as source,
        (array_agg(node_id order by seq desc))[1]    as target,
        count(*)                                     as n_points,
        ST_MakeLine(array_agg(pt order by seq))      as geom
    from segment_points
    group by way_id, seg

)

select
    way_id,
    source,
    target,
    from_seq,
    geom::geometry(LineString, 4326) as geom
from segments
where n_points >= 2           -- the way's last point opens an empty segment
  and source <> target        -- a closed ring with no other junction is not a path
