import json
import duckdb
import pandas as pd

con = duckdb.connect("zippto.duckdb")

with open("data/raw/cost_sheet.json", "r", encoding="utf-8") as f:
    cost_sheet = json.load(f)

gm_goods = float(cost_sheet["gross_margin_on_goods"])
pkg_cost = float(cost_sheet["packaging_cost_per_order"])
night_store_cost = float(cost_sheet["night_store_cost_per_store_per_night_inr"])

# --- M1: Cleaning & Audit ---
raw_cnt = con.execute("SELECT COUNT(*) FROM raw_orders").fetchone()[0]
utc_cnt = con.execute("SELECT COUNT(*) FROM raw_orders WHERE created_at LIKE '%Z'").fetchone()[0]
test_cnt = con.execute("SELECT COUNT(*) FROM raw_orders WHERE LOWER(TRIM(is_test)) = 'true'").fetchone()[0]
refund_rows_cnt = con.execute("SELECT COUNT(*) FROM raw_orders WHERE status = 'REFUNDED'").fetchone()[0]

# Exact duplicate order_id rows (keep first by ctid/row order)
con.execute("""
    CREATE OR REPLACE TABLE dedup_orders AS
    SELECT * EXCLUDE (rn)
    FROM (
        SELECT *,
               ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY created_at, status) AS rn
        FROM raw_orders
    )
    WHERE rn = 1
""")
dedup_cnt = con.execute("SELECT COUNT(*) FROM dedup_orders").fetchone()[0]
dup_removed = raw_cnt - dedup_cnt

# Standardize city, parse timestamp to IST, exclude test orders
con.execute("""
    CREATE OR REPLACE TABLE orders_std AS
    SELECT
        order_id,
        customer_id,
        store_id,
        rider_id,
        CASE LOWER(TRIM(city))
            WHEN 'bengaluru' THEN 'Bengaluru'
            WHEN 'bangalore' THEN 'Bengaluru'
            WHEN 'blr' THEN 'Bengaluru'
            WHEN 'mumbai' THEN 'Mumbai'
            WHEN 'bombay' THEN 'Mumbai'
            WHEN 'gurugram' THEN 'Gurugram'
            WHEN 'gurgaon' THEN 'Gurugram'
            WHEN 'hyderabad' THEN 'Hyderabad'
            WHEN 'hyd' THEN 'Hyderabad'
            ELSE TRIM(city)
        END AS city_clean,
        source_system,
        CASE WHEN created_at LIKE '%Z' THEN TRUE ELSE FALSE END AS is_utc_raw,
        CASE
            WHEN created_at LIKE '%Z'
                THEN CAST(created_at AS TIMESTAMPTZ) AT TIME ZONE 'Asia/Kolkata'
            ELSE CAST(created_at AS TIMESTAMP)
        END AS created_at_ist,
        status,
        CAST(gmv AS DOUBLE) AS gmv,
        CAST(discount AS DOUBLE) AS discount,
        CAST(delivery_fee AS DOUBLE) AS delivery_fee,
        promo_code,
        CAST(promised_minutes AS DOUBLE) AS promised_minutes,
        CAST(delivered_minutes AS DOUBLE) AS delivered_minutes,
        LOWER(TRIM(is_test)) AS is_test
    FROM dedup_orders
    WHERE LOWER(TRIM(is_test)) <> 'true'
""")

non_test_cnt = con.execute("SELECT COUNT(*) FROM orders_std").fetchone()[0]

# Delivered orders (all 16 weeks)
con.execute("""
    CREATE OR REPLACE TABLE clean_delivered_orders AS
    SELECT
        *,
        EXTRACT(HOUR FROM created_at_ist) AS hour_ist,
        CASE WHEN EXTRACT(HOUR FROM created_at_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS hour_band,
        CAST(created_at_ist AS DATE) AS order_date_ist,
        CASE WHEN created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' THEN TRUE ELSE FALSE END AS since_launch,
        CAST(FLOOR(DATE_DIFF('day', TIMESTAMP '2026-08-03 00:00:00', created_at_ist) / 7) + 1 AS INT) AS week_num
    FROM orders_std
    WHERE status = 'DELIVERED'
""")
delivered_all_cnt = con.execute("SELECT COUNT(*) FROM clean_delivered_orders").fetchone()[0]

