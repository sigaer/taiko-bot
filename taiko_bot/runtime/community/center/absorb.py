"""太鼓技术吸取 for the official QQ bot.

The member list API is limited to approved bots, so the pool is built from the
people seen talking in a group during the last 30 days, the same window the
OneBot plugin applies to its member list. Only an openid, a display name and
the day of the last message are kept; message content is never stored.
"""
import asyncio
from datetime import date, datetime, timedelta
from io import BytesIO
import hashlib
import random
import re
from zoneinfo import ZoneInfo

import httpx
from PIL import Image
from nonebot import get_driver, logger, on_message
from nonebot.adapters import Bot, Event
from nonebot.adapters.qq import Message, MessageSegment
from nonebot.adapters.qq.event import GroupMemberRemoveEvent, GroupMessageCreateEvent
from nonebot.matcher import Matcher
from nonebot.message import event_preprocessor
from nonebot.rule import Rule

from da2.groupmate import dump_official, load_official
from taiko_bot.runtime.center_markdown_media import cache_markdown_image_url
from taiko_bot.runtime.qq_images import build_qq_image_reply

from .compat import extract_plain_text

ACTIVE_DAYS = 30
HIT_PERCENT = 50  # taiko_he of the OneBot plugin
FLUSH_SECONDS = 900
POOL_SHOWN = 80
PERSISTENT = "persistent"
DEFAULT_AVATAR = "acef72340ac0e914090bd35799f5594e"
UNAVAILABLE = "太鼓技术吸取暂时不可用，请稍后再试。"

ABSORB = re.compile(r"^太鼓技术吸取(?:\s*[@＠].*)?$", re.S)
COMMANDS = {
    "开启太鼓技术吸取功能": "enable",
    "关闭太鼓技术吸取功能": "disable",
    "重置太鼓技术吸取记录": "reset",
    "太鼓技术吸取保护": "protect",
    "解除太鼓技术吸取保护": "unprotect",
    "查看太鼓技术吸取保护名单": "protected",
    "太鼓技术吸取记录": "record",
    "技术吸取记录": "record",
}
PATTERNS = (ABSORB, *(re.compile(f"^{name}$") for name in COMMANDS))


def today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def clean(name):
    """A nickname is untrusted: keep it on one line and out of Markdown."""
    name = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]+", " ", str(name or "")).strip()
    return name.translate(str.maketrans("<>[]()*_`~#|\\!", "＜＞［］（）＊＿｀～＃｜＼！"))[:32] or "群友"


class Group:
    def __init__(self, openid):
        self.openid = openid
        self.loaded = self.dirty = False
        self.enabled = True
        self.protect = {}  # openid -> name
        self.members = {}  # openid -> [name, ISO day of the last message]
        self.day, self.out, self.got = "", {}, {}
        self.lock = asyncio.Lock()

    def state(self):
        return {"enabled": self.enabled, "protect": self.protect, "members": self.members}

    async def load(self):
        """Nothing is written before a successful read, so an outage cannot erase a group."""
        async with self.lock:
            day = today().isoformat()
            if not self.loaded:
                async with _database:
                    saved = await asyncio.to_thread(load_official, self.openid, PERSISTENT)
                self.enabled = saved.get("enabled", True)
                self.protect = saved.get("protect", {})
                self.members = saved.get("members", {})
                self.loaded = True
            if self.day != day:
                async with _database:
                    saved = await asyncio.to_thread(load_official, self.openid, day)
                self.out, self.got = saved.get("out", {}), saved.get("got", {})
                self.day = day
        return self

    def seen(self, openid, name):
        day = today().isoformat()
        if self.members.get(openid) != [name, day]:
            self.members[openid] = [name, day]
            self.dirty = True

    def leave(self, openid):
        if self.members.pop(openid, None):
            self.dirty = True

    def active_members(self):
        oldest = (today() - timedelta(days=ACTIVE_DAYS)).isoformat()
        rows = [(openid, name, day) for openid, (name, day) in self.members.items()
                if day > oldest]
        return sorted(rows, key=lambda row: row[2], reverse=True)

    def pool(self):
        return [row for row in self.active_members() if row[0] not in self.protect]

    async def save(self):
        async with self.lock:
            oldest = (today() - timedelta(days=ACTIVE_DAYS)).isoformat()
            self.members = {k: v for k, v in self.members.items() if v[1] > oldest}
            self.dirty = False
            try:
                async with _database:
                    await asyncio.to_thread(dump_official, self.openid, PERSISTENT, _copy(self.state()))
            except BaseException:
                self.dirty = True
                raise

    async def count(self, source, target):
        async with self.lock:
            self.out[source] = self.out.get(source, 0) + 1
            self.got[target] = self.got.get(target, 0) + 1
            await self._save_day()

    async def reset(self):
        async with self.lock:
            self.out, self.got = {}, {}
            await self._save_day()

    async def _save_day(self):
        async with _database:
            await asyncio.to_thread(dump_official, self.openid, self.day,
                                    _copy({"out": self.out, "got": self.got}))


