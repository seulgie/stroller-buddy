with source as (

    select * from {{ source('raw', 'gtfs_routes') }}

)

select
    route_id,
    nullif(trim(route_short_name), '')        as route_short_name,
    route_type::smallint                      as route_type,
    {{ gtfs_mode('route_type::smallint') }}   as mode
from source