# Refund rows linked by order_id (non-test, deduped)
con.execute("""
    CREATE OR REPLACE TABLE clean_refunds AS
    SELECT
        order_id,
        customer_id,
        store_id,
        city_clean,
        CASE WHEN created_at LIKE '%Z' THEN CAST(created_at AS TIMESTAMPTZ) AT TIME ZONE 'Asia/Kolkata' ELSE CAST(created_at AS TIMESTAMP) END AS created_at_ist,
        CAST(gmv AS DOUBLE) AS refund_gmv
    FROM dedup_orders o
    JOIN (SELECT DISTINCT order_id,
                 CASE LOWER(TRIM(city))
                     WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
                     WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
                     WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
                     WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad'
                     ELSE TRIM(city)
                 END AS city_clean
          FROM dedup_orders) c USING (order_id)
    WHERE LOWER(TRIM(o.is_test)) <> 'true' AND o.status = 'REFUNDED'
""")

audit_df = pd.DataFrame([
    {"step": "Raw orders", "rows": raw_cnt, "delta": 0, "notes": "Source table"},
    {"step": "Remove duplicate order_id", "rows": dedup_cnt, "delta": -dup_removed, "notes": f"{dup_removed} duplicates removed"},
    {"step": "Remove test orders", "rows": non_test_cnt, "delta": non_test_cnt - dedup_cnt, "notes": f"{test_cnt} raw test rows"},
    {"step": "Delivered orders (all 16w)", "rows": delivered_all_cnt, "delta": delivered_all_cnt - non_test_cnt, "notes": "Excludes REFUNDED & CANCELLED"},
    {"step": "Raw UTC rows (legacy_pos)", "rows": utc_cnt, "delta": 0, "notes": "Converted to IST (+05:30)"},
    {"step": "Raw refund rows", "rows": refund_rows_cnt, "delta": 0, "notes": "Kept for Net GMV & refund rate"},
])
print("=== M1 AUDIT ===")
print(audit_df.to_string(index=False))
audit_df.to_csv("exports/m1_audit.csv", index=False)

# --- M2: Unit Economics (Night store-nights spine including zero-order nights) ---
con.execute("""
    CREATE OR REPLACE TABLE clean_stores AS
    SELECT
        store_id,
        CASE LOWER(TRIM(city))
            WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
            WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
            WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
            WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad'
            ELSE TRIM(city)
        END AS city_clean,
        LOWER(TRIM(night_enabled)) = 'true' AS night_enabled
    FROM raw_stores
""")

con.execute("""
    CREATE OR REPLACE TABLE rider_cost_clean AS
    SELECT CAST(hour AS INT) AS hour_ist, CAST(rider_cost_per_order AS DOUBLE) AS rider_cost
    FROM raw_cost_rider_by_hour
""")

# Date spine for launch nights: 2026-09-28 through max delivered date
max_date = con.execute("SELECT CAST(MAX(created_at_ist) AS DATE) FROM clean_delivered_orders").fetchone()[0]
con.execute(f"""
    CREATE OR REPLACE TABLE launch_dates AS
    SELECT CAST(d AS DATE) AS order_date_ist
    FROM generate_series(DATE '2026-09-28', DATE '{max_date}', INTERVAL 1 DAY) AS t(d)
""")

# Store-night fixed cost allocation (all night-enabled stores x launch dates)
con.execute(f"""
    CREATE OR REPLACE TABLE store_night_orders AS
    SELECT
        s.store_id,
        s.city_clean,
        ld.order_date_ist,
        COUNT(o.order_id) AS night_orders
    FROM clean_stores s
    CROSS JOIN launch_dates ld
    LEFT JOIN clean_delivered_orders o
        ON o.store_id = s.store_id
       AND o.order_date_ist = ld.order_date_ist
       AND o.hour_band = 'Night'
    WHERE s.night_enabled = TRUE
    GROUP BY 1, 2, 3
""")