def _copy(payload):
    # The writer thread must not iterate dictionaries the event loop changes.
    return {key: dict(value) if isinstance(value, dict) else value for key, value in payload.items()}


_groups: dict[str, Group] = {}
_tasks: set[asyncio.Task] = set()
_database = asyncio.Semaphore(2)
_flusher = None


def group_of(openid):
    return _groups.setdefault(openid, Group(openid))


def _background(work):
    task = asyncio.create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def flush():
    for group in [g for g in _groups.values() if g.loaded and g.dirty]:
        try:
            await group.save()
        except Exception as error:
            logger.warning("技术吸取名单保存失败: {}", type(error).__name__)


async def _flush_later():
    global _flusher
    await asyncio.sleep(FLUSH_SECONDS)
    _flusher = None
    await flush()


def _schedule_flush():
    global _flusher
    if _flusher is None:
        _flusher = _background(_flush_later())


async def _record(openid, action, *args):
    try:
        group = await group_of(openid).load()
    except Exception as error:
        logger.warning("技术吸取名单读取失败: {}", type(error).__name__)
        return
    getattr(group, action)(*args)
    if group.dirty:
        _schedule_flush()


def display_name(event, openid, username):
    return clean(getattr(event, "_taiko_cards", {}).get(openid) or username)


@event_preprocessor
async def remember(event: Event):
    # Never delay or reject a dispatch: other commands depend on it.
    if isinstance(event, GroupMemberRemoveEvent):
        _background(_record(event.group_openid, "leave", event.member_openid))
    elif isinstance(event, GroupMessageCreateEvent) and not event.author.bot:
        openid = event.author.member_openid
        _background(_record(event.group_openid, "seen", openid,
                            display_name(event, openid, event.author.username)))


@get_driver().on_shutdown
async def _save_all():
    if _flusher is not None:
        _flusher.cancel()
    await flush()


def command(event):
    text = extract_plain_text(event).lstrip("/／").strip()
    return COMMANDS.get(text) or ("absorb" if ABSORB.match(text) else None)


async def _is_command(event: Event):
    return isinstance(event, GroupMessageCreateEvent) and command(event) is not None


def mentioned(event):
    """People named in the message, without this or any other bot."""
    return {m.member_openid: display_name(event, m.member_openid, m.username) for m in event.mentions or ()
            if getattr(m, "scope", "") == "single" and not m.is_you and not m.bot}


def choose(group, user, targets, roll, pick):
    """The OneBot plugin's draw: a named person is hit half of the time."""
    if targets:
        target, name = next(iter(targets.items()))
        if roll <= HIT_PERCENT:
            return target, name, "恭喜你吸取到了群友！"
    pool = [row for row in group.pool() if row[0] != user]
    if not pool:
        return None
    target, name, _ = pick(pool)
    return target, name, "你的太鼓技术吸取对象是："


async def avatar(app_id, openid):
    """A small PNG, or None: a missing picture must not cost the reply."""
    try:
        async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
            answer = await client.get(f"https://q.qlogo.cn/qqapp/{app_id}/{openid}/640")
            answer.raise_for_status()
        if hashlib.md5(answer.content).hexdigest() == DEFAULT_AVATAR:
            return None
        return await asyncio.to_thread(_thumbnail, answer.content)
    except Exception as error:
        logger.warning("技术吸取头像获取失败: {}", type(error).__name__)
        return None


def _thumbnail(data):
    with Image.open(BytesIO(data)) as source:
        image = source.convert("RGB").resize((240, 240))
    result = BytesIO()
    image.save(result, format="PNG")
    return result.getvalue()


