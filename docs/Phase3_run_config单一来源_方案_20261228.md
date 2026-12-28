# Phase 3 · run_config 单一来源方案（挂账 A · P1-3）

> 2026-12-28 首核启动（龙哥 12-27 签退裁：「上述闭环后启动 A；B/C 随后」）。
> 本方案=设计先行，落码分步，每步带验证，不加新功能（①e 约束沿用）。

## 1. 背景与目标

- **挂账原文（12-27 晚间区块）**：随后 A：run_config.yaml 单一来源驱动全部阶段 + preflight
  receipt 哈希强制各 stage 验证（P1-3）。
- **痛点（Phase 3 首跑复盘）**：五个 stage 脚本参数来源分散——p3_repro 全硬编码
  （CFG/BASELINE/timerange 写死）、p3_wf/p3_ablation/p3_shadow 各收 CLI 参数、
  p3_regime 收 --zip；同一实跑要人工记住并重复传参，元数据「记录≠口径」错配
  （purge 只写 manifest 未传切分）正是分散来源的直接后果。
- **目标**：一份 pipeline 配置 JSON（`user_data/pipeline_configs/<Strategy>.json`，
  2026-12-28 已落）驱动全部阶段；preflight receipt 带配置哈希，stage 验证 receipt
  与配置一致，杜绝「跑的不是记的那份」。

## 2. 现状盘点（2026-12-28 首核实读）

| stage | 参数来源 | 参数 |
|-------|---------|------|
| repro | 全硬编码（L18-20, L26）→ A1 已 argparse 化+配置驱动 | CFG=config_binance_repro.json / STRATEGY=ChanSmartMoneyStrategy / timerange=20240301-20260920 / BASELINE 三项 |
| wf | CLI → A3 已配置驱动 | strategy/datadir/config/start/end/fold-months/purge-days（warmup 硬编码 90 → A3 已入配置） |
| ablation | CLI → A3 已配置驱动 | datadir/config/timerange/presets |
| shadow | CLI → A3 已配置驱动 | datadir/config/timerange |
| regime | CLI | --zip（上游阶段产物） |
| pipeline_run | CLI | stage/datadir/pipeline-config/debug/skip-preflight + pass_args 透传 |

> 表为 2026-12-28 首核快照；A1/A3 落地后 repro/wf/ablation/shadow 四阶段均由
> pipeline_run 从配置对应块注入缺省参数（显式优先），实现与配置模板逐位一致。

已具备：--pipeline-config 加载（rapidjson）+ 第 4 查 metadata 实数 + receipt 三态落盘。

## 3. 设计

### 3.1 配置结构扩展（pipeline_config_template.json 增块）

```jsonc
{
  "strategy": "ChanSmartMoneyStrategyCN",          // wf/ablation/shadow 主策略
  "datadir": "user_data/data/zw24",
  "timerange": "20200102-20261225",
  "repro": {                                        // 新增：repro 阶段独立块（上游基线，非 CN 策略）
    "strategy": "ChanSmartMoneyStrategy",
    "config": "user_data/configs/config_binance_repro.json",
    "timerange": "20240301-20260920",
    "baseline": {"trades": 205, "pct": 78.78, "winrate": 55.6}
  },
  "ablation": {                                     // 新增：消融阶段块
    "config": "user_data/configs/config_futures_cn.json",
    "presets": ["base", "no_smc", "btc_gate", "ml_gate"]
  },
  "shadow": {                                       // 新增：影子阶段块
    "config": "user_data/configs/config_futures_cn.json"
  },
  "wf": { ... },                                    // 已有；A3 起 config+warmup_days 入配置
  "metadata": { ... }                               // 已有（第 4 查实数）
}
```

- 阶段内显式 CLI 参数仍优先（`--datadir X` 覆盖配置值），配置是缺省来源——
  显式优于隐式，不破坏调试能力。
- regime 的 --zip 是上一阶段产物路径，不入配置（产物非配置项），保持 CLI。

### 3.2 receipt 哈希机制（强制各 stage 验证）

- preflight 通过时 receipt 追加：`config_sha256`（pipeline 配置文件的字节 SHA256，
  按 9-19 铁律用二进制读，不用文本模式）+ `config_path`。
