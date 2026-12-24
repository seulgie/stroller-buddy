-- Who could walk together, and where. One row per pair of walk intents (milestone 6).
--
-- Hard filters (a pair that fails one is not a match at all):
--   same day and slot, start times <= 1 h apart, babies <= 4 months apart,
--   at least one wanted place kind in common, homes close enough that a place
--   within both walking limits can exist, and such a place does exist.
-- Then one meeting place per pair: the best stroller_score among places of a shared kind
-- within both walking limits. If rain is likely at that hour, an indoor place instead.
--
-- Distances are straight lines between H3 cell centres and places: homes are cells
-- (~460 m edge), so a few hundred metres of error is built in. Walking routes per pair
-- would cost ~1 s each (milestone 4 routing): the API computes them for the chosen match.
--
-- Unknown never reads as "no": no forecast for that hour -> weather_known = false and
-- the outdoor plan is kept. Places rank by rank_score (marts.places): a high score built
-- on little evidence does not beat a solid one.

{% set m = var('match') %}

with intents as (

    select
        i.intent_id, i.parent_id, i.day, i.slot, i.start_hour, i.starts_at,
        i.max_walk_m, i.wants,
        p.baby_age_months, p.languages,
        ST_Transform(p.home_cell_center, 2154) as home
    from {{ ref('stg_synthetic__walk_intents') }} as i
    join {{ ref('stg_synthetic__parents') }} as p using (parent_id)

),

pairs as (

    select
        a.intent_id                                        as intent_a,
        b.intent_id                                        as intent_b,
        a.parent_id                                        as parent_a,
        b.parent_id                                        as parent_b,
        a.day,
        a.slot,
        greatest(a.starts_at, b.starts_at)                 as meet_at,
        ST_Distance(a.home, b.home)                        as home_distance_m,
        abs(a.baby_age_months - b.baby_age_months)         as age_gap_months,
        array(select unnest(a.wants) intersect select unnest(b.wants) order by 1)
                                                           as shared_wants,
        array(
            select unnest(a.languages) intersect select unnest(b.languages)
            except select 'fr' order by 1
        )                                                  as shared_other_languages,
        a.home as home_a, b.home as home_b,
        a.max_walk_m as max_walk_a, b.max_walk_m as max_walk_b
    from intents as a
    join intents as b
      on  a.day = b.day
      and a.slot = b.slot
      and a.intent_id < b.intent_id
      and a.parent_id <> b.parent_id
      and abs(a.start_hour - b.start_hour) <= {{ m.max_start_gap_hours }}
      and abs(a.baby_age_months - b.baby_age_months) <= {{ m.max_age_gap_months }}
      and a.wants && b.wants
      and ST_DWithin(a.home, b.home, a.max_walk_m + b.max_walk_m)

),

with_weather as (

    select
        pairs.*,
        w.precip_prob_pct                                  as rain_prob_pct,
        w.precip_prob_pct is not null                      as weather_known,
        coalesce(w.precip_prob_pct >= {{ m.rain_prob_pct }}, false) as rain_switch
    from pairs
    left join {{ ref('stg_weather__hourly') }} as w
      on w.ts = date_trunc('hour', pairs.meet_at)

),

matched as (

    select
        ww.*,
        pl.place_id, pl.name as place_name, pl.category as place_category,
        pl.stroller_score as place_stroller_score, pl.rank_score as place_rank_score,
        pl.walk_a_m, pl.walk_b_m
    from with_weather as ww
    cross join lateral (
        select
            p.place_id, p.name, p.category, p.stroller_score, p.rank_score,
            ST_Distance(p.g, ww.home_a) as walk_a_m,
            ST_Distance(p.g, ww.home_b) as walk_b_m
        from {{ ref('int_matching__places') }} as p
        where (case when ww.rain_switch then p.is_indoor else p.category = any(ww.shared_wants) end)
          and ST_DWithin(p.g, ww.home_a, ww.max_walk_a)
          and ST_DWithin(p.g, ww.home_b, ww.max_walk_b)
        order by p.rank_score desc,
                 ST_Distance(p.g, ww.home_a) + ST_Distance(p.g, ww.home_b),
                 p.place_id
        limit 1
    ) as pl

)

select
    row_number() over (order by day, slot, intent_a, intent_b)::int as match_id,
    intent_a, intent_b, parent_a, parent_b,
    day, slot, meet_at,
    round(home_distance_m)::int                            as home_distance_m,
    age_gap_months,
    shared_wants,
    shared_other_languages,
    rain_prob_pct,
    weather_known,
    rain_switch,
    place_id, place_name, place_category, place_stroller_score, place_rank_score,
    round(walk_a_m)::int                                   as walk_a_m,
    round(walk_b_m)::int                                   as walk_b_m,
    -- 0..100, for ranking an intent's matches. Hard filters already passed.
    round(
          40 * (1 - age_gap_months / ({{ m.max_age_gap_months }} + 1.0))
        + 30 * (1 - (walk_a_m + walk_b_m) / (max_walk_a + max_walk_b))
        + 20 * place_rank_score / 100.0
        + 10 * (cardinality(shared_other_languages) > 0)::int
    )::smallint                                            as match_score,
    now()                                                  as built_at
from matched
