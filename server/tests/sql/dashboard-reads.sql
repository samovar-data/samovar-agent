-- case: yes ds_a
SELECT * FROM ds_a
-- case: no ds_a (a longer name)
SELECT * FROM ds_ab
-- case: no ds_a (text)
SELECT 'ds_a' FROM t
-- case: no ds_a (a column of another table)
SELECT * FROM x.ds_a
