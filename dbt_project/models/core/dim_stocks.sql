{{ config(materialized='table', schema='core') }}

SELECT
    symbol,
    company_name,
    sector,
    industry,
    CASE 
        WHEN symbol LIKE '%-USD' THEN 'Crypto'
        ELSE 'Equity'
    END AS asset_class,
    dbt_valid_from,
    dbt_valid_to,
    (dbt_valid_to IS NULL) AS is_current
FROM {{ ref('snp_stock_metadata') }}
