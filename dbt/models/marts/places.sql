-- Places on the map with their stroller_score (0-100), its confidence and its reasons.
--
-- score = weighted mean of the features whose value is KNOWN, then confidence =
-- known weight / total weight. An unknown feature is left out, never counted as 0:
-- 65% of Paris cafés have no wheelchair tag (milestone 1), and "not mapped" must not
-- read as "has steps". Low confidence is shown on the map instead (paler marker).
--
-- Feature values (0..1):
--   entry    yes 1, limited 0.5, no 0, unknown -> left out
--   steps    1 - steps_within_50m / 4, floor 0 (always known)
--   station  1 within 200 m, 0 from 1000 m, linear between; no station -> left out
--   changing yes 1, no 0, unknown -> left out

{% set w = var('score_weights') %}

with features as (

    select * from {{ ref('int_places__features') }}

),

valued as (

    select
        *,
        case entry_label when 'yes' then 1.0 when 'limited' then 0.5 when 'no' then 0.0 end
                                                                       as v_entry,
        greatest(0.0, 1.0 - steps_within_50m / 4.0)                    as v_steps,
        case when nearest_step_free_station_m is not null
             then least(1.0, greatest(0.0, (1000 - nearest_step_free_station_m) / 800.0))
        end                                                            as v_station,
        case changing_table when true then 1.0 when false then 0.0 end as v_changing
    from features

),

weighted as (

    select
        *,
        ( case when v_entry is not null then {{ w.entry }} else 0 end
        + {{ w.steps }}
        + case when v_station is not null then {{ w.station }} else 0 end
        + case when v_changing is not null then {{ w.changing }} else 0 end
        )                                                              as known_weight,
        ( coalesce({{ w.entry }} * v_entry, 0)
        + {{ w.steps }} * v_steps
        + coalesce({{ w.station }} * v_station, 0)
        + coalesce({{ w.changing }} * v_changing, 0)
        )                                                              as weighted_sum
    from valued

)

select
    place_id,
    name,
    category,
    is_indoor,
    entry_label                                                        as step_free_entry,
    changing_table                                                     as has_changing_table,
    steps_within_50m,
    round(nearest_step_free_station_m)::int                            as nearest_step_free_station_m,
    round(100 * weighted_sum / known_weight)::smallint                 as stroller_score,
    round(known_weight / {{ w.entry + w.steps + w.station + w.changing }}.0, 2)
                                                                       as score_confidence,
    -- For sorting only: the score pulled toward 50 ("unknown") by how little we know.
    -- 90 known from 45% of the weights ranks 68; 60 fully known ranks 60.
    coalesce(round(50 + (100 * weighted_sum / known_weight - 50)
                   * known_weight / {{ w.entry + w.steps + w.station + w.changing }}.0), 50)::smallint
                                                                       as rank_score,
    jsonb_build_object(
        'step_free_entry', coalesce(entry_label, 'unknown'),
        'steps_within_50m', steps_within_50m,
        'nearest_step_free_station', case when nearest_step_free_station is not null then
            jsonb_build_object(
                'name', nearest_step_free_station,
                'mode', nearest_step_free_mode,
                'distance_m', round(nearest_step_free_station_m)::int
            ) end,
        'changing_table', case changing_table when true then 'yes' when false then 'no' else 'unknown' end,
        'changing_table_source', changing_table_source
    )                                                                  as score_reasons,
    opening_hours,
    source,
    geom,
    area_geom,
    now()                                                              as built_at
from weighted
