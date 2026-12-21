{#
  Use the schema names as written (staging, marts) instead of dbt's default
  "<target schema>_<custom schema>" (staging_marts). The API reads marts.places,
  not staging_marts.places.

  The marts schema can be redirected with the var marts_schema: the release command
  builds into marts__build, tests it there, then swaps it in for marts in one
  transaction (stroller_buddy.transform release).
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- elif custom_schema_name | trim == 'marts' -%}
        {{ var('marts_schema', 'marts') }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
