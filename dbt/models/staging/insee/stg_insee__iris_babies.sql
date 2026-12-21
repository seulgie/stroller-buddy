-- Babies under 2 per IRIS in Paris (INSEE census 2023), the weights for placing
-- synthetic parents (milestone 5).
--
-- The source is long format: one row per (area, age band, sex, immigration, ...).
-- Every dimension we do not split by must be pinned to its total '_T', or the same
-- babies are counted several times (once per sex, once per nationality type...).

with source as (

    select * from {{ source('raw', 'insee_iris_pop') }}

)

select
    geo                         as iris_code,
    left(geo, 5)                as commune_code,  -- 75101..75120 = arrondissements
    nullif(trim(lab_iris), '')  as iris_label,
    nullif(trim(typ_iris), '')  as iris_type,     -- H housing, A activity, D other
    time_period::date           as census_date,
    obs_value                   as babies_under_2
from source
where geo_object = 'IRIS'
  and geo like '751%'           -- Paris
  and age = 'Y_LT2'
  and sex = '_T'
  and immi = '_T'
  and nationality_type = '_T'
  and har = '_T'
  and rp_measure = 'POP'
