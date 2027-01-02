"""Shared city query syntax, shop data and chat presentation."""
from __future__ import annotations

from dataclasses import dataclass
import re
import time

from .arcade_text import simplify

# Prefer a page number over a keyword when the only argument is numeric.
CITY_ARCADE_QUERY_REGEX = re.compile(
    r"^/?(?P<city>[^？?\n]{1,32}?)(?:哪有鼓|哪[里裡裏]有鼓)"
    r"(?:\s+(?P<keyword>[^\s？?]{1,20}))??(?:\s+第?(?P<page>[0-9]{1,4})[页頁]?)?\s*[？?]?$"
)
PAGE_SIZE = 4
MAX_REPLY_CHARS = 480


@dataclass(frozen=True)
class CityEntry:
    city_code: str
    name: str
    province_code: str
    name_pinyin: str = ""


@dataclass(frozen=True)
class CityShopEntry:
    shop_id: int
    name: str
    address: str
    transport: str
    longitude: str
    latitude: str
    quantity: int
    coin: int
    version: str
    open_hours: str
    machine_comment: str
    shop_comment: str
    region: str = ""


@dataclass(frozen=True)
class CityShopQueryResult:
    city: CityEntry
    total_arcade_records: int
    returned_arcade_records: int
    shops: tuple[CityShopEntry, ...]
    pagination_broken: bool
    fallback_epoch: int = 0
    area_name: str = ""
    source_date: str = ""


def _build_shop_info_bits(shop: CityShopEntry) -> list[str]:
    info_bits: list[str] = []
    if shop.quantity > 0:
        info_bits.append(f"{shop.quantity}台")
    if shop.version:
        info_bits.append(shop.version)
    if shop.coin > 0:
        info_bits.append(f"{shop.coin}币/PC")
    if shop.open_hours:
        info_bits.append(shop.open_hours)
    return info_bits


def _city_shop_header(result: CityShopQueryResult, title: str = "") -> list[str]:
    lines = [title or f"{result.area_name or result.city.name}哪有鼓"]
    if result.source_date:
        lines.append(f"ZIv 社区登记 · Arcade-Maps {result.source_date}" +
                     ("（更新延迟，使用缓存）" if result.fallback_epoch else ""))
    elif result.fallback_epoch:
        date = time.strftime("%Y-%m-%d", time.localtime(result.fallback_epoch))
        lines.append(f"地图暂时无法刷新，以下为 {date} 的缓存，店铺信息可能有变。")
    if result.pagination_broken:
        lines.append(
            f"地图登记 {result.total_arcade_records} 条机台记录；"
            f"该站翻页当前会跳回列表页，先展示首页能稳定拿到的 {len(result.shops)} 家店铺。"
        )
    elif title:
        return lines
    elif result.total_arcade_records != len(result.shops):
        lines.append(
            f"地图登记 {result.total_arcade_records} 条机台记录，整理后共 {len(result.shops)} 家店铺。"
        )
    else:
        lines.append(f"共 {len(result.shops)} 家店铺。")
    return lines


def format_taiko_city_shop_summary(result: CityShopQueryResult) -> str:
    lines = _city_shop_header(result)
    if not result.source_date:
        lines.append("以下为分店铺地图卡片。")
    return "\n".join(lines)


def format_city_shop_forward_nickname(index: int, shop: CityShopEntry) -> str:
    info_bits = _build_shop_info_bits(shop)
    title = shop.name or "店铺信息"
    if info_bits:
        return f"{index}. {title}｜{'｜'.join(info_bits)}"
    return f"{index}. {title}"


def format_taiko_city_shop_entry(index: int, shop: CityShopEntry) -> str:
    lines = [format_city_shop_forward_nickname(index, shop)]
    if shop.address:
        lines.append(shop.address)
    if shop.region:
        lines.append(f"https://www.google.com/maps/search/?api=1&query={shop.latitude},{shop.longitude}")
    elif shop.transport:
        lines.append(f"交通：{shop.transport}")
    elif shop.longitude and shop.latitude:
        lines.append(f"坐标：{shop.longitude}, {shop.latitude}")
    for comment in (shop.machine_comment, shop.shop_comment):
        if comment:
            lines.append(f"备注：{comment}")
    return "\n".join(lines)


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _shop_lines(index: int, shop: CityShopEntry, *, budget: int = 0) -> list[str]:
    title = format_city_shop_forward_nickname(index, shop)
    address = shop.address or "地址待补充"
    if budget:
        title = _short(title, min(40, budget // 2))
        return [title, _short(address, budget - len(title))]
    if shop.transport:
        address += f"（{_short(shop.transport, 30)}）"
    lines = [title, address]
    comment = shop.machine_comment or shop.shop_comment
    if comment:
        lines.append(f"备注：{comment}")
    return lines


def format_taiko_city_shop_reply(
    result: CityShopQueryResult, *, keyword: str = "", page: int = 1
) -> str:
    city = result.area_name or result.city.name
    if not result.shops:
        if result.source_date:
            return f"ZIv 暂未收录「{city}」的太鼓店铺，可试试所在地区或国家名。"
        return f"{city} 暂时没有查到太鼓店铺信息。"

    shops = result.shops
    command = f"{city}哪有鼓"
    if keyword:
        command += f" {keyword}"
        key = simplify(keyword).casefold()
        shops = tuple(shop for shop in shops
                      if key in simplify(shop.name).casefold() or key in simplify(shop.address).casefold())
        if not shops:
            return f"{city}没有匹配「{keyword}」的店铺，试试其他区名或店名。"

    pages = (len(shops) + PAGE_SIZE - 1) // PAGE_SIZE
    if not 1 <= page <= pages:
        return f"「{command}」共 {pages} 页，请输入 1 到 {pages} 之间的页码。"

    start = (page - 1) * PAGE_SIZE
    visible = shops[start:start + PAGE_SIZE]
    title = f"{command} · {len(shops)} 家 · 第 {page}/{pages} 页" if keyword or pages > 1 else ""
    header = "\n".join(_city_shop_header(result, title)) + "\n\n"
    hints = []
    if page < pages:
        hints.append(f"下一页发「{command} {page + 1}」")
    if not keyword and pages > 1:
        hints.append("可在指令后加店名筛选" if result.area_name else "也可直接发「区县名哪有鼓」")
    footer = "\n" + "，".join(hints) if hints else ""

    def render(budget: int = 0) -> str:
        lines = []
        for index, shop in enumerate(visible, start=start + 1):
            lines.extend(_shop_lines(index, shop, budget=budget))
        return header + "\n".join(lines) + footer

    if pages == 1:
        detailed = render()
        if len(detailed) <= MAX_REPLY_CHARS:
            return detailed
    # Reserve the command hint and two line breaks per shop before shortening fields.
    budget = (MAX_REPLY_CHARS - len(header) - len(footer)) // len(visible) - 2
    return render(budget)
