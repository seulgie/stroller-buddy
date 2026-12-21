-- The IRIS of an arrondissement must add up to INSEE's own figure for that
-- arrondissement (within 1%: INSEE rounds the estimates). A gap means a filter on the
-- long table is wrong, e.g. a dimension not pinned to its total.

with iris as (

    select commune_code, sum(babies_under_2) as from_iris
    from {{ ref('stg_insee__iris_babies') }}
    group by commune_code

),

communes as (

    select geo as commune_code, obs_value as from_commune
    from {{ source('raw', 'insee_iris_pop') }}
    where geo_object = 'COM' and geo like '751%' and age = 'Y_LT2'
      and sex = '_T' and immi = '_T' and nationality_type = '_T' and har = '_T'
      and rp_measure = 'POP'

)

select communes.commune_code, from_commune, from_iris
from communes
left join iris using (commune_code)
where from_iris is null
   or abs(from_iris - from_commune) > 0.01 * from_commune
