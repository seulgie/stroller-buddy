{#
  Use the schema names as written (staging, marts) instead of dbt's default
  "<target schema>_<custom schema>" (staging_marts). The API reads marts.places,
  not staging_marts.places.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}{{ target.schema }}{%- else -%}{{ custom_schema_name | trim }}{%- endif -%}
{%- endmacro %}
