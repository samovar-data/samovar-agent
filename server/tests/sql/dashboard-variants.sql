-- case: device
SELECT device FROM mart.yandex_metrika_logs_api__traffic_daily WHERE dt BETWEEN {from} AND {to}
-- case: n
SELECT 1 AS n
-- case: reads dataset
SELECT dt FROM ds_traffic
-- case: filter placeholder in a comment
SELECT dt, sum(visits) AS visits FROM ds_traffic WHERE {device:device} GROUP BY dt -- {device:device} limits
-- case: placeholder in options
SELECT '{a:b}' AS value
-- case: placeholder in a dataset comment
SELECT dt, device, visits FROM mart.yandex_metrika_logs_api__traffic_daily WHERE dt BETWEEN {from} AND {to} -- {x:y}
-- case: semicolon
SELECT dt, device, visits FROM mart.yandex_metrika_logs_api__traffic_daily WHERE dt BETWEEN {from} AND {to};
-- case: semicolon before a comment
SELECT dt, device, visits FROM mart.yandex_metrika_logs_api__traffic_daily WHERE dt BETWEEN {from} AND {to}; -- the end
