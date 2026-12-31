"""haircut 主臂 scale 与对照臂乘数冻结值计算（龙哥 12-31 裁决一/三钉死）
公式（解释 B，P99）：有效风险预算 = 名义风险预算 × stop_med/(stop_med + extra_P99)
对照臂乘数 = haircut 主臂在 v8c 路径上的平均缩减幅度（按 v8c 各品种交易笔数加权）
数据源：scripts/_temp/v8c_haircut_extra_loss.py 输出（7 年跳段 × v8c 计划1R 止损距离率）
"""
# (sym, stop_med%, extra_P99%, v8c笔数)
D = [
    ("AU", 1.000, 4.821, 0),     # v8c 0 笔（AU 保证金高，无入场）
    ("AG", 1.099, 8.248, 94),
    ("JM", 1.287, 6.287, 46),
    ("SC", 1.035, 8.217, 66),
    ("M",  1.001, 4.392, 56),
    ("MA", 1.208, 8.569, 53),
    ("TA", 1.144, 5.913, 43),
    ("RB", 0.963, 5.510, 36),
    ("SA", 1.155, 4.371, 47),
    ("RU", 1.111, 6.255, 46),
]
print("品种  stop_med%  extra_P99%  haircut scale  预算折扣")
scales = {}
for sym, sm, ep99, n in D:
    sc = sm / (sm + ep99)
    scales[sym] = sc
    print(f"{sym:4s} {sm:8.3f}  {ep99:9.3f}   {sc:.4f}      {sc*100:.1f}%")

# 等权均值（含 AU）
ew = sum(v for v in scales.values()) / len(scales)
print(f"\n等权均值（10 品种）: {ew:.4f}")

# v8c 笔数加权（AU 0 笔）
n_tot = sum(d[3] for d in D)
wavg = sum(scales[d[0]] * d[3] for d in D) / n_tot
print(f"v8c 笔数加权（9 品种, AU=0）: {wavg:.4f}  (n={n_tot})")

# 敏感性：P95 口径对照（不入主臂，仅披露）
D95 = [("AU", 1.000, 3.041), ("AG", 1.099, 4.113), ("JM", 1.287, 3.349),
       ("SC", 1.035, 4.494), ("M", 1.001, 2.918), ("MA", 1.208, 4.729),
       ("TA", 1.144, 4.548), ("RB", 0.963, 3.398), ("SA", 1.155, 2.303),
       ("RU", 1.111, 5.110)]
print("\n[P95 敏感性（不入主臂）]")
for sym, sm, ep95 in D95:
    print(f"  {sym:4s} scale={sm/(sm+ep95):.4f}")
print(f"  等权: {sum(sm/(sm+ep) for sym, sm, ep in D95)/10:.4f}")
