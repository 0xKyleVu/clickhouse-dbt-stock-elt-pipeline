{% snapshot snp_stock_metadata %}

{{
    config(
        target_schema='snapshots',
        unique_key='symbol',
        strategy='timestamp',
        updated_at='updated_at',
    )
}}

select
    symbol,
    company_name,
    sector,
    industry,
    updated_at
from raw.stock_metadata

{% endsnapshot %}
