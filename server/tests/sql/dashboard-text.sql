-- case: placeholders only in code
SELECT '{a:b}' AS s, x FROM t WHERE {stage:l.status_id} AND {from} -- {c:d}
