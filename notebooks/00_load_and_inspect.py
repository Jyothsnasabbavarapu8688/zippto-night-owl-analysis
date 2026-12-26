import glob
import os
import duckdb

RAW_DIR = "data/raw"
DB_PATH = "zippto.duckdb"

con = duckdb.connect(DB_PATH)

for path in sorted(glob.glob(os.path.join(RAW_DIR, "**", "*.csv"), recursive=True)):
    name = os.path.splitext(os.path.basename(path))[0].lower().replace(" ", "_")
    table_name = f"raw_{name}"
    con.execute(f"""
        CREATE OR REPLACE TABLE {table_name} AS
        SELECT * FROM read_csv_auto('{path.replace(os.sep, "/")}', all_varchar=true)
    """)
    print(f"Loaded CSV -> {table_name}")

for path in sorted(glob.glob(os.path.join(RAW_DIR, "**", "*.json"), recursive=True)):
    name = os.path.splitext(os.path.basename(path))[0].lower().replace(" ", "_")
    table_name = f"raw_{name}"
    con.execute(f"""
        CREATE OR REPLACE TABLE {table_name} AS
        SELECT * FROM read_json_auto('{path.replace(os.sep, "/")}')
    """)
    print(f"Loaded JSON -> {table_name}")

print("\n=== SCHEMA SUMMARY ===")
for (t,) in con.execute("SHOW TABLES").fetchall():
    cnt = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    cols = con.execute(f"DESCRIBE {t}").df()[["column_name", "column_type"]]
    print(f"\nTABLE: {t} (rows: {cnt:,})")
    print(cols.to_string(index=False))

con.close()
