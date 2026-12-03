# BOT-R1.5 定向验证

日期：2026-11-29（Asia/Shanghai）。测试使用既有 memory QA 包装，未运行 Core/Node/Python 全量回归或历史性能测试，未扫描 TJA。

```bash
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh \
  /usr/bin/env PYTHONDONTWRITEBYTECODE=1 \
  /opt/taiko-bot/current/bin/python -I \
  scripts/recommendation_pilot/run_qa.py --r15-only
```

`qa-47fd0ca8ca58`：**74 tests，0 failures，0 errors，0 guard violations**。

覆盖34项新测试：逻辑身份、Revision差异保留、权威不可用状态、单中心距离、多中心最近查询、坏统计逐谱隔离、包校验、未知字段、全池排序后截断、原分组稳定性、PB/目标独立信号、目标已完成/去重/皇冠、M0和R1.3冻结、技术否决、Unknown标记、原B4门槛、Bot命令/反馈/分页、现有召回器配额扩展。其余为M0 golden、R1.4查询/模型/Bot、R1.3 Adaptive Discovery和旧命令入口的最小跨模块回归。

首轮真实回放发现完整池bundle超过旧16MiB上限；R1.5读取容量调整为64MiB。统计时区未知不参与数据年龄判断；bundle生成时间校验只用于本机实验输入，不被解释成源成绩的新鲜度。

最终真实回放 `qa-fa772478970f` 成功：743张逐谱查询、25条原案例精确关联、11个模式在相同输入上重算M0与R1.4完全一致。每个模式的M1/M2/M3均经真实Bot bridge调用，和实验函数输出逐项一致。M0/R1.3冻结输出保持，R1.3原技术否决未在M3中复活。输入来自当前正式Bot计算，不再读取旧定数文件。结果详见coverage与README。

报告聚合检查 `qa-5af09af2af1e` 只读取已生成JSON，提取新入选、目标位置分布和四首重点回归，没有再次运行算法或读取玩家数据。夜樱分布从旧Revision隔离恢复；第六天魔王、午马仍缺导出记录；烤肉是全池参与后未进最终20首，不能误报为技术否决。

真实对照文件只保存在 `/var/tmp/taiko-bot-r15-20261129/review-ready/`，目录0700、文件0600；提交的 [coverage.json](coverage.json) 仅含无个人标识的聚合统计。

验收边界：通过测试的是候选实现和冻结输入回放；没有部署测试、实际试打达成率或独立泛化效果结论。反向Rating分析在本次单中心制品上不可用，数值目标不做改写。
