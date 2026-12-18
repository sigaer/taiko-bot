"""Local daily reports from the two migration refs only. No runtime or network access."""

from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

REF = "refs/heads/migration/da2-postgresql"


def git(repo, *args):
    return subprocess.check_output(["/usr/bin/git", "-C", str(repo), *args], text=True).strip()


def daily(bot, viewer, destination):
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    day = now.date().isoformat()
    rows = [f"# Taiko DA2 日报 · {day}", f"生成时间为上海时间 {now:%H:%M}。仅核对本机迁移分支已提交记录。"]
    for repo, project in ((bot, "Bot #33"), (viewer, "Viewer #61")):
        commit = git(repo, "rev-parse", "--verify", REF)
        changes = git(repo, "log", "--since=" + day + "T00:00:00+08:00", "--format=%h %s", commit)
        rows.extend([f"## {project} · {commit}", changes or "今日暂无新提交。"])
    rows.extend(
        [
            "## 最近一次验收记录",
            "以下数据以记录内日期和运行编号为准。没有新证据时沿用原状态，不累计为今日迁移量。",
            git(bot, "show", REF + ":docs/da2-status.md"),
        ]
    )
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = destination / (day + ".md")
    tmp = path.with_suffix(".tmp-" + str(os.getpid()))
    with tmp.open("x") as f:
        f.write("\n\n".join(rows) + "\n")
    tmp.replace(path)


if __name__ == "__main__":
    daily(*map(Path, sys.argv[1:]))
