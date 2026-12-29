"""QQ quick binding rules shared by the native Bot and the Viewer SDK."""

BIND_QQ_INPUT_REGEX = r"(?i)^/?绑定\s*qq(?:\s*你的qq号)?\s*([1-9][0-9]{4,14})(?:\s+([a-f0-9]{32}))?$"
PROMPT = "请发送“绑定QQ 你的QQ号”，例如“绑定QQ 12345678”。"
USAGE = "如果你以前在其他搭建了 Sakura Taiko 模块的 bot 上绑定过，发送“绑定QQ 你的QQ号”即可恢复历史绑定。"
MARKDOWN = (
    "## 绑定QQ",
    "- 如果你以前在其他 Sakura Taiko bot 上绑定过，发送 `绑定QQ 你的QQ号` 即可恢复历史绑定。",
)


def accepts_qq_number(qq: str, principal: str) -> bool:
    """Official QQ sends an OpenID. OneBot already supplies the sender's number."""
    return principal.startswith("qq_official:") or principal == "onebot_v11:" + qq
