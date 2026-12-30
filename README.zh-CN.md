# Session Lens 交易日缺口检查

**如果数据商只肯补两条价格，应该先找哪两天？**

[English](README.md) · [查看请求清单](examples/request.json) · [试用缺失价格分析](https://damienharry.github.io/close-price-lab/#zh)

用 Python 3.9 或更高版本离线运行，无需额外依赖。项目核对用户提供的日期计划、收盘价和回看窗口，不连接行情服务。所有示例价格均为虚构数据。

## 单独最有用的日期，可能不在最佳组合中

假设每个预测窗口都需要目标日价格和之前两天的价格。九个交易日缺少三条记录。

| 一月 | 05 | 06 | 07 | 08 | 09 | 12 | 13 | 14 | 15 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 收盘价 | 100 | ? | 104 | 102 | ? | ? | 105 | 106 | 103 |
| 原可用目标日 | · | · | × | × | × | × | × | × | ✓ |
| 找回 6 日 | · | · | ✓ | ✓ | × | × | × | × | ✓ |
| 找回 9、12 日 | · | · | × | × | ✓ | ✓ | ✓ | ✓ | ✓ |

```sh
python session_lens.py examples/recovery.csv examples/nine-sessions.json --start 2026-01-05 --end 2026-01-15 --window 2 --format recovery --budget 2
```

只能补一天，选 **1 月 6 日**，能恢复 7、8 日两个窗口。有两次机会，选 **1 月 9 日和 12 日**，可用目标从 1 个增至 5 个。两次申请都用上时，先找 6 日会错过更好的组合。

默认每条记录的查找成本相同。工具先让完整窗口尽可能多，再让需要找回的记录尽可能少。它只给出查找清单，不估算价格，也不会修改原始记录。

- `request` 给出按日期先后比较时排在最前面的一组最优解。
- `required` 列出每个最优解都必须包含的日期。`alternatives` 只在部分最优解里出现，不能随意拼接。
- `optimal_sets` 用十进制字符串表示最优解的精确个数。`by_budget` 列出预算从零到指定值时的最多可用窗口数、最少申请数和最优组合数。
- `newly_eligible_targets` 为选中请求全部成功时恢复的目标日。加 `--counts` 可省略具体日期。`--check` 仍根据当前原始数据决定退出码。

每一条未恢复的缺失记录都会把连续可用区间切开。长度为 L 的区间贡献 `max(0, L − 回看长度)` 个窗口。工具根据下一个保留的缺口位置和剩余预算做动态规划，再回放每个最优选择涉及的日期。设缺少 m 条记录，实际预算 `b = min(m, budget)`。回看长度取 1 至 1,000,000，预算取 0 至 128，搜索要求 `(m+1)(b+1)²` 不超过 8,000,000。区间内根本没有目标日时，有效预算按零处理。

## 交易所提前收市的例子

```sh
python session_lens.py examples/missing-early-close.csv examples/nyse-december-2026.json --start 2026-12-21 --end 2026-12-30 --window 2
```

12 月 24 日提前收市，应有记录。25 日休市，无需补值。24 日的目标价格缺失，28、29 日的历史窗口也不完整，只有 23 日和 30 日可以评分。把文件换成 `examples/complete.csv`，五个窗口都可以评分。

请按数据原本应覆盖的区间设置起止日，两端均计入。日历中只列应有交易日，并按实际情况标注提前收市。示例只覆盖十个自然日，依据 [NYSE 交易日历](https://www.nyse.com/trade/hours-calendars)。具体证券还可能因尚未上市、停牌或数据商收录范围而没有价格。

## 一份计划，三次核查

从本仓库目录运行，另两个仓库放在同级目录。价格表使用严格升序的 `date,close` 两列，复权口径应一致。每个 Session Lens 输入最多 2 MiB，使用 UTF-8。日期为 YYYY-MM-DD，价格须为正的有限数。

```sh
python session_lens.py examples/missing-early-close.csv examples/nyse-december-2026.json --start 2026-12-21 --end 2026-12-30 --window 2 --format plan --output session-lens.plan.json
python ../closecast/closecast.py examples/missing-early-close.csv --plan session-lens.plan.json
node ../close-price-lab/bounds.cjs examples/missing-early-close.csv --plan session-lens.plan.json --cap 36 --counts
```

日期计划需要至少两个交易日的回看长度。[CloseCast](https://github.com/DamienHarry/closecast) 核对哪些窗口能评分。[Close Price Lab](https://github.com/DamienHarry/close-price-lab) 核对已知价格之间可能遗漏的回撤，命令行需要 Node 18 及以上版本。假设单日涨跌不超过 36%，示例的最大可能回撤约为 25.06%。

默认在终端输出 JSON。`--output` 直接保存为 UTF-8 新文件，拒绝覆盖已有文件。`--check` 遇到缺口、计划外价格或指定回看长度却没有目标日时，仍输出报告并返回 1。输入错误返回 2。计划文件含日期和回看长度，不含价格，但也可能暴露研究时间段。

运行 `python -B -m unittest -v` 检查。采用 [MIT 许可](LICENSE)。
