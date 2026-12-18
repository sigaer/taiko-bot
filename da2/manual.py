"""Manual-account grants share a commit with the corresponding score head."""
import json
import os
from pathlib import Path
import re
from secrets import compare_digest
from uuid import uuid4

from psycopg2.extras import Json
from taiko_store import PublicationStore

from . import runtime


def verify_actor(actor):
    if actor["kind"] == "bot":
        expected = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "taiko-service-token").read_bytes().strip()
        if not expected or not compare_digest(expected, actor["credential"].encode()):
            raise PermissionError("invalid bot credential")
        return dict(kind="bot", identityKey=actor["identityKey"])
    if actor["kind"] != "viewer" or not actor.get("credential"):
        raise PermissionError("invalid viewer credential")
    return actor


def command(cur, op, actor, sid, args):
    cur.execute("SELECT score.manual_command(%s,%s,%s,%s)",
                (op, Json(verify_actor(actor)), sid, Json(args)))
    return cur.fetchone()[0]


class Replay(Exception):
    pass


def begin(repo, request):
    op = request.get("operation", "edit")
    if op not in ("create", "edit", "rename"):
        raise ValueError("invalid manual operation")
    result = command(repo.cursor, op, request["manual"], repo.identity, request.get("args", {}))
    if result.get("replay"):
        raise Replay(result)
    return result["origin"]


def dispatch(body):
    op, actor = body["operation"], body["manual"]
    sid = body.get("taikoId")
    args = body.get("args", {})
    args.setdefault("operationId", uuid4().hex)
    if op in ("resolve", "issue", "claim", "detach", "visibility"):
        with runtime.session("score") as cur:
            return command(cur, op, actor, sid, args)
    if op not in ("create", "delete") or not re.fullmatch(r"98[0-9]{16}", sid):
        raise ValueError("invalid manual source")
    if op == "delete":
        if args.get("confirmed") is not True:
            raise ValueError("missing confirmation")
        with runtime.session("score") as cur:
            prior = command(cur, "lookup-delete", actor, sid, {})
            if prior.get("replay"):
                return prior
    store = PublicationStore("/tmp/da2/userdata", sid)
    store.repository.viewer_owner = dict(manual=actor, operation="create" if op == "create" else "edit", args=args)
    try:
        with store.exclusive():
            if op == "create":
                blank = body["blank"]
                if (blank["profile"]["userid"] != sid or blank["songs"] or blank["_meta"]["source"] != "manual"
                        or blank["profile"]["mydon_name"] != args["nickname"]):
                    raise ValueError("invalid draft")
                store.commit({"current": json.dumps(blank, ensure_ascii=False, indent=4).encode()},
                             transaction_id=args["operationId"])
                return dict(ok=True, taikoId=sid)
            view = store.view()
            args.update(backup=uuid4().hex, commitId=view["commitId"])
            receipt = command(store.repository.cursor, op, actor, sid, args)
            # Prior objects and commits remain available for recovery.
            store.commit({key: None for key in view["files"]}, transaction_id=args["operationId"])
            return receipt
    except Replay as replay:
        return replay.args[0]


def response(error):
    status, message = {
        'P0400': (400, '手动账号标识无效'),
        'P0401': (400, '认领码错误、已过期或已使用'),
        'P0403': (403, '该手动账号不属于当前身份'),
        'P0404': (400, '当前没有可操作的手动账号'),
        'P0409': (409, '创建请求内容已变化'),
        'P0410': (409, '该账号已被其他 viewer 用户持有'),
        'P0411': (409, '该账号已被其他 bot 身份持有'),
        'P0413': (409, '绑定账号数量已达上限'),
        'P0412': (409, '这是最后一个持有端，请使用永久删除并二次确认'),
    }.get(getattr(error, 'pgcode', None), (503, '手动账号服务暂不可用'))
    return dict(ok=False, status=status, message=message)