- stage 脚本（wf/ablation/shadow/repro）启动时读最新 receipt 文件为权威凭据
  （PIPELINE_PREFLIGHT env 不再参与放行——实测无 env 也能 passed；env 仅
  PIPELINE_CONFIG_SHA256 作交叉验证，若设），校验 config_sha256 == 实际使用配置的
  SHA256；不一致 exit 2。regime 的 zip 校验暂不接（产物链，B 项）。
- 跳过（--skip-preflight --debug）时 receipt 无 config_sha256 → stage 校验自动
  要求显式 `--no-receipt-check`（仅 --debug 下可用，同 skip 纪律）——否则 stage
  拒绝跑。保证「跳过也有显式痕迹」。

### 3.3 驱动映射（pipeline_run 端）

- `run_stage` 前按 stage 从配置补缺省参数（CLI 显式优先）：
  - repro → 加 `--config/--strategy/--timerange/--baseline-*`？——repro 现无 argparse，
    改为收 CLI（最小改造：加 argparse 四参数，缺省取配置）。
  - wf → `--strategy/--datadir/--config/--start/--end/--fold-months/--purge-days`，
    缺省取配置；warmup_days 从配置传入。
  - ablation/shadow → `--datadir/--config/--timerange`，缺省取配置。
- 每个 stage 脚本加 receipt 哈希校验头（3.2）。

## 4. 分步实施（每步独立 commit + 验证）

| 步 | 内容 | 验证 |
|----|------|------|
| A1 | p3_repro argparse 化 + 配置 repro 块驱动 | ✅ 已落地（2026-12-28 首核 402f65c）：无配置跑=报缺参数 exit 2；带配置跑=同基线比对 PASS |
| A2 | receipt 加 config_sha256 + stage 校验头（wf 先行） | ✅ 已落地（2026-12-28 a41944a）：篡改配置后 stage 拒绝 exit 2；一致放行；旧用法跳过（A4 收紧为 fail-closed） |
| A3 | wf/ablation/shadow 配置驱动 + warmup 入配置 | ✅ 已落地（2026-12-28 c20b3b3）：各 stage 零 CLI 参数纯配置跑通（dry-run 探针+真跑 exit 0） |
| A4 | 五 stage 全接 receipt 校验（fail-closed）+ 链式哈希 + 模板/文档同步 | 全链路 pipeline_run 一次跑通（repro PASS 后 wf）；无 receipt 直跑 exit 2；prev_receipt_sha256 链完整 |

### 4.1 A4 验收项预登记（龙哥 12-28 裁，不等到 A4 跑完才想起）

1. **fail-closed 收紧（必做）**：wf stage 校验头改 fail-closed——无 receipt 环境变量、
   无有效 config_sha256、且非 --debug 显式路径 → exit 2 拒绝，不放行。
   A2 软校验（无环境变量跳过）仅作过渡。与 IETF 链式 receipt 同向：链式校验的
   前提是缺 receipt 即拒绝，不是缺 receipt 即默认通过。
2. **链式哈希（增强项，IETF Stage Receipts 参照）**：每 stage receipt 带前一 stage
   receipt 摘要，使「哪一 stage 的输入摘要/配置摘要/输出摘要首先不同」可离线定位——
   跨 stage 配置漂移在第一个分叉点定位，而非只校验「当前 stage 与当前配置一致」。
3. **模板/文档同步**：pipeline_config_template.json 与 docs（本方案 + Phase3 首次实跑
   记录）与实现逐位一致。

> A2「旧用法放行」定性（龙哥 12-28 咬，已说明）：A2 三场景实测中「旧用法 rc=0」=
> p3_wf 独立直跑路径（不经 pipeline_run、无 pipeline config 参数，guard 无校验对象
> → 打印提示跳过）。定性＝无 receipt 默认放行（漏洞形态，非 --skip-preflight --debug
> 显式路径）——A4 按 4.1-1 fail-closed 收紧。

## 5. 边界（不加新功能）

- regime --zip 产物链、strategy_sha_frozen（码哥 P2-2）、真 WF 嵌套（Phase 3.2）、
  embargo 机制——均不在 A 范围，分别挂账/候裁。
- B（统一 run manifest）/C（能失败自检测试集）随后，A 完成前不启动。
- 配置 JSON 已与 freqtradex config 体系同格式（rapidjson），不再引入 yaml。

## 6. 依赖与顺序

- A 启动前提=首核 ①-④ 闭环（③ enter_short 直接证据出结果后即闭环）。
- A 与 Phase 3.2（经济口径）无冲突：A 是管道层，3.2 是口径层。
