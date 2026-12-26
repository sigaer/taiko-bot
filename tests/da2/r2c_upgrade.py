"""Disposable main -> R2 -> main -> R2 rehearsal. No connection arguments.

DA2_PG_BIN=/path/to/pg16/bin python -IB tests/da2/r2c_upgrade.py
Root only for the same private mount/network isolation as acceptance_cluster.py.
"""
from argparse import ArgumentParser
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
MAIN = "7aa8c76a33b20995c3b304ce87889216bb20e83f"
ROUND2 = "75a11b2e8a744ae8d4747c679b8f0b3a68f9d6e7"
STAGE = Path(__file__).with_name("r2c_upgrade_stage.py").resolve()
PG_PORT = "56947"
DATABASE = "da2_r2c_test"
CLUSTER = "r2c-upgrade"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=180, **kwargs)


def isolate():
    if not __debug__ or os.geteuid() != 0:
        raise RuntimeError("root and enabled assertions required for private namespaces")
    if "R2C_REHEARSAL" not in os.environ:
        clean = dict(R2C_REHEARSAL="1", LANG="C.UTF-8", PATH="/usr/sbin:/usr/bin:/bin",
                     DA2_PG_BIN=os.environ["DA2_PG_BIN"])
        os.execve("/usr/bin/unshare", ["unshare", "--mount", "--net", "--propagation", "private",
                  sys.executable, "-IB", *sys.argv], clean)
    for ns in ("mnt", "net"):
        assert os.readlink("/proc/self/ns/" + ns) != os.readlink("/proc/1/ns/" + ns)
    for target in ("/run", "/opt/taiko-da2", "/home/sigaer/taiko", "/home/sigaer/.taiko-owner-review", "/etc/taiko-da2"):
        if Path(target).is_dir():
            run("mount", "-t", "tmpfs", "-o", "size=8m,mode=0700", "tmpfs", target)
    for config in ("/etc/taiko-runtime.env", "/etc/taiko-viewer.env"):
        if Path(config).is_file():
            run("mount", "--bind", "/dev/null", config)
    os.umask(0o077)


@contextmanager
def cluster():
    tools = Path(os.environ["DA2_PG_BIN"]).resolve(strict=True)
    with TemporaryDirectory(prefix="r2c-qa.", dir="/var/tmp") as work, \
            TemporaryDirectory(prefix="r2c-pg.", dir="/var/tmp") as pg:
        os.chown(pg, 65534, 65534)

        def program(name, *args):
            run("setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "--no-new-privs",
                tools / name, *args, cwd=pg, stdout=subprocess.DEVNULL)

        program("initdb", "-U", "taiko_db_admin", "-D", "db", "--auth-local=peer",
                "--auth-host=reject", "--no-locale", "-E", "UTF8")
        data = Path(pg, "db")
        assert (data / "PG_VERSION").read_text().strip() == "16"
        (data / "pg_hba.conf").write_text(
            "local all taiko_db_admin peer map=r2c\nlocal all all scram-sha-256\n")
        (data / "pg_ident.conf").write_text("r2c root taiko_db_admin\n")
        try:
            program("pg_ctl", "-D", "db", "-l", "lab.log", "-o",
                    f"-k {pg} -p {PG_PORT} -c listen_addresses= -c cluster_name={CLUSTER} "
                    "-c max_connections=112", "-w", "start")
            run(tools / "createdb", "-h", pg, "-p", PG_PORT, "-U", "taiko_db_admin", DATABASE)
            yield Path(work), pg, tools
        finally:
            if (data / "postmaster.pid").exists():
                program("pg_ctl", "-D", "db", "-m", "fast", "-w", "stop")


def export_main(old, ref):
    assert re.fullmatch("[a-f0-9]{40}", ref)
    old.mkdir()
    paths = ("da2", "maintenance", "taiko_bot", "taiko_store", "taiko_runtime", "taiko_runtime_init.py",
             "scripts", "feature_handler", "packages", "tests", "pyproject.toml", "config")
    with subprocess.Popen(["git", "archive", ref, *paths], cwd=ROOT, stdout=subprocess.PIPE) as p:
        run("tar", "-x", "-C", old, stdin=p.stdout)
        assert p.wait(timeout=30) == 0


def guarded(source, root, old):
    """Run only the digest-checked copy, inside the fresh network/mount namespaces."""
    if source.resolve() != source.absolute() or not source.is_relative_to("/var/tmp"):
        raise ValueError("use an absolute temporary staging path")
    from maintenance.da2 import makina_rollback
    scratch = root / "rollback"
    verified = makina_rollback.verify(source)
    shutil.copytree(source, scratch)
    tree = scratch / "bot"
    for part in (scratch / makina_rollback.ARCHIVE, scratch / makina_rollback.STATEMENT,
                 tree / makina_rollback.EVIDENCE, tree / makina_rollback.IDENTITY, tree / makina_rollback.ADAPTER,
                 tree / makina_rollback.DELTA, tree / makina_rollback.ADDRESS, tree / makina_rollback.RECIPIENT,
                 tree / "taiko_bot/services/sync_dispatch_server.py",
                 tree / "taiko_bot/makina/engine.py",
                 tree / "taiko_bot/makina/ledger.py"):
        before = part.read_bytes()
        part.write_bytes(before + b"#tamper")
        try:
            makina_rollback.verify(scratch)
        except ValueError:
            pass
        else:
            raise AssertionError("tampered package accepted")
        part.write_bytes(before)
    for part, altered in ((tree, 0o700), (tree / "da2", 0o775),
                          (tree / makina_rollback.IDENTITY, 0o600)):
        original = part.stat().st_mode & 0o777
        part.chmod(altered)
        try:
            makina_rollback.verify(scratch)
        except ValueError as exc:
            assert "permissions" in str(exc)
        else:
            raise AssertionError("unsafe or unreadable staged permissions accepted")
        part.chmod(original)
    assert makina_rollback.verify(scratch) == verified
    print("Rejected tampered zip / manifest / permissions / overlaid and unchanged modules")
    print("Verified guarded program", verified["bot"]["sha256"], flush=True)
    # Synthetic fixtures are from main, not imported from the active candidate.
    shutil.copytree(old / "tests/makina", tree / "tests/makina")
    return tree


