# R1.4 定向验收记录

日期：2026-11-29。仅执行本批定向测试和一次必要跨模块集成，未运行 Core/Node 全量回归、全曲库特征扫描或部署验收。

## 已验证

```bash
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh \
  /usr/bin/env PYTHONDONTWRITEBYTECODE=1 \
  /opt/taiko-bot/current/bin/python -I \
  scripts/recommendation_pilot/run_qa.py --r14-only
```

运行目录 `qa-bc74418706d7`：**93 tests，0 failures，0 errors，0 guard violations**。

包含 48 项 R1.4 单元验证：Rating 公式与源配置、逐谱身份/Revision、原生统计契约、分级隔离、反向估计正负例、模型冻结和排序、个人证据校准、Bot 文本与 estimated 标记。其余为 M0 golden、已有 Agent 适配、R1.2 Cohort、R1.3 Discovery/Bot、旧命令和反馈的最小跨模块验证。

真实回放 `qa-0ed350d2c4e2` 成功：743 张逐谱查询；25 条既有评价精确关联；11 个模式的 Bot bridge 输出与实验函数一致；M0 和 R1.3 冻结输出不漂移；R1.3 技术否决未在 M3 中恢复。输出摘要见 [coverage.json](coverage.json)。该回放复用冻结 R1.3 特征，没有重新扫描 TJA。

## 结果边界

- 467 张 Limited，276 张 Insufficient 局部隔离；没有 Sufficient。
- 真实匿名分布已参与 M1/M2/M3，但 Rating 配置归属为 estimated，精确绑定为 0。
- M1/M3 各 47 张谱面有证据，4 项次排名改变；M2 对 8 张谱面提供目标位置参考。
- 新数值目标为 0，真实反向 Rating 估计为 0，A 组为空；不降低门槛补齐。
- 单中心包不能产生多中心反向估计；该通用路径只有合成数据验证。
- 原 25 条为开发集回归，没有独立人工复评、真实接受率或达成率验证。

私有验收文件位于 `/var/tmp/taiko-bot-r14-20261129/review-ready/`：`owner-review-comparison.md`、`comparison.json`、`bot-preview.txt` 和 `cohort-bundle.json`。目录权限 0700，文件 0600，未提交任何个人输入或完整评价。完整逐谱映射也包含于私有 comparison.json。
