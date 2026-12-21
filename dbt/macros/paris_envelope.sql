{#
  The area the MVP covers: Paris + a ~1 km buffer, the same box as the OSM import
  (load/osm.py PARIS_BBOX) with a little margin. Used by staging filters and tests.
#}
{% macro paris_envelope() -%}
    ST_MakeEnvelope(2.20, 48.80, 2.50, 48.93, 4326)
{%- endmacro %}
