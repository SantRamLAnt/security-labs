-- Work-order and GIS reconciliation checks (synthetic utility data).
-- Tested on SQLite by run_checks.py. On SQL Server, replace julianday(b) - julianday(a)
-- with DATEDIFF(day, a, b); everything else is standard SQL (CTEs, CASE, window functions).

-- name: wo_closed_without_gis_edit  (FR-1)
-- A closed work order that installs, replaces or retires an asset must have a GIS edit tagged with its number.
SELECT w.wo_id, w.asset_id, w.wo_type, w.closed_date
FROM work_orders w
LEFT JOIN asset_edits e ON e.wo_id = w.wo_id
WHERE w.status = 'closed'
  AND w.wo_type IN ('install', 'replace', 'retire')
  AND e.wo_id IS NULL
ORDER BY w.closed_date;

-- name: gis_edit_late  (FR-2)
-- The GIS edit must land within 10 days of the work order closing.
SELECT w.wo_id, w.closed_date, e.edit_date,
       CAST(julianday(e.edit_date) - julianday(w.closed_date) AS INTEGER) AS days_late
FROM work_orders w
JOIN asset_edits e ON e.wo_id = w.wo_id
WHERE julianday(e.edit_date) - julianday(w.closed_date) > 10
ORDER BY days_late DESC;

-- name: retired_without_retire_wo  (FR-3)
-- A retired asset must trace back to a closed retire or replace work order.
SELECT a.asset_id, a.asset_type, a.status
FROM assets a
WHERE a.status = 'retired'
  AND NOT EXISTS (SELECT 1 FROM work_orders w
                  WHERE w.asset_id = a.asset_id AND w.status = 'closed'
                    AND w.wo_type IN ('retire', 'replace'));

-- name: wo_unknown_asset  (FR-4)
-- Every work order must point at an asset that exists in GIS.
SELECT w.wo_id, w.asset_id
FROM work_orders w
LEFT JOIN assets a ON a.asset_id = w.asset_id
WHERE a.asset_id IS NULL;

-- name: service_material_report  (FR-5)
-- Service line inventory by material, with each material's share of the total.
WITH counts AS (
  SELECT material, COUNT(*) AS n
  FROM assets
  WHERE asset_type = 'service' AND status = 'active'
  GROUP BY material)
SELECT material, n,
       ROUND(100.0 * n / SUM(n) OVER (), 1) AS pct
FROM counts
ORDER BY n DESC;