con.execute(f"""
    CREATE OR REPLACE TABLE order_margins AS
    SELECT
        o.*,
        r.rider_cost,
        ({gm_goods} * (o.gmv - o.discount) + o.delivery_fee) AS net_revenue,
        ({gm_goods} * (o.gmv - o.discount) + o.delivery_fee) - r.rider_cost - {pkg_cost} AS var_margin_before_store,
        CASE
            WHEN o.hour_band = 'Night' AND sn.night_orders > 0
                THEN ({gm_goods} * (o.gmv - o.discount) + o.delivery_fee) - r.rider_cost - {pkg_cost} - ({night_store_cost} / sn.night_orders)
            ELSE ({gm_goods} * (o.gmv - o.discount) + o.delivery_fee) - r.rider_cost - {pkg_cost}
        END AS contrib_margin_order_level
    FROM clean_delivered_orders o
    JOIN rider_cost_clean r USING (hour_ist)
    LEFT JOIN store_night_orders sn
        ON o.hour_band = 'Night'
       AND o.store_id = sn.store_id
       AND o.order_date_ist = sn.order_date_ist
""")

# Exact M2 summary including zero-order store-nights
total_store_nights = con.execute("SELECT COUNT(*) FROM store_night_orders").fetchone()[0]
total_night_store_cost = total_store_nights * night_store_cost

m2_band = con.execute(f"""
    WITH base AS (
        SELECT
            hour_band,
            COUNT(*) AS orders,
            SUM(gmv) AS gmv,
            SUM(net_revenue) AS net_rev,
            SUM(rider_cost) AS rider_cost,
            COUNT(*) * {pkg_cost} AS pkg_cost,
            SUM(net_revenue) - SUM(rider_cost) - COUNT(*) * {pkg_cost} AS gross_contrib_before_store
        FROM order_margins
        WHERE since_launch = TRUE
        GROUP BY 1
    )
    SELECT
        hour_band,
        orders,
        ROUND(gmv, 2) AS gmv,
        ROUND(net_rev, 2) AS net_rev,
        ROUND(rider_cost, 2) AS rider_cost,
        ROUND(pkg_cost, 2) AS pkg_cost,
        ROUND(CASE WHEN hour_band = 'Night' THEN {total_night_store_cost} ELSE 0 END, 2) AS night_store_fixed_cost,
        ROUND(gross_contrib_before_store - CASE WHEN hour_band = 'Night' THEN {total_night_store_cost} ELSE 0 END, 2) AS total_contrib_margin,
        ROUND((gross_contrib_before_store - CASE WHEN hour_band = 'Night' THEN {total_night_store_cost} ELSE 0 END) / orders, 2) AS margin_per_order
    FROM base
""").df()
print("\n=== M2 UNIT ECONOMICS (SINCE LAUNCH, INCLUDING ZERO-ORDER STORE-NIGHTS) ===")
print(m2_band.to_string(index=False))
m2_band.to_csv("exports/m2_by_hour_band.csv", index=False)

# --- M3: 12 Questions ---
q1 = delivered_all_cnt
q2 = con.execute("""
    WITH gmv_city AS (
        SELECT city_clean, SUM(gmv) AS gmv FROM clean_delivered_orders WHERE since_launch = TRUE GROUP BY 1
    ),
    ref_city AS (
        SELECT city_clean, SUM(ABS(refund_gmv)) AS ref_gmv FROM clean_refunds WHERE created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' GROUP BY 1
    )
    SELECT g.city_clean, ROUND(g.gmv - COALESCE(r.ref_gmv, 0), 2) AS net_gmv
    FROM gmv_city g LEFT JOIN ref_city r USING (city_clean)
    ORDER BY net_gmv DESC
""").df()

q3 = con.execute("""
    SELECT ROUND(100.0 * SUM(CASE WHEN hour_band = 'Night' THEN 1 ELSE 0 END) / COUNT(*), 2) AS night_share_pct
    FROM clean_delivered_orders WHERE since_launch = TRUE
""").fetchone()[0]

q4 = con.execute("""
    SELECT hour_band, ROUND(AVG(gmv), 2) AS aov
    FROM clean_delivered_orders WHERE since_launch = TRUE GROUP BY 1
""").df()

q5 = con.execute("""
    SELECT hour_band, ROUND(100.0 * AVG(CASE WHEN delivered_minutes <= promised_minutes THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct
    FROM clean_delivered_orders WHERE since_launch = TRUE GROUP BY 1
""").df()

