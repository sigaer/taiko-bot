# 真实 Cohort 契约补充：独立待办

本批依据用户提供的 [R5.1.3 MODEL](https://github.com/sigaer/taiko-agent/blob/main/r5/calibration513/MODEL.md)、[README](https://github.com/sigaer/taiko-agent/blob/main/r5/calibration513/README.md) 及 [research handoff](https://github.com/sigaer/taiko-agent/blob/main/research-handoff/README.md)，于2026-11-29定向读取；没有连接另一设备、导入个人账本或解密研究包。

已澄清：冻结国行R3；同谱 n 为独立玩家数；ESS 是匹配权重有效样本量；Q25/Q50/Q75 是加权国行总分。宽组precision为去滚奏击打率，按每人每组一谱，不能与总分混用、不能相加独立人数。Rating 为V1 AI Top20核匹配，bandwidth1.0，不是硬区间±1。V2快照386张中385张绑定是Agent侧事实，不证明Bot侧身份相同。缺行保持未知，不能解释为0。

仍需来源方/Authority提供，不能推测：

1. chartIdentity/chartRevision → Bot canonical chart/catalogRevision/sourceHash 的明确唯一映射和验证依据；包括目录与计分修订的等价性。
2. V1 AI Top20完整公式、重复记录/玩家处理、核权重与支持范围；单中心制品不能扩展为任意玩家Rating区间。
3. asOf时区；群体观察窗口及来源语义（个人PB、每次演奏、如何选择同一玩家记录），不能把个人模型的七日目标定义自动套到群体制品。
4. 当前Bot聚合契约需要的 medianCI 和匹配池coverage来源，或经独立验收的替代不确定性策略；禁止用宽组64人当同谱分母。
5. 若输出群体皇冠旁证，需独立Clear/FC/DF观测及分母。没有群体皇冠记录不代表0；即使有也不替代个人attempt evaluator。

现有 cohort.py 与 agent_cohort.py 原样复用。上一批已核验ZIP/743张谱的汇总及制品SHA见 [原交接结果](../recommendation-pilot/agent-handoff-summary.json)，本批不覆盖旧证据文件。匿名聚合有效接入覆盖仍为0；真实case的M1/M2/M3保持精确M0，不等待上述事项来阻塞合成算法开发。

后续收敛点：在同一受授权Bot读取链路实现唯一authority证据适配器，产出有来源与时效的 Binding、action、专用 evidence；对Native制品完成验证后才注册其 canonical/lookup 能力。不另建逐用户Agent数据导入器，不允许仅靠配置布尔开关绕过语义缺口。
