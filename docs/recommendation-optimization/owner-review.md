# BOT-R1.1 Real Chart Owner Review 入口

原30个 Synthetic 案例已移为 [合成边界测试](synthetic-boundaries.md) / [完整 JSON](synthetic-boundaries.json)。案例输入、M0–M3 输出及哈希保留，只作自动化边界验证，**不再要求 Owner 人工评价**。

真实歌曲评审使用 Owner 本次明确授权的单个鼓众 ID，从中心已有 Publication 只读捕获当前成绩。包含20–30张当前权威国行谱面的真实名称、难度、星级、canonical ID、PB、皇冠、原目标、分差、谱面查看入口及同输入 M0–M3 对照。

含成绩的 Markdown / JSON 保存在本机权限受限目录，通过本轮交付的本地链接查看；不将玩家 ID、成绩或完整评审导出提交到 Git。

## 生成与解释

独立工具 `scripts/recommendation_pilot/real_owner_review.py` 不接入生产 Bot。须经现有 memory wrapper，显式提供已授权 `--player-id`、中心 `--center`、私有 `--authority`、原评价 `--prior-reviews` 和仓库外 `--output`。输出目录权限700，文件600；拒绝覆盖已有评审。读取现有 Publication 锁、校验提交与内容哈希，遇到 pending 拒绝，不恢复、不注册、不写业务数据。分析期间禁用网络、子进程和生产写入，并限制玩家文件范围。

Authority 复用现有 Catalog Builder，来源为当前完整 Wahlap 官方国行列表和与公开 manifest 哈希一致的元数据，去除账号 `isPlayed` 标记。快照只用于评审，未激活生产；其 Revision 与公共 API Revision、Bot 输入哈希分别记录，不能混用。没有将旧 title 或 Agent identity 猜测绑定到 Bot canonical ID。

评审抽样从不变的原 Bot 多个入口输出中轮换选取，兼顾不同类型、歌曲、已玩/未记录及分差两端。JSON 保留各入口的全部原始输出与原排名；表格顺序只是审阅顺序，不能解释为新推荐排序。六维画像用原 V1 聚合函数，实际谱面指标和语义匹配诊断另列。

真实 Cohort 的身份及统计契约仍未完成，因此本轮全部 `unavailable`，M1/M2/M3 精确回退 M0。同一输出只评价一次，不要求从相同模型中选优；普通六维入口没有数值目标就留空，不生成 Daily/Progress/Stretch。M0 的旧指数也不是经本轮证明的个人成功率。

此表不是 A 优先尝试清单。没有完整专用证据时 A 组为空，保留至少50% Ready-Now 契约。未玩表示当前授权快照无记录，不等于从未演奏。单个玩家不能代表不同 Rating 人群；较大/较小分差不自动等于过高/过低目标。

## 旧评价与新评价

不修改或重新提交原185条已评价记录。只有原输入、输出和曝光精确关联才复用标签，目前0条。解析已评价案例 ID 中的歌曲/难度编号线索及现有显式别名，保守排除整个歌曲；这些线索只作排除，不作为复用评价或 Cohort 身份验证。未含数值线索的旧案例另列为未解决，不能保证与这些记录零重叠；不能用新案例 ID 冒充已完成跨数据去重。如果 Owner 识别到已审同一案例，可跳过，不再要求重复填写。

每个新案例只需填写总体合理性、目标高低、兴趣反馈及原因。兴趣、目标、能力分开；没有真实试打及未来结果，不生成 MAE、接受率或改善结论。人工评价待 Owner 填写，不以自动判断代填。
