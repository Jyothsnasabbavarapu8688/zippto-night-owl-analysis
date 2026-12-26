import duckdb

con = duckdb.connect("zippto.duckdb")

print("=== 1. RAW PROFILING ===")
print("\nDistinct cities in raw_orders:")
print(con.execute("SELECT city, COUNT(*) AS cnt FROM raw_orders GROUP BY 1 ORDER BY 2 DESC").df().to_string(index=False))

print("\nDistinct source_system in raw_orders:")
print(con.execute("SELECT source_system, COUNT(*) AS cnt FROM raw_orders GROUP BY 1 ORDER BY 2 DESC").df().to_string(index=False))

print("\nDistinct status in raw_orders:")
print(con.execute("SELECT status, COUNT(*) AS cnt FROM raw_orders GROUP BY 1 ORDER BY 2 DESC").df().to_string(index=False))

print("\nDistinct is_test in raw_orders:")
print(con.execute("SELECT is_test, COUNT(*) AS cnt FROM raw_orders GROUP BY 1 ORDER BY 2 DESC").df().to_string(index=False))

print("\nSample created_at formats by source_system:")
print(con.execute("""
    SELECT source_system, MIN(created_at) AS min_ts, MAX(created_at) AS max_ts
    FROM raw_orders
    GROUP BY 1
""").df().to_string(index=False))

print("\nNegative GMV (refund) rows count:")
print(con.execute("SELECT COUNT(*) AS refund_rows, SUM(CAST(gmv AS DOUBLE)) AS total_refund_gmv FROM raw_orders WHERE CAST(gmv AS DOUBLE) < 0").df().to_string(index=False))

print("\nNight-enabled stores count:")
print(con.execute("SELECT city, night_enabled, COUNT(*) AS cnt FROM raw_stores GROUP BY 1, 2 ORDER BY 1, 2").df().to_string(index=False))

con.close()
