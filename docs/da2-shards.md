# DA2 分库导出与清单核验

2026-12-14，Bot #33。已核验 ADR-001 的来源清单，并用独立合成输入执行离线导出。此次分库工作没有访问生产 SQLite，真实业务分库导出数为 0。下表记录评审基线及按同样规模构造的测试数据，不计入生产迁移量。

| 来源 | 分库数 | 无业务表 | 清单字节数 | 清单记录 | 合成导出记录 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 推荐 | 93 | 3 | 464,629,760 | 5,933 | 5,933 |
| 练习证据 | 88 | 0 | 16,551,936 | 7,084 | 7,084 |

| 源表 | 有表的分库数 | 行数 | 作用域内主键 |
| --- | ---: | ---: | --- |
| batches | 90 | 282 | id |
| events | 90 | 5,425 | batch, action, type, source |
| bot_sheet_delivery | 88 | 176 | id |
| publication_head | 48 | 25 | id |
| prepared_pool | 48 | 25 | id |
| watch | 88 | 2,015 | chart |
| receipt | 88 | 140 | publication，sequence 另有唯一约束 |
| chart | 88 | 4,929 | publication, chart |

## 快照与顺序

- 从已授权、已封存的完整 SQLite 备份读取。若源有未合并的 WAL，应在获准取数时用 SQLite 一致性备份接口生成独立输入，并登记业务水位。不能从活跃库直接复制主文件或移除日志。适配器遇到 WAL、SHM、回滚日志、软链接、硬链接或读取时文件变化会拒绝该分区。独立文件的稳定性检查无法代替跨库冻结。
- 调用 `da2.shards.export_shard(path, family, scope_key)`。来源为 `portfolio` 或 `practice`。调用者从受控清单传入稳定的玩家键或来源键。评审序号仅用于计数，不能用作业务标识。校验包含 `integrity_check`、字段和键位、练习证据版本和校验和、登记序列、事件复合键及批次引用。
- `Shard.tables` 按源表短名提供 `(scope_key, source_rowid, *源字段)`，字段顺序见 `COLUMNS`。每个作用域单独保留源主键、空表、空分库、NULL 和原始文本。导出按 `rowid` 升序，不重新编号。现行八张表都有 rowid，遇到 WITHOUT ROWID 隔离。推荐批次及事件按原 rowid 回放，投递按 id，练习回执按 sequence。练习写入可能从新向旧遍历，所以回执物理顺序与业务序列需要同时保存。
- `source_sha256` 覆盖 SQLite 备份原字节。`digest` 覆盖版本、来源、作用域、表结构和逻辑行，按长度分帧。嵌套文本不重排，不以相同摘要合并不同玩家。`verify_coverage` 逐分区检查重复作用域、作用域错位、空库数、各表分库数及行数。汇总一致仍需对照同一水位的实名空间清单与逐分区摘要，防止漏掉来源后由另一个同规模来源顶替。

## 验证方式

在 Bot 仓库根目录运行以下命令。清单核验只读四份无玩家内容的 CSV。合成测试使用现行 `BatchStore` 和 `practice_evidence` 建表逻辑，覆盖历史表组合、缺口 rowid、逆序回执、校验和损坏、来源漂移和重复分区。

```bash
review=/mnt/data/DA2-ADR-001-Review
(cd "$review" && grep -E ' (sqlite_profile|shards|sql_entity_map|source_columns)\.csv$' SHA256SUMS | sha256sum -c -)
python3 -B - "$review" <<'PY'
from pathlib import Path
import sys
from da2.shards import audit_inventory
print(audit_inventory(Path(sys.argv[1])))
PY
python3 -B -m pytest -p no:cacheprovider -q tests/da2/test_shards.py
```

本轮四份清单的 SHA-256 校验通过，测试 11 项通过。真实逐源导出、原表与目标表逐列回读、推荐冻结内容、目标生命周期、奖励幂等及跨周结算仍需独立验收。
