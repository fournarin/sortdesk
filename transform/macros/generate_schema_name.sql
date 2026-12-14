{#
  dbt's default puts custom schemas under the target schema (mart_staging).
  Here the schema names are fixed, so staging models land in "staging" and
  marts in "mart", which is what the agent's database role can read.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name if custom_schema_name else target.schema }}
{%- endmacro %}
