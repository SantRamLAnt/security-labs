-- One rule per block. The header says: id | dimension | table | target % | rule in words.
-- "checked" counts the records the rule applies to. The query returns the ones that fail.

-- rule: Q01 | Completeness | gis_assets | 95 | Every water main has a known material
-- checked: SELECT COUNT(*) FROM gis_assets WHERE asset_type = 'main'
SELECT asset_id FROM gis_assets WHERE asset_type = 'main' AND material = 'unknown';

-- rule: Q02 | Completeness | gis_assets | 95 | Every asset has an install year
-- checked: SELECT COUNT(*) FROM gis_assets
SELECT asset_id FROM gis_assets WHERE install_year = '';

-- rule: Q03 | Uniqueness | gis_assets | 100 | An asset ID is used once
-- checked: SELECT COUNT(DISTINCT asset_id) FROM gis_assets
SELECT asset_id FROM gis_assets GROUP BY asset_id HAVING COUNT(*) > 1;

-- rule: Q04 | Uniqueness | work_orders | 100 | A work order number is used once
-- checked: SELECT COUNT(DISTINCT wo_id) FROM work_orders
SELECT wo_id FROM work_orders GROUP BY wo_id HAVING COUNT(*) > 1;

-- rule: Q05 | Validity | work_orders | 100 | A work order closes on or after the day it opens
-- checked: SELECT COUNT(*) FROM work_orders
SELECT wo_id FROM work_orders WHERE closed < opened;

-- rule: Q06 | Consistency | work_orders | 99 | Every work order points at an asset that is in GIS
-- checked: SELECT COUNT(*) FROM work_orders
SELECT wo_id FROM work_orders WHERE asset_id NOT IN (SELECT asset_id FROM gis_assets);

-- rule: Q07 | Completeness | sensor_asset_lookup | 100 | Every logger has a row in the lookup table
-- checked: SELECT COUNT(*) FROM sensors
SELECT sensor_tag FROM sensors WHERE sensor_tag NOT IN (SELECT sensor_tag FROM sensor_asset_lookup);

-- rule: Q08 | Consistency | sensor_asset_lookup | 100 | Every lookup row points at an active asset in GIS
-- checked: SELECT COUNT(*) FROM sensor_asset_lookup
SELECT sensor_tag FROM sensor_asset_lookup
WHERE asset_id NOT IN (SELECT asset_id FROM gis_assets WHERE status = 'active');

-- rule: Q09 | Accuracy | sensor_asset_lookup | 100 | A logger is within 100 ft of the hydrant it is matched to
-- checked: SELECT COUNT(*) FROM sensor_match WHERE distance_ft IS NOT NULL
SELECT sensor_tag FROM sensor_match WHERE distance_ft > 100;

-- rule: Q10 | Uniqueness | sensor_asset_lookup | 100 | A hydrant carries one logger
-- checked: SELECT COUNT(DISTINCT asset_id) FROM sensor_asset_lookup
SELECT asset_id FROM sensor_asset_lookup GROUP BY asset_id HAVING COUNT(*) > 1;

-- rule: Q11 | Validity | sensors | 100 | Every logger reports in psi
-- checked: SELECT COUNT(*) FROM sensors
SELECT sensor_tag FROM sensors WHERE unit <> 'psi';

-- rule: Q12 | Completeness | sensor_readings | 100 | Every logger reported all 336 hours
-- checked: SELECT COUNT(*) FROM sensors
SELECT sensor_tag FROM sensor_readings GROUP BY sensor_tag HAVING COUNT(*) < 336;

-- rule: Q13 | Validity | sensor_readings | 100 | No logger repeats one value for 24 hours or more
-- checked: SELECT COUNT(*) FROM sensors
SELECT DISTINCT sensor_tag FROM stuck;
