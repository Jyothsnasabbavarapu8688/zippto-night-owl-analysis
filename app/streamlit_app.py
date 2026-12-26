import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="Zippto Night Owl Dashboard", layout="wide")
st.title("Zippto Night Owl — Unit Economics & Experiment Dashboard")

cube = pd.read_csv("exports/dashboard_orders_cube.csv")
m2 = pd.read_csv("exports/m2_by_hour_band.csv")
novelty = pd.read_csv("exports/m4_weekly_novelty.csv")

# Filters
col_f1, col_f2, col_f3, col_f4 = st.columns(4)
cities = sorted(cube["city"].dropna().unique())
bands = ["All", "Night", "Day"]
windows = ["Launch Only (≥ 28 Sep)", "All 16 Weeks", "Pre-Launch Only"]

city_sel = col_f1.multiselect("City", cities, default=cities)
band_sel = col_f2.selectbox("Hour Band", bands, index=0)
win_sel = col_f3.selectbox("Window", windows, index=0)
weeks = sorted(cube["week_num"].dropna().unique())
week_sel = col_f4.multiselect("Week", weeks, default=weeks)

df = cube[cube["city"].isin(city_sel) & cube["week_num"].isin(week_sel)].copy()
if win_sel == "Launch Only (≥ 28 Sep)":
    df = df[df["since_launch"] == True]
elif win_sel == "Pre-Launch Only":
    df = df[df["since_launch"] == False]
if band_sel != "All":
    df = df[df["hour_band"] == band_sel]

total_orders = int(df["orders"].sum())
total_gmv = float(df["gmv"].sum())
aov = total_gmv / total_orders if total_orders else 0.0
margin_per_order = float(df["order_level_contrib_margin"].sum()) / total_orders if total_orders else 0.0
on_time = (
    float((df["on_time_pct"] * df["orders"]).sum()) / total_orders
    if total_orders else 0.0
)

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Delivered Orders", f"{total_orders:,}")
k2.metric("GMV", f"₹{total_gmv:,.0f}")
k3.metric("AOV", f"₹{aov:,.2f}")
k4.metric("Order-Level Margin / Order", f"₹{margin_per_order:,.2f}")
k5.metric("On-Time %", f"{on_time:.2f}%")

c1, c2 = st.columns(2)
by_city = df.groupby(["city", "hour_band"], as_index=False)["orders"].sum()
c1.plotly_chart(px.bar(by_city, x="city", y="orders", color="hour_band", barmode="group", title="Orders by City & Hour Band"), use_container_width=True)

by_hour = df.groupby("hour_ist", as_index=False).agg(orders=("orders", "sum"), margin=("order_level_contrib_margin", "sum"))
c2.plotly_chart(px.line(by_hour, x="hour_ist", y="orders", markers=True, title="Drill-Down: Orders by Hour (IST)"), use_container_width=True)

st.subheader("M2 Unit Economics (Including Zero-Order Night Store-Nights)")
st.dataframe(m2, use_container_width=True)

st.subheader("M4 Experiment Weekly Lift (Free Delivery vs. Control)")
fig_nov = px.line(novelty, x="week_num", y="lift_pct", markers=True, title="Weekly % Lift in Night Orders / User")
st.plotly_chart(fig_nov, use_container_width=True)
