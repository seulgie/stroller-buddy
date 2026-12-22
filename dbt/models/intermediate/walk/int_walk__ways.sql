-- Ways a stroller may use. Every routing rule decided in milestone 1 (notebook 04)
-- lives here, in one place:
--   * streets whose sidewalks are mapped as separate ways are dropped (82% of the 19e
--     length is separate sidewalks: keeping the street too would count the walk twice);
--   * foot=no / private and access=no without an explicit foot permission are dropped;
--   * cycleways only with foot=yes|designated|permissive.

{% set footways = "('footway', 'pedestrian', 'path', 'steps', 'corridor', 'elevator')" %}
{% set foot_ok = "('yes', 'designated', 'permissive')" %}

select *
from {{ ref('stg_osm__ways') }}
where highway in (
        'footway', 'pedestrian', 'path', 'steps', 'corridor', 'elevator', 'living_street',
        'residential', 'service', 'unclassified', 'track', 'cycleway',
        'tertiary', 'tertiary_link', 'secondary', 'secondary_link',
        'primary', 'primary_link', 'trunk', 'trunk_link'
    )
  and not (has_separate_sidewalk and highway not in {{ footways }})
  and coalesce(foot, '') not in ('no', 'private')
  and not (coalesce(access, '') in ('no', 'private') and coalesce(foot, '') not in {{ foot_ok }})
  and not (highway = 'cycleway' and coalesce(foot, '') not in {{ foot_ok }})
