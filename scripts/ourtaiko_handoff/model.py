"""The handoff tables, defined once.

The DDL inside every migration file, the checked-in ``schema.sql`` and the DBML
diagram are all rendered from ``TABLES``; the exporter writes its columns in the
same order.  Run ``python -m scripts.ourtaiko_handoff.model`` after a change to
rewrite the two checked-in files (``--check`` only compares them).
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_SQL = Path(__file__).with_name("schema.sql")
DBML = ROOT / "docs" / "ourtaiko-handoff.dbml"
DEFAULT_SCHEMA = "taiko_bot"


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    note: str
    null: bool = True
    check: str = ""
    ref: str = ""  # "table.column"
    unique: bool = False


@dataclass(frozen=True)
class Table:
    name: str
    note: str
    key: tuple
    columns: tuple
    unique: tuple = ()  # further unique column groups
    index: tuple = ()  # plain indexes, one column group each

    @property
    def names(self):
        return tuple(column.name for column in self.columns)


COUNT = "integer"

TABLES = (
    Table(
        "song", "曲目。一行一首歌，编号稳定、不复用。", ("id",),
        (
            Column("id", "bigint", "taiko-bot 曲目编号。街机曲沿用街机曲目编号，非街机曲从 100000 起。", null=False),
            Column("ourtaiko_id", "text", "OurTaiko 曲目 ID（32 位十六进制）。空表示 OurTaiko 没有这首歌。", unique=True),
            Column("title", "text", "标题（中文区显示名）。", null=False),
            Column("title_jp", "text", "日文标题。"),
            Column("subtitle", "text", "副标题。"),
            Column("category", "text", "分类，如 流行音乐、动漫音乐、南梦宫原创音乐。"),
            Column("bpm", "text", "BPM。变速曲是区间，如 132-180，所以是文本。"),
            Column("arcade_status", "smallint", "国服街机状态：0 在架，1 已下架，2 街机没有。", null=False,
                   check="arcade_status BETWEEN 0 AND 2"),
        ),
    ),
    Table(
        "chart", "谱面。一首歌的一个难度的一侧。", ("id",),
        (
            Column("id", "bigint", "taiko-bot 谱面编号。", null=False),
            Column("song_id", "bigint", "所属曲目。", null=False, ref="song.id"),
            Column("course", "smallint", "难度：1 简单，2 普通，3 困难，4 鬼，5 里。", null=False,
                   check="course BETWEEN 1 AND 5"),
            Column("side", "text", "single 单人谱；p1、p2 双打谱的两侧。", null=False,
                   check="side IN ('single','p1','p2')"),
            Column("stars", "smallint", "星级 1-10。", null=False, check="stars BETWEEN 1 AND 10"),
            Column("notes", COUNT, "音符数。只有单人谱有，未知为空。"),
            Column("rating_constant", "numeric", "taiko-bot 自算的定数。只有单人谱有，未定为空。"),
            Column("ourtaiko_difficulty_id", "integer",
                   "OurTaiko 难度 ID（曲目 difficulties[].id）。空表示 OurTaiko 没有这个难度。", unique=True),
        ),
        unique=(("song_id", "course", "side"),),
    ),
    Table(
        "song_external_id", "曲目在其他体系里的编号，多对一指向曲目。", ("namespace", "external_id"),
        (
            Column("namespace", "text",
                   "legacy 曾用的旧曲目编号（原始成绩里可能出现）；nijiiro ニジイロ版曲目编号；official 官方曲目代号。",
                   null=False, check="namespace IN ('legacy','nijiiro','official')"),
            Column("external_id", "text", "该体系里的编号。", null=False),
            Column("song_id", "bigint", "对应的曲目。", null=False, ref="song.id"),
        ),
        index=(("song_id",),),
    ),
    Table(
        "player", "成绩账号。一行一个游戏账号，不是 OurTaiko 用户。", ("id",),
        (
            Column("id", "text", "账号标识：国服是鼓众广场 ID，海外是 Hiroba 太鼓番，手动账号是 taiko-bot 生成的编号。",
                   null=False),
            Column("kind", "text", "real 游戏账号；manual 玩家手动录入的账号。", null=False,
                   check="kind IN ('real','manual')"),
            Column("region", "text", "cn 国服，overseas 海外，unknown 未知。", null=False,
                   check="region IN ('cn','overseas','unknown')"),
            Column("data_source", "text", "成绩取得方式：wahlap、hiroba、manual、legacy（早期导入）。未记录为空。"),
            Column("ourtaiko_user_id", "text", "账号归属的 OurTaiko 用户。空表示尚未认领；一个用户可以有多个账号。"),
        ),
        index=(("ourtaiko_user_id",),),
    ),
    Table(
        "chart_score", "当前成绩。一个账号在一张谱面上的最好成绩与累计次数。", ("player_id", "chart_id"),
        (
            Column("player_id", "text", "成绩账号。", null=False, ref="player.id"),
            Column("chart_id", "bigint", "谱面。", null=False, ref="chart.id"),
            Column("crown", "smallint", "皇冠：0 未通关，1 通关，2 全连，3 全良。", null=False,
                   check="crown BETWEEN 0 AND 3"),
            Column("best_score_rank", "smallint", "最高评价徽章：2 白，3 铜，4 银，5 金，6 粉，7 紫，8 彩虹；0 和 1 表示没有徽章。"),
            Column("high_score", COUNT, "最高分。"),
            Column("good_cnt", COUNT, "最高分那次的良数。"),
            Column("ok_cnt", COUNT, "最高分那次的可数。"),
            Column("ng_cnt", COUNT, "最高分那次的不可数。"),
            Column("combo_cnt", COUNT, "最高分那次的最大连段。"),
            Column("pound_cnt", COUNT, "最高分那次的连打数。"),
            Column("stage_cnt", COUNT, "累计游玩次数。"),
            Column("clear_cnt", COUNT, "累计通关次数。Hiroba 账号不提供次数，以 crown 为准。"),
            Column("full_combo_cnt", COUNT, "累计全连次数。"),
            Column("dondaful_combo_cnt", COUNT, "累计全良次数。"),
            Column("highscore_at", "timestamp", "取得最高分的时间。来源未带时区，taiko-bot 按 Asia/Shanghai 解读。"),
            Column("updated_at", "timestamp", "这条成绩最近一次变化的时间，时区同上。"),
        ),
        index=(("chart_id",),),
    ),
)

BY_NAME = {table.name: table for table in TABLES}


def check_schema(schema):
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema):
        raise ValueError("schema must be a plain lower-case identifier")
    return schema


def literal(text):
    return "'" + text.replace("'", "''") + "'"


def ddl(schema=DEFAULT_SCHEMA):
    """Idempotent DDL for all tables, with their comments."""
    check_schema(schema)
    out = []
    for table in TABLES:
        lines = []
        for column in table.columns:
            parts = [column.name, column.type]
            if not column.null:
                parts.append("NOT NULL")
            if column.unique:
                parts.append("UNIQUE")
            if column.ref:
                target, target_column = column.ref.split(".")
                parts.append(f"REFERENCES {schema}.{target}({target_column})")
            if column.check:
                parts.append(f"CHECK ({column.check})")
            lines.append("    " + " ".join(parts))
        lines.append(f"    PRIMARY KEY ({', '.join(table.key)})")
        lines.extend(f"    UNIQUE ({', '.join(group)})" for group in table.unique)
        out.append(f"CREATE TABLE IF NOT EXISTS {schema}.{table.name} (\n" + ",\n".join(lines) + "\n);")
        for group in table.index:
            out.append(f"CREATE INDEX IF NOT EXISTS {table.name}_{'_'.join(group)}_idx "
                       f"ON {schema}.{table.name} ({', '.join(group)});")
        out.append(f"COMMENT ON TABLE {schema}.{table.name} IS {literal(table.note)};")
        out.extend(f"COMMENT ON COLUMN {schema}.{table.name}.{column.name} IS {literal(column.note)};"
                   for column in table.columns)
        out.append("")
    return "\n".join(out)


def dbml():
    def quoted(text):
        return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"

    out = ["// taiko-bot 交给 OurTaiko 的曲库与成绩表。",
           "// 由 scripts/ourtaiko_handoff/model.py 生成，不要手改。", ""]
    refs = []
    for table in TABLES:
        out.append(f"Table {table.name} {{")
        for column in table.columns:
            settings = []
            if table.key == (column.name,):
                settings.append("pk")
            if not column.null:
                settings.append("not null")
            if column.unique:
                settings.append("unique")
            settings.append(f"note: {quoted(column.note)}")
            out.append(f"  {column.name} {column.type} [{', '.join(settings)}]")
            if column.ref:
                refs.append(f"Ref: {table.name}.{column.name} > {column.ref}")
        indexes = []
        if len(table.key) > 1:
            indexes.append(f"    ({', '.join(table.key)}) [pk]")
        indexes.extend(f"    ({', '.join(group)}) [unique]" for group in table.unique)
        indexes.extend(f"    ({', '.join(group)})" for group in table.index)
        if indexes:
            out.extend(["", "  indexes {", *indexes, "  }"])
        out.extend(["", f"  Note: {quoted(table.note)}", "}", ""])
    out.extend(refs)
    return "\n".join(out) + "\n"


def rendered():
    header = ("-- taiko-bot 交给 OurTaiko 的曲库与成绩表。\n"
              "-- 由 scripts/ourtaiko_handoff/model.py 生成，不要手改；迁移文件里自带同一份建表语句。\n\n"
              f"CREATE SCHEMA IF NOT EXISTS {DEFAULT_SCHEMA};\n\n")
    return {SCHEMA_SQL: header + ddl(), DBML: dbml()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail when a checked-in file is stale")
    args = parser.parse_args()
    stale = []
    for path, text in rendered().items():
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        stale.append(path)
        if not args.check:
            path.write_text(text, encoding="utf-8")
    for path in stale:
        print(("stale: " if args.check else "wrote: ") + str(path.relative_to(ROOT)))
    sys.exit(1 if args.check and stale else 0)


if __name__ == "__main__":
    main()
