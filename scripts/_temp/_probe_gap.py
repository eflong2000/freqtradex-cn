import pandas as pd
df = pd.read_feather("user_data/data/binanceusdm/futures/XRP_USDT_USDT-5m-futures.feather")
print("rows:", len(df))
print("cols:", df.columns.tolist())
d = pd.to_datetime(df["date"])
print("范围:", d.min(), "→", d.max())
print("小时分布 top12:", dict(d.dt.hour.value_counts().head(12)))
m = (d.dt.hour.isin([0, 1, 2])) & (d.dt.day == 7) & (d.dt.month == 1)
print(df[m].head(24)[["date", "open", "close"]].to_string())
