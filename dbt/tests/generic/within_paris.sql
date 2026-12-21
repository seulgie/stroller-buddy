{#
  Runtime invariant for every staged geometry: it touches Paris + the OSM buffer.
  A point off the coast of Africa means swapped lon/lat or a wrong CRS upstream:
  fail the build instead of putting it on the map. Intersects, not within: a park
  crossing the edge of the area is real data, not a bug.
#}
{% test within_paris(model, column_name) %}
select *
from {{ model }}
where {{ column_name }} is not null
  and not ST_Intersects({{ column_name }}, {{ paris_envelope() }})
{% endtest %}