def record_text(group):
    pool = group.pool()
    lines = ["卡池：", "——————————————", *(name for _, name, _ in pool[:POOL_SHOWN])]
    if len(pool) > POOL_SHOWN:
        lines.append(f"……共 {len(pool)} 人")
    names = {openid: name for openid, (name, _) in group.members.items()} | group.protect
    for title, verb, counts in (("吸取记录①：", "吸取", group.out), ("吸取记录②：", "被吸取", group.got)):
        if counts:
            lines += ["", title, "——————————————"]
            lines += [f"{names.get(openid, '群友')}　今日{verb}技术 {times} 次"
                      for openid, times in sorted(counts.items(), key=lambda row: -row[1])]
    return "\n".join(lines)


absorb = on_message(rule=Rule(_is_command), priority=5, block=True)
absorb._sakura_patterns = PATTERNS
absorb._sakura_platforms = ("qq",)
absorb._sakura_contexts = ("group",)


@absorb.handle()
async def handle_absorb(bot: Bot, event: GroupMessageCreateEvent, matcher: Matcher):
    user = event.author.member_openid
    admin = event.author.member_role in ("admin", "owner")
    action = command(event)
    targets = mentioned(event)

    async def reply(text, image=None):
        content = f'<qqbot-at-user id="{user}" /> {text}'
        if image is None:
            await matcher.finish(Message(MessageSegment.markdown(content)))
        message = build_qq_image_reply(event, image, text=content, cache_image=cache_markdown_image_url,
                                       prefix="absorb")
        if not message["markdown"]:
            # The media fallback is plain text, where the @ tag would show as is.
            message = Message(s for s in message if s.type != "text") + MessageSegment.text(text)
        await matcher.finish(message)

    try:
        group = await group_of(event.group_openid).load()
    except Exception as error:
        logger.warning("技术吸取名单读取失败: {}", type(error).__name__)
        await reply(UNAVAILABLE)

    me = display_name(event, user, event.author.username)
    if action in ("enable", "disable"):
        wanted, word = action == "enable", "开启" if action == "enable" else "关闭"
        if not admin:
            await reply(f"{word}失败，只有群主和管理员可以操作。")
        if group.enabled == wanted:
            await reply(f"本群已{word}太鼓技术吸取功能。")
        group.enabled = wanted
        await _saved(group, reply)
        await reply(f"已{word}本群太鼓技术吸取功能。")
    if not group.enabled:
        await reply("本群已关闭太鼓技术吸取功能，群主或管理员可发送“开启太鼓技术吸取功能”。")

    if action == "reset":
        if not admin:
            await reply("重置失败，只有群主和管理员可以操作。")
        try:
            await group.reset()
        except Exception as error:
            logger.warning("技术吸取记录保存失败: {}", type(error).__name__)
            await reply(UNAVAILABLE)
        await reply("本群今日的太鼓技术吸取记录已重置。")
    if action == "protected":
        names = "\n".join(f"- {name}" for name in group.protect.values())
        await reply(f"保护名单为：\n{names}" if names else "保护名单为空。")
    if action in ("protect", "unprotect"):
        if targets and not admin:
            await reply("操作失败，你不能替其他人设置或解除保护。")
        chosen = targets or {user: me}
        if action == "protect":
            group.protect.update(chosen)
            done = "保护成功！"
        else:
            chosen = {k: group.protect.pop(k) for k in chosen if k in group.protect}
            if not chosen:
                await reply("保护名单内不存在指定成员。" if targets else "你不在保护名单内。")
            done = "解除保护成功！"
        await _saved(group, reply)
        await reply(done + ("\n" + "、".join(chosen.values()) if targets else ""))
    if action == "record":
        from da2.groupmate_render import render
        await reply("太鼓技术吸取记录", await asyncio.to_thread(render, record_text(group)))

    group.seen(user, me)
    if user in group.protect:
        await reply("你在保护名单内，发送“解除太鼓技术吸取保护”后才能吸取。")
    if targets and next(iter(targets)) in group.protect:
        await reply("对方在保护名单内，不能吸取。")
    result = choose(group, user, targets, random.randint(1, 100), random.choice)
    if result is None:
        await reply("最近还没有见到其他群友发言，等大家多聊几句再来吧。")
    target, name, tips = result
    try:
        await group.count(user, target)
    except Exception as error:
        logger.warning("技术吸取记录保存失败: {}", type(error).__name__)
    await reply(f"{tips}\n\n『{name}』！", await avatar(bot.self_id, target))


async def _saved(group, reply):
    try:
        await group.save()
    except Exception as error:
        # Kept in memory and marked dirty: the next flush writes it.
        logger.warning("技术吸取设置保存失败: {}", type(error).__name__)
        _schedule_flush()
        await reply("设置已生效，但暂时没能保存，稍后会自动重试。")