def staged_bot(root, source, expected):
    """Keep the installed candidate and its QA-only fixtures in separate trees."""
    from maintenance.da2.makina_rollback import inventory, tree_hash
    if (source.name != "bot" or not source.is_relative_to("/var/tmp") or
            source.resolve(strict=True) != source or source.parent.stat().st_mode & 0o077):
        raise ValueError("use an isolated temporary Bot under a private /var/tmp directory")
    files = inventory(source)
    if not re.fullmatch("[0-9a-f]{64}", expected) or tree_hash(files) != expected:
        raise ValueError("candidate package digest mismatch")
    tree = root / "staged" / "bot"
    shutil.copytree(source, tree, symlinks=True)
    assert inventory(tree) == files
    shutil.copytree(ROOT / "tests/makina", tree.parent / "tests/makina")
    print("Verified candidate program", expected, flush=True)
    return tree


def environment(root, pg, tools, anchor):
    """Build a clean child environment, with no service or production secrets."""
    env = dict(LANG="C.UTF-8", PATH=os.environ["PATH"], HOME=str(root), TMPDIR=str(root),
               QA_RUN_TMPDIR=str(root), QA_EVIDENCE_DIR=str(root), R2C_SOCKET=pg,
               R2C_PORT=PG_PORT, R2C_DATABASE=DATABASE, R2C_CLUSTER=CLUSTER,
               R2C_RUN=str(uuid4()), R2C_FOREIGN=str(uuid4()), R2C_PARTIAL=str(uuid4()),
               R2C_ARCHIVE=str(uuid4()), R2C_TOOLS=str(tools), R2C_START=str(anchor),
               CREDENTIALS_DIRECTORY=str(root / "secrets"), TAIKO_RUNTIME_ENV_FILE=str(root / "none"),
               TAIKO_CENTER_ROOT=str(root / "center"), TAIKO_USERDATA_DIR=str(root / "synthetic"))
    (root / "secrets").mkdir()
    (root / "center").mkdir()
    return env


def main():
    parser = ArgumentParser(allow_abbrev=False)
    parser.add_argument("--main", default=MAIN, help="full, locally available main commit")
    parser.add_argument("--artifact", nargs=2, metavar=("BOT", "SHA256"),
                        help="test the exact staged candidate with the independently verified digest")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--guarded", type=Path, help="temporary staged fallback package (checks duplicate handling)")
    choice.add_argument("--probe-legacy", action="store_true", help="negative control, fails on old duplicate credit")
    choice.add_argument("--probe-deletion", action="store_true", help="negative control, fails on old deleted-score credit")
    args = parser.parse_args()
    isolate()
    with cluster() as (root, pg, tools):
        sys.path.insert(0, str(ROOT))
        from taiko_bot.makina.release_calendar import ANCHOR
        old = root / "main"
        export_main(old, args.main)
        candidate = staged_bot(root, Path(args.artifact[0]), args.artifact[1]) if args.artifact else ROOT
        fallback = guarded(args.guarded, root, old) if args.guarded else old
        module = Path("da2/slim/repository.py")
        baseline = root / "round2" / module
        baseline.parent.mkdir(parents=True)
        baseline.write_bytes(run("git", "show", f"{ROUND2}:{module}", cwd=ROOT, stdout=subprocess.PIPE).stdout)
        env = environment(root, pg, tools, ANCHOR)

        def step(tree, phase, *params):
            label = "main" if tree == old else "candidate" if tree == candidate else "guarded main"
            print(label, phase, *params, flush=True)
            child = dict(env, R2C_STAGED_BOT="1") if args.artifact and tree == candidate else env
            run(sys.executable, "-IB", STAGE, phase, *params, env=child, cwd=tree)

        print("Main baseline", args.main, flush=True)
        step(old, "init")
        for phase, tree in (("baseline", old), ("candidate", candidate),
                            ("rollback", fallback), ("restored", candidate)):
            if phase == "rollback" and (args.guarded or args.probe_legacy or args.probe_deletion):
                env["R2C_PROBE"] = "guarded" if args.guarded else "deletion" if args.probe_deletion else "duplicate"
            if phase in ("candidate", "restored"):
                step(tree, "upgrade", phase)
            if phase in ("baseline", "candidate"):
                step(tree, "pool")
            step(tree, "journey", phase, "postgres")
            step(tree, "journey", phase, "sqlite")
            if phase == "candidate":
                step(tree, "policies")
        step(candidate, "summary")
        if args.artifact:
            from maintenance.da2.makina_rollback import inventory, tree_hash
            assert tree_hash(inventory(candidate)) == args.artifact[1]
    print("PASS. Temporary cluster, credentials, data, dump and source archive removed.")


if __name__ == "__main__":
    main()
