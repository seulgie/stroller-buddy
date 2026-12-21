{# Values outside [min_value, max_value] (NULL allowed). Catches unit mix-ups, e.g. 0-1 vs 0-100. #}
{% test between(model, column_name, min_value, max_value) %}
select *
from {{ model }}
where {{ column_name }} < {{ min_value }} or {{ column_name }} > {{ max_value }}
{% endtest %}
