{#
  OSM free-text tags -> a small closed set. Anything not listed becomes NULL (unknown):
  mappers write 'yes', 'Yes', 'designated', 'oui'... and a typo must never read as "no".
#}

{% macro osm_wheelchair(expr) -%}
    case lower(trim({{ expr }}))
        when 'yes' then 'yes'
        when 'designated' then 'yes'
        when 'limited' then 'limited'
        when 'no' then 'no'
    end
{%- endmacro %}

{% macro osm_bool(expr) -%}
    case lower(trim({{ expr }}))
        when 'yes' then true
        when 'true' then true
        when '1' then true
        when 'no' then false
        when 'false' then false
        when '0' then false
    end
{%- endmacro %}

{#
  Kerb height at a crossing, from the stroller's point of view:
  flush (kerb=flush / kerb=no: no step), lowered (lowered / rolled), raised.
  barrier=kerb without kerb=* -> 'unknown'.
#}
{% macro osm_kerb(kerb_expr, barrier_expr) -%}
    case
        when lower(trim({{ kerb_expr }})) in ('flush', 'no') then 'flush'
        when lower(trim({{ kerb_expr }})) in ('lowered', 'rolled') then 'lowered'
        when lower(trim({{ kerb_expr }})) in ('raised', 'regular') then 'raised'
        when {{ kerb_expr }} is not null or {{ barrier_expr }} = 'kerb' then 'unknown'
    end
{%- endmacro %}
