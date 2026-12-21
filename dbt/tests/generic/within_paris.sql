{#
  Runtime invariant for every staged geometry: it lies in Paris + the OSM buffer.
  A point off the coast of Africa means swapped lon/lat or a wrong CRS upstream:
  fail the build instead of putting it on the map.
#}
{% test within_paris(model, column_name) %}
select *
from {{ model }}
where {{ column_name }} is not null
  and not ST_Within({{ column_name }}, ST_MakeEnvelope(2.20, 48.80, 2.50, 48.93, 4326))
{% endtest %}
