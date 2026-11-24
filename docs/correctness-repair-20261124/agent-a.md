# A — Recommendation Contract

Native subagent A supplied the boundary design and regression matrix. Its tool set was empty; the lead executed all file changes and QA. Baseline Bot 38a47d8.

Problem: public `big_song` reached Core `SongStats`, which only exposes `daigouryoku`; changing the public name instead breaks Application projection. One Application mapper now normalizes command aliases and translates at each offline/center/client Core boundary. Public projection retains the seven existing bases. No ranking formula changes.

Changed: new Application recommendation_dimensions module; query and command adapters; three Bot score_calculator boundaries; center/client aliases; tests/correctness/run.py.

Validation (run with Viewer scripts/memory/run_qa.sh):
- `/opt/taiko-bot/current/bin/python -I tests/correctness/run.py --installed-core --dimensions-only`: PASS, 4 unittest methods with all seven bases, aliases and invalid values; actual installed Core 0.1.1 executes synthetic rankings and projection. Center/offline adapters execute with synthetic providers.
- Same command without `--installed-core`: PASS, source Core 0.1.2; includes client boundary.
- Host boundary tests compile the actual function AST to exclude import-time data IO; they are not live Bot/HTTP tests.

Evidence retained outside Git: `/var/tmp/taiko-correctness-20261124/evidence/a-installed.log`, `a-source.log`. Final lead integration must test combined A+B and Viewer contracts. No main merge, push, deployment or production writes.
