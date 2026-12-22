-- Where synthetic parents live: babies under 2 per arrondissement (INSEE census 2023),
-- with the arrondissement's shape. stroller_buddy.synthetic reads this table.
--
-- Why arrondissements and not IRIS: INSEE gives counts per IRIS (992 in Paris) but we
-- do not load IRIS shapes. 20 areas is coarse, yet enough for a demo whose homes are
-- only kept as H3 cells (~0.7 km²) anyway.

with babies as (

    select commune_code, sum(babies_under_2) as babies_under_2, count(*) as iris_count
    from {{ ref('stg_insee__iris_babies') }}
    group by commune_code

)

select
    a.commune_code,
    a.name,
    b.babies_under_2,
    b.iris_count,
    a.geom
from {{ ref('stg_paris__arrondissements') }} as a
join babies as b using (commune_code)
