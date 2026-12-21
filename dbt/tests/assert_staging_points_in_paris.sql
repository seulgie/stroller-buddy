-- Runtime invariant: staged Paris points lie in Paris (+ margin). A point in the sea off
-- Africa means swapped lon/lat or a wrong CRS upstream; fail the build instead of mapping it.
select toilet_id, ST_AsText(geom) as geom
from {{ ref('stg_paris__toilets') }}
where not ST_Within(geom, ST_MakeEnvelope(2.20, 48.80, 2.50, 48.93, 4326))
