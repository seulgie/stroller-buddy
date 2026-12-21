{# GTFS route_type -> a readable mode (basic GTFS types used by IDFM). #}
{% macro gtfs_mode(route_type) -%}
    case {{ route_type }}
        when 0 then 'tram'
        when 1 then 'metro'
        when 2 then 'rail'
        when 3 then 'bus'
        when 7 then 'funicular'
        else 'other'
    end
{%- endmacro %}
