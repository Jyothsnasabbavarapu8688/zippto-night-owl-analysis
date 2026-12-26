import duckdb
import numpy as np
import pandas as pd
from scipy import stats

con = duckdb.connect("zippto.duckdb")

# User-level night orders, conversion, GMV, and order-level margin since launch
users_df = con.execute("""
    WITH night_orders AS (
        SELECT
            customer_id,
            COUNT(*) AS night_orders,
            SUM(gmv) AS night_gmv,
            SUM(contrib_margin_order_level) AS night_order_margin
        FROM order_margins
        WHERE since_launch = TRUE AND hour_band = 'Night'
        GROUP BY 1
    ),
    pre_day AS (
        SELECT
            customer_id,
            COUNT(*) AS pre_day_orders
        FROM order_margins
        WHERE since_launch = FALSE AND hour_band = 'Day'
        GROUP BY 1
    )
    SELECT
        e.customer_id,
        e.experiment_group,
        COALESCE(n.night_orders, 0) AS night_orders,
        CASE WHEN COALESCE(n.night_orders, 0) > 0 THEN 1 ELSE 0 END AS converted,
        COALESCE(n.night_gmv, 0.0) AS night_gmv,
        COALESCE(n.night_order_margin, 0.0) AS night_order_margin,
        COALESCE(p.pre_day_orders, 0) AS pre_day_orders
    FROM raw_experiment_assignment e
    LEFT JOIN night_orders n USING (customer_id)
    LEFT JOIN pre_day p USING (customer_id)
""").df()

t = users_df[users_df["experiment_group"] == "free_delivery"]
c = users_df[users_df["experiment_group"] == "control"]

# 1. SRM (Chi-square 50/50 check)
chi2, p_srm = stats.chisquare([len(t), len(c)])
print(f"SRM Check: free_delivery={len(t)}, control={len(c)}, chi2={chi2:.4f}, p={p_srm:.4f}")

# Pre-launch day order balance
t_pre, p_pre = stats.ttest_ind(t["pre_day_orders"], c["pre_day_orders"], equal_var=False)
print(f"Pre-launch Day Orders Balance: treat={t['pre_day_orders'].mean():.4f}, ctrl={c['pre_day_orders'].mean():.4f}, p={p_pre:.4f}")

def diff_ci_ttest(a, b, label):
    ma, mb = a.mean(), b.mean()
    diff = ma - mb
    lift_pct = (diff / mb * 100.0) if mb != 0 else np.nan
    se = np.sqrt(a.var(ddof=1)/len(a) + b.var(ddof=1)/len(b))
    ci_low, ci_high = diff - 1.96 * se, diff + 1.96 * se
    t_stat, p_val = stats.ttest_ind(a, b, equal_var=False)
    print(f"{label}: treat={ma:.4f}, ctrl={mb:.4f}, diff={diff:.4f} (95% CI [{ci_low:.4f}, {ci_high:.4f}]), lift={lift_pct:.2f}%, p={p_val:.4g}")

print("\n=== ITT METRICS (PER ASSIGNED USER) ===")
diff_ci_ttest(t["converted"], c["converted"], "Conversion")
diff_ci_ttest(t["night_orders"], c["night_orders"], "Frequency (night orders/user)")
diff_ci_ttest(t["night_gmv"], c["night_gmv"], "Night GMV/user")
diff_ci_ttest(t["night_order_margin"], c["night_order_margin"], "Night order-level margin/user")

# AOV among night orders (order-level)
ord_df = con.execute("""
    SELECT e.experiment_group, o.gmv
    FROM order_margins o
    JOIN raw_experiment_assignment e ON o.customer_id = e.customer_id
    WHERE o.since_launch = TRUE AND o.hour_band = 'Night'
""").df()
t_aov = ord_df[ord_df["experiment_group"] == "free_delivery"]["gmv"]
c_aov = ord_df[ord_df["experiment_group"] == "control"]["gmv"]
diff_ci_ttest(t_aov, c_aov, "Night AOV (per order)")

# 2. Novelty effect by week since launch
wk_df = con.execute("""
    WITH base AS (
        SELECT
            e.customer_id,
            e.experiment_group,
            w.week_num,
            COUNT(o.order_id) AS night_orders
        FROM raw_experiment_assignment e
        CROSS JOIN (SELECT DISTINCT week_num FROM order_margins WHERE since_launch = TRUE) w
        LEFT JOIN order_margins o
            ON o.customer_id = e.customer_id
           AND o.since_launch = TRUE
           AND o.hour_band = 'Night'
           AND o.week_num = w.week_num
        GROUP BY 1, 2, 3
    )
    SELECT
        week_num,
        experiment_group,
        AVG(night_orders) AS orders_per_user,
        STDDEV_SAMP(night_orders) / SQRT(COUNT(*)) AS se
    FROM base
    GROUP BY 1, 2
    ORDER BY 1, 2
""").df()

pivot_m = wk_df.pivot(index="week_num", columns="experiment_group", values="orders_per_user")
pivot_se = wk_df.pivot(index="week_num", columns="experiment_group", values="se")
novelty = pd.DataFrame({
    "week_num": pivot_m.index,
    "treat": pivot_m["free_delivery"].values,
    "ctrl": pivot_m["control"].values,
    "diff": (pivot_m["free_delivery"] - pivot_m["control"]).values,
    "lift_pct": ((pivot_m["free_delivery"] - pivot_m["control"]) / pivot_m["control"] * 100.0).values,
    "se_diff": np.sqrt(pivot_se["free_delivery"].values**2 + pivot_se["control"].values**2),
})
novelty["ci95_low"] = novelty["diff"] - 1.96 * novelty["se_diff"]
novelty["ci95_high"] = novelty["diff"] + 1.96 * novelty["se_diff"]

print("\n=== WEEKLY NOVELTY CHECK ===")
print(novelty.round(4).to_string(index=False))
novelty.to_csv("exports/m4_weekly_novelty.csv", index=False)

# Bonus: Do night users order more during the day too?
halo = con.execute("""
    WITH night_buyers AS (
        SELECT DISTINCT customer_id
        FROM order_margins
        WHERE since_launch = TRUE AND hour_band = 'Night'
    )
    SELECT
        CASE WHEN nb.customer_id IS NOT NULL THEN 'night_buyer' ELSE 'non_night_buyer' END AS cohort,
        AVG(CASE WHEN since_launch = FALSE AND hour_band = 'Day' THEN 1.0 ELSE 0.0 END) * 1000 AS pre_day_rate_proxy,
        COUNT(CASE WHEN since_launch = FALSE AND hour_band = 'Day' THEN 1 END) * 1.0 / COUNT(DISTINCT c.customer_id) AS pre_day_orders_per_user,
        COUNT(CASE WHEN since_launch = TRUE AND hour_band = 'Day' THEN 1 END) * 1.0 / COUNT(DISTINCT c.customer_id) AS post_day_orders_per_user
    FROM raw_customers c
    LEFT JOIN night_buyers nb USING (customer_id)
    LEFT JOIN order_margins o USING (customer_id)
    GROUP BY 1
""").df()
print("\n=== BONUS: DAYTIME HALO CHECK ===")
print(halo.round(4).to_string(index=False))
halo.to_csv("exports/bonus_day_halo.csv", index=False)

con.close()
