"""Start an installed DA2 package under the service account, without user paths."""
import os
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
live_bot = (not sys.argv[1:] and os.environ.get("TAIKO_DA2_MODE") == "production"
            and os.environ.get("TAIKO_DA2_SERVICE") == "bot"
            and os.environ.get("TAIKO_MESSAGE_MODE") == "live")
if not sys.flags.isolated or (os.geteuid() == 0 and not live_bot) or not (BASE / "bot/da2/ops/resident.py").is_file():
    raise SystemExit(78)
sys.path[:0] = [str(BASE / part) for part in ("bot", "lib", "ops")]
from legacy_guard import guard
sys.addaudithook(guard)
if sys.argv[1:] == ["read"]:
    from da2.ops.read_worker import main
    sys.argv = ["read", "--scope", "taiko-full", "--apply"]
    sys.exit(main())
if sys.argv[1:] == ["compute"]:
    from da2.ops.compute_worker import main
    os.chdir(os.environ["TAIKO_RUNTIME_ROOT"])
    try:
        sys.exit(main())
    except Exception as exc:
        import traceback
        frames = traceback.extract_tb(exc.__traceback__)[-8:]
        print(type(exc).__name__, [(Path(f.filename).name,f.lineno) for f in frames], file=sys.stderr)
        sys.exit(1)
if sys.argv[1:]:
    raise SystemExit(64)
from da2.ops.resident import main
root = Path(os.environ["TAIKO_RUNTIME_ROOT"])
root.mkdir(mode=0o700, exist_ok=True)
os.chdir(root)
main()
