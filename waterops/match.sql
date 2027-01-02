-- Match each pressure logger to the GIS hydrant it sits on, using the lookup table,
-- and say why when the match can't be trusted. The order of the WHENs matters:
-- a sensor gets the first problem that applies.
CREATE TABLE sensor_match AS
SELECT s.sensor_tag,
       s.district                                   AS sensor_district,
       l.asset_id,
       a.district                                   AS asset_district,
       CAST(ROUND(SQRT((s.x_ft - a.x_ft) * (s.x_ft - a.x_ft)
                     + (s.y_ft - a.y_ft) * (s.y_ft - a.y_ft))) AS INTEGER) AS distance_ft,
       CASE WHEN l.asset_id IS NULL    THEN 'No lookup row'
            WHEN a.asset_id IS NULL    THEN 'Asset not in GIS'
            WHEN a.status <> 'active'  THEN 'Asset retired'
            WHEN (s.x_ft - a.x_ft) * (s.x_ft - a.x_ft)
               + (s.y_ft - a.y_ft) * (s.y_ft - a.y_ft) > 100 * 100 THEN 'Over 100 ft away'
            ELSE 'Matched' END                      AS match_status
FROM sensors s
LEFT JOIN sensor_asset_lookup l ON l.sensor_tag = s.sensor_tag
LEFT JOIN gis_assets a          ON a.asset_id   = l.asset_id;

-- A logger that reports the same value 24 or more hours in a row is stuck.
CREATE TABLE stuck AS
WITH numbered AS (
  SELECT sensor_tag, reading_time, value,
         ROW_NUMBER() OVER (PARTITION BY sensor_tag        ORDER BY reading_time)
       - ROW_NUMBER() OVER (PARTITION BY sensor_tag, value ORDER BY reading_time) AS run
  FROM sensor_readings),
runs AS (
  SELECT sensor_tag, value, run, COUNT(*) AS hours
  FROM numbered GROUP BY sensor_tag, value, run HAVING COUNT(*) >= 24)
SELECT n.sensor_tag, n.reading_time
FROM numbered n JOIN runs r USING (sensor_tag, value, run);

-- Every reading in psi, with a flag for stuck values.
CREATE TABLE pressure AS
SELECT r.sensor_tag, r.reading_time,
       ROUND(CASE s.unit WHEN 'kPa' THEN r.value * 0.1450377 ELSE r.value END, 1) AS pressure_psi,
       CASE WHEN k.sensor_tag IS NULL THEN 'ok' ELSE 'stuck' END                  AS reading_flag
FROM sensor_readings r
JOIN sensors s USING (sensor_tag)
LEFT JOIN stuck k ON k.sensor_tag = r.sensor_tag AND k.reading_time = r.reading_time;
