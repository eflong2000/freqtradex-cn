"""killzone 中性化生效验证（码哥复核口径：不是「改了参数」，而是信号实际变化）

对比：同一数据（zone24）同一策略，killzone 关（第二版 smoke，02-04-34 zip）
      vs killzone 中性化（z24 档回测 zip）的：
      1. results_per_enter_tag 的 3a/3b 信号笔数（空头闸门 tag）
      2. smc_killzone 命中比例（若导出）→ 间接：3a/3b 笔数差
      3. per-pair 3a/3b 分布差异

用法：.venv/Scripts/python.exe scripts/compare_killzone_effect.py --before <zip> --after <zip>
"""
import argparse
import json
import zipfile


def load_tags(zip_path: str) -> dict:
    with zipfile.ZipFile(zip_path) as z:
        name = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(name))
    s = d["strategy"]["ChanSmartMoneyStrategyCN"]
    tags = s.get("results_per_enter_tag", {})
    if isinstance(tags, list):
        tags = {t["key"]: t["trades"] for t in tags}
    return tags


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True, help="killzone 未中性化版 zip（第二版 smoke）")
    ap.add_argument("--after", required=True, help="killzone 中性化版 zip（z24 档）")
    args = ap.parse_args()

    a_all = load_tags(args.before)
    b_all = load_tags(args.after)
    a_short = {k: v for k, v in a_all.items() if "S_" in k or "_3a" in k or "_3b" in k}
    b_short = {k: v for k, v in b_all.items() if "S_" in k or "_3a" in k or "_3b" in k}

    print("=" * 70)
    print("killzone 中性化前/后 enter tag 对比（空头 3a/3b 闸门）")
    print("=" * 70)
    print(f"{'tag':12s} {'中性化前':>10s} {'中性化后':>10s} {'变化':>8s}")
    keys = sorted(set(a_all) | set(b_all))
    for k in keys:
        a, b = a_all.get(k, 0), b_all.get(k, 0)
        print(f"{k:12s} {a:>10d} {b:>10d} {b-a:>+8d}")

    print("\n空头 3a/3b 合计：")
    for label, t in (("前", a_short), ("后", b_short)):
        print(f"  {label}: {sum(t.values())} 笔 {t}")

    print("\n[判读] 3a/3b 笔数变化方向应为减少（bear_score 去掉 killzone 项，"
          "达 smc_score_required 门槛的 bar 变少）；若前后完全相等，说明 killzone "
          "在信号路径上从未实际生效（闸门本就被其他条件主导），需重新评估。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
