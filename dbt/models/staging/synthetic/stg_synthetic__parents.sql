-- Synthetic parents (stroller_buddy.synthetic). The home is an H3 cell only (res 8);
-- its centre is the one point we have, used for distances between parents.

select
    parent_id::int                                          as parent_id,
    commune_code,
    home_h3,
    baby_age_months::int                                    as baby_age_months,
    array(select jsonb_array_elements_text(languages))      as languages,
    ST_SetSRID(ST_MakePoint(cell_lon, cell_lat), 4326)::geometry(Point, 4326) as home_cell_center
from {{ source('raw', 'synthetic_parents') }}
