-- Where do low pressure and repeat work orders overlap?
-- Low pressure:  10% or more of the good readings are under 35 psi.
-- Repeat work:   corrective work orders on an asset that had 2 or more of them in 2026,
--                counted per 100 active assets. 10 or more per 100 is high.
WITH p AS (
  SELECT a.district, COUNT(*) AS readings, 100.0 * AVG(r.pressure_psi < 35) AS pct_under_35,
         MIN(r.pressure_psi) AS min_psi
  FROM pressure r
  JOIN sensor_match m USING (sensor_tag)
  JOIN gis_assets a   USING (asset_id)
  WHERE m.match_status = 'Matched' AND r.reading_flag = 'ok'
  GROUP BY a.district),
rep AS (
  SELECT asset_id, COUNT(*) AS n FROM work_orders
  WHERE work_class = 'corrective' GROUP BY asset_id HAVING COUNT(*) >= 2),
w AS (
  SELECT a.district, SUM(a.status = 'active') AS active_assets,
         COUNT(rep.asset_id) AS repeat_assets, COALESCE(SUM(rep.n), 0) AS repeat_wos
  FROM gis_assets a LEFT JOIN rep USING (asset_id) GROUP BY a.district)
SELECT district, readings, ROUND(pct_under_35, 1) AS pct_under_35, min_psi, active_assets,
       repeat_assets, repeat_wos, ROUND(100.0 * repeat_wos / active_assets, 1) AS repeat_per_100,
       CASE WHEN pct_under_35 >= 10 AND 100.0 * repeat_wos / active_assets >= 10 THEN 'Both'
            WHEN pct_under_35 >= 10 THEN 'Low pressure only'
            WHEN 100.0 * repeat_wos / active_assets >= 10 THEN 'Repeat work only'
            ELSE 'Neither' END AS result
FROM p JOIN w USING (district) ORDER BY pct_under_35 DESC, repeat_per_100 DESC;
