{#
  A way's node list and its LineString must describe the same points, in order.
  Milestone 4 splits ways at shared nodes using this alignment; a mismatch would build
  edges with the wrong shape.
#}
{% test nodes_match_points(model, column_name) %}
select *
from {{ model }}
where cardinality({{ column_name }}) <> ST_NPoints(geom)
{% endtest %}
