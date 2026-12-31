"""One read-only computation for the Viewer. No caller-supplied code or file paths."""
from contextlib import contextmanager, redirect_stdout
import io
import json
import os
import pwd
import re
import signal
import socket
import struct
import sys

from .production import settings
from .resident import check_identity
from .viewer_charts import player_id
from taiko_bot.viewer_presentation import viewer_scope


def render(args):
    from taiko_bot.offline import viewer
    user, kind, number, *options = args
    if not user.isascii() or not user.isdecimal() or not 1 <= int(number) <= 9999:
        raise ValueError("invalid chart")
    user, page = player_id(user), int(number)
    if kind == "star":
        star, = options
        result = viewer.render_star_progress_image_bytes(user, int(star), page=page)
    elif kind == "constant":
        mode, key = options
        fn = {"pass": viewer.render_pass_progress_image_bytes,
              "comprehensive": viewer.render_progress_image_bytes}[mode]
        result = fn(user, key, page=page)
    elif kind == "dani":
        version, grade = options
        from taiko_bot.runtime.player.center.progress_support.dani_progress import _parser_service
        if grade not in _parser_service()._load_grade_index(version):
            raise ValueError("grade missing from published catalog")
        result = viewer.render_dani_progress_image_bytes(user, grade, version=version, explicit_version=True)
    elif kind == "named":
        name, = options
        result = viewer.render_progress_image_bytes_by_list(user, name, page=page)
    else:
        raise ValueError("unknown chart")
    return result.getvalue() if hasattr(result, "getvalue") else result


@contextmanager
def _fast_png():
    """The Viewer sends these images as JPEG, so the PNG is only a lossless hand-over.

    Renderers ask for optimize=True or level 6, which is up to a second per image.
    """
    from PIL import Image
    original = Image.Image.save

    def save(self, fp, format=None, **params):
        if str(format).upper() == "PNG":
            params.pop("optimize", None)
            params["compress_level"] = 1
        return original(self, fp, format, **params)

    Image.Image.save = save
    try:
        yield
    finally:
        Image.Image.save = original


def portfolio(args):
    from taiko_bot.portfolio.viewer_contract import snapshot
    from taiko_bot.portfolio.viewer_read import ViewerReader, ViewerReadError
    user, *action = args
    if action and (len(action) != 2 or not re.fullmatch("[a-f0-9]{32}", action[0])
                   or not re.fullmatch("[a-f0-9]{64}", action[1])):
        raise ValueError("invalid action")
    reader = ViewerReader("/nonexistent/da2", "/nonexistent/da2", "/nonexistent/da2/songs")

    def authorize():
        check_identity("worker")

    try:
        if action:
            value = reader.read(user, authorize, batch_id=action[0], action_id=action[1], evidence=True)
        else:
            value = snapshot(reader.read(user, authorize))
        return {"status": 200, "result": value}
    except ViewerReadError as error:
        return {"status": error.status}


def read_dress(data, stream):
    size = data.get("myDonBytes", 0)
    if type(size) is not int or not 0 <= size <= 192 * 1024:
        raise ValueError("invalid dress size")
    if not size:
        return None
    args = data["args"]
    if (data["kind"] != "chart" or not isinstance(args, list) or len(args) < 3
            or args[1] != "my-don" or not re.fullmatch(r"[0-9]{10,14}", args[0])):
        raise ValueError("unexpected dress")
    raw = stream.read(size)
    if len(raw) != size:
        raise ValueError("incomplete dress")
    from taiko_bot.runtime.player.center.hiroba.artwork import decode_image
    return decode_image(raw, dress=True)


def compute(kind, args, *, dress=None):
    if not isinstance(args, list) or not all(isinstance(v, str) and len(v) <= 256 for v in args):
        raise ValueError("invalid arguments")
    with redirect_stdout(io.StringIO()):
        if kind == "chart":
            from .viewer_charts import render_chart
            if len(args) > 1 and args[1] in ("best", "trend", "recommend", "cloud"):
                with _fast_png():
                    return render_chart(args)
            # My Don and random B20 reach the browser as the PNG rendered here.
            return render_chart(args, dress=dress)
        if kind == "progress":
            with _fast_png():
                return render(args)
        if kind == "progress-options":
            from .viewer_progress import progress_options
            if args:
                raise ValueError("unexpected progress arguments")
            payload = progress_options()
        elif kind == "merged":
            from .merged_source import merged_source
            payload = merged_source(args)
        elif kind == "developer":
            from .developer_analysis import analyze
            payload = analyze(args)
        elif kind == "my-don-titles":
            from .viewer_charts import my_don_titles
            payload = my_don_titles(args)
        elif kind == "recommendation-tool":
            from .viewer_charts import recommendation_tool
            with _fast_png():
                payload = recommendation_tool(args)
        elif kind == "portfolio":
            payload = portfolio(args)
        elif kind == "growth":
            from taiko_bot.offline.growth_compute import compute_growth
            cmd, user_flag, user, mode_flag, mode, limit_flag, limit = args
            if (cmd, user_flag, mode_flag, limit_flag) != ("growth", "--user", "--data-mode", "--limit"):
                raise ValueError("invalid flags")
            payload = compute_growth(player_id(user), data_mode=mode, limit=max(1, min(10, int(limit))))
        elif kind == "recommendation":
            from taiko_bot.offline import recommendation_intelligence as api
            spec = api._parser().parse_args(args)
            if not re.fullmatch("[A-Za-z0-9_-]{1,128}", spec.user_id):
                raise ValueError("invalid source")
            if spec.command == "rating":
                payload = api.build_player_rating_intelligence(spec.user_id)
            elif spec.command == "ordinary":
                payload = api.build_ordinary_recommendation_intelligence(
                    spec.user_id, basis=spec.basis, limit=max(1, min(50, spec.limit)))
            else:
                payload = api.build_target_recommendation_intelligence(
                    spec.user_id, target=spec.target, limit=max(1, min(50, spec.limit)), star_filter=spec.star)
        else:
            raise ValueError("unknown computation")
    return json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()


def main():
    signal.alarm(120)
    check_identity("worker")
    with socket.socket(fileno=os.dup(0)) as sock:
        _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != pwd.getpwnam("taiko-viewer").pw_uid or sock.getsockname() != "/run/taiko-da2-compute.sock":
            raise ValueError("invalid peer")
    line = sys.stdin.buffer.readline(8193)
    if len(line) > 8192 or not line.endswith(b"\n"):
        raise ValueError("invalid frame")
    data = json.loads(line)
    _, run, _, pin = settings()
    if data.get("run") != run or data.get("pin") != pin:
        raise ValueError("incorrect run")
    with viewer_scope(data["kind"], data.get("region", "cn"), data.get("locale", "zh")):
        payload = compute(data["kind"], data["args"], dress=read_dress(data, sys.stdin.buffer))
    if not payload or len(payload) > 30 * 1024**2:
        raise ValueError("invalid response size")
    sys.stdout.buffer.write(len(payload).to_bytes(4, "big") + payload)
