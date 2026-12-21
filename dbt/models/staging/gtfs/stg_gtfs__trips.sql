with source as (

    select * from {{ source('raw', 'gtfs_trips') }}

)

select
    trip_id,
    route_id,
    service_id
from source