q7_city = con.execute(f"""
    WITH night_orders_city AS (
        SELECT city_clean, COUNT(*) AS orders,
               SUM(net_revenue) - SUM(rider_cost) - COUNT(*) * {pkg_cost} AS var_contrib
        FROM order_margins WHERE since_launch = TRUE AND hour_band = 'Night' GROUP BY 1
    ),
    store_cost_city AS (
        SELECT city_clean, COUNT(*) * {night_store_cost} AS store_fixed
        FROM store_night_orders GROUP BY 1
    )
    SELECT n.city_clean,
           n.orders,
           ROUND((n.var_contrib - s.store_fixed) / n.orders, 2) AS night_margin_per_order
    FROM night_orders_city n JOIN store_cost_city s USING (city_clean)
    ORDER BY night_margin_per_order ASC
""").df()

q8 = con.execute("""
    WITH cust_night AS (
        SELECT customer_id, COUNT(*) AS cnt
        FROM clean_delivered_orders WHERE since_launch = TRUE AND hour_band = 'Night' GROUP BY 1
    )
    SELECT ROUND(100.0 * AVG(CASE WHEN cnt >= 2 THEN 1.0 ELSE 0.0 END), 2) AS night_repeat_pct
    FROM cust_night
""").fetchone()[0]

q9 = con.execute("""
    WITH g AS (
        SELECT hour_band, SUM(gmv) AS gmv FROM clean_delivered_orders WHERE since_launch = TRUE GROUP BY 1
    ),
    r AS (
        SELECT CASE WHEN EXTRACT(HOUR FROM created_at_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS hour_band,
               SUM(ABS(refund_gmv)) AS ref_gmv
        FROM clean_refunds WHERE created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' GROUP BY 1
    )
    SELECT g.hour_band, ROUND(100.0 * COALESCE(r.ref_gmv, 0) / g.gmv, 2) AS refund_rate_pct
    FROM g LEFT JOIN r USING (hour_band)
""").df()

q12 = con.execute("""
    WITH night_u AS (
        SELECT customer_id, COUNT(*) AS night_orders
        FROM clean_delivered_orders WHERE since_launch = TRUE AND hour_band = 'Night' GROUP BY 1
    ),
    grp AS (
        SELECT e.experiment_group,
               COUNT(*) AS assigned_users,
               SUM(COALESCE(n.night_orders, 0)) AS total_night_orders,
               AVG(COALESCE(n.night_orders, 0)) AS orders_per_user
        FROM raw_experiment_assignment e LEFT JOIN night_u n USING (customer_id)
        GROUP BY 1
    )
    SELECT * FROM grp
""").df()

print("\n=== M3 KEY OUTPUTS ===")
print("Q1 Delivered (16w):", q1)
print("Q2 Net GMV by city:\n", q2.to_string(index=False))
print("Q3 Night share %:", q3)
print("Q4 AOV:\n", q4.to_string(index=False))
print("Q5 On-time %:\n", q5.to_string(index=False))
print("Q7 Night margin/order by city:\n", q7_city.to_string(index=False))
print("Q8 Night repeat %:", q8)
print("Q9 Refund rate %:\n", q9.to_string(index=False))
print("Q10 Dupes removed:", dup_removed, "| Q11 Raw UTC rows:", utc_cnt)
print("Q12 Experiment:\n", q12.to_string(index=False))

# Export dashboard-ready tables
con.execute("""
    COPY (
        SELECT
            order_date_ist,
            week_num,
            hour_ist,
            hour_band,
            city_clean AS city,
            since_launch,
            COUNT(*) AS orders,
            ROUND(SUM(gmv), 2) AS gmv,
            ROUND(AVG(gmv), 2) AS aov,
            ROUND(AVG(CASE WHEN delivered_minutes <= promised_minutes THEN 100.0 ELSE 0.0 END), 2) AS on_time_pct,
            ROUND(SUM(contrib_margin_order_level), 2) AS order_level_contrib_margin
        FROM order_margins
        GROUP BY 1, 2, 3, 4, 5, 6
    ) TO 'exports/dashboard_orders_cube.csv' (HEADER, DELIMITER ',')
""")
print("\nExported exports/dashboard_orders_cube.csv")
con.close()
