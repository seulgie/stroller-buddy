{#
  French yes/no text -> boolean. Anything else (empty, 'Inconnu', typo) -> NULL = unknown,
  never false: "we don't know" must not read as "no".
#}
{% macro oui_non(column) -%}
    case lower(trim({{ column }}::text))
        when 'oui' then true
        when 'non' then false
    end
{%- endmacro %}
