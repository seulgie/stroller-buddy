-- "I'd like to walk on <day>, <slot>, at most <max_walk_m> from home, to a <wants>."
-- starts_at is a Paris wall-clock time made into a timestamptz, to join the hourly weather.

select
    intent_id::int                                          as intent_id,
    parent_id::int                                          as parent_id,
    day::date                                               as day,
    slot,
    start_hour::int                                         as start_hour,
    (day::date + make_time(start_hour::int, 0, 0)) at time zone 'Europe/Paris' as starts_at,
    max_walk_m::int                                         as max_walk_m,
    array(select jsonb_array_elements_text(wants))          as wants
from {{ source('raw', 'synthetic_walk_intents') }}
