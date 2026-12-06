-- case: detail layer without day bounds
SELECT count(*) AS visits FROM dds.yandex_metrika_logs_api__visits
-- case: unknown column
SELECT nope FROM mart.yandex_metrika_logs_api__traffic_daily WHERE dt BETWEEN {from} AND {to}
-- case: not a select
DELETE FROM mart.yandex_metrika_logs_api__traffic_daily
