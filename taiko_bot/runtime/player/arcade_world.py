"""Find a place within the international city snapshot shared through Viewer."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
import re
import time
import unicodedata

from .arcade_reply import CityEntry, CityShopQueryResult

WORLD = CityEntry("0", "国外", "910000000000", "guo-wai")
REFRESH_SECONDS = 24 * 3600

# These keys are the region values published by Arcade-Maps.
REGIONS = {
    "Hong Kong": "香港 香港特别行政区 香港特別行政區 HK",
    "Macau": "澳门 澳門 澳门特别行政区 澳門特別行政區 Macao",
    "Taiwan": "台湾 台灣 臺灣 TW", "Japan": "日本 JP", "South Korea": "韩国 韓國 Korea",
    "Singapore": "新加坡 狮城 星加坡 SG", "Malaysia": "马来西亚 馬來西亞 大马 大馬",
    "USA": "美国 美國 美国本土 US UnitedStates", "Canada": "加拿大",
    "Australia": "澳洲 澳大利亚 澳大利亞", "New Zealand": "新西兰 紐西蘭 纽西兰",
    "United Kingdom": "英国 英國 UK Britain", "Netherlands": "荷兰 荷蘭",
    "Thailand": "泰国 泰國", "Philippines": "菲律宾 菲律賓", "Indonesia": "印尼 印度尼西亚",
    "Vietnam": "越南", "Brazil": "巴西", "Italy": "意大利 義大利", "Spain": "西班牙",
    "Germany": "德国 德國", "Chile": "智利", "Poland": "波兰 波蘭", "Belgium": "比利时 比利時",
    "France": "法国 法國", "Mexico": "墨西哥", "Czech Republic": "捷克", "Denmark": "丹麦 丹麥",
    "India": "印度", "Ireland": "爱尔兰 愛爾蘭", "Myanmar": "缅甸 緬甸", "Portugal": "葡萄牙",
    "Sweden": "瑞典",
}

CITIES = {
    "Hong Kong": {"Mong Kok": "旺角", "Kowloon": "九龙 九龍", "Sha Tin": "沙田",
                  "Tsuen Wan": "荃湾 荃灣", "Tsim Sha Tsui": "尖沙咀", "Diamond Hill": "钻石山 鑽石山",
                  "New Territories": "新界"},
    "Taiwan": {
        "Taipei": "台北 臺北", "New Taipei": "新北", "Taichung": "台中 臺中",
        "Tainan": "台南 臺南", "Kaohsiung": "高雄", "Taoyuan": "桃园 桃園",
        "Hsinchu": "新竹", "Keelung": "基隆", "Changhua": "彰化", "Yilan": "宜兰 宜蘭",
        "Chiayi": "嘉义 嘉義", "Yunlin": "云林 雲林", "Miaoli": "苗栗", "Pingtung": "屏东 屏東",
        "Hualien": "花莲 花蓮", "Taitung": "台东 臺東", "Nantou": "南投", "Penghu": "澎湖",
    },
    "Japan": {
        "Tokyo": "东京 東京 東京都 东京都", "Osaka": "大阪 大阪府", "Kyoto": "京都 京都府",
        "Nagoya": "名古屋", "Sapporo": "札幌", "Yokohama": "横滨 橫濱 横浜", "Kobe": "神户 神戸",
        "Fukuoka": "福冈 福岡", "Hiroshima": "广岛 廣島 広島", "Kawasaki": "川崎",
        "Shinjuku": "新宿", "Shibuya": "涩谷 澀谷 渋谷", "Akihabara": "秋叶原 秋葉原",
        "Ikebukuro": "池袋", "Chiba": "千叶 千葉", "Saitama": "埼玉", "Sendai": "仙台",
    },
    "South Korea": {"Seoul": "首尔 首爾 汉城 서울", "Busan": "釜山 부산", "Incheon": "仁川"},
    "Malaysia": {"Kuala Lumpur": "吉隆坡 KL", "Johor Bahru": "新山", "Penang": "槟城 檳城",
                 "Petaling Jaya": "八打灵再也", "Ipoh": "怡保", "Kuching": "古晋"},
    "Australia": {"Sydney": "悉尼 雪梨", "Melbourne": "墨尔本 墨爾本", "Brisbane": "布里斯班 布里斯本",
                  "Adelaide": "阿德莱德", "Perth": "珀斯", "Canberra": "堪培拉"},
    "USA": {"New York": "纽约 紐約 NYC", "Los Angeles": "洛杉矶 洛杉磯 LA", "Seattle": "西雅图 西雅圖",
            "San Francisco": "旧金山 舊金山 三藩市", "Las Vegas": "拉斯维加斯", "Boston": "波士顿 波士頓",
            "Chicago": "芝加哥", "Houston": "休斯敦 休斯顿", "San Diego": "圣迭戈"},
    "Canada": {"Toronto": "多伦多 多倫多", "Vancouver": "温哥华 溫哥華", "Montreal": "蒙特利尔"},
    "United Kingdom": {"London": "伦敦 倫敦", "Manchester": "曼彻斯特", "Birmingham": "伯明翰"},
    "Netherlands": {"Amsterdam": "阿姆斯特丹"}, "Thailand": {"Bangkok": "曼谷"},
    "New Zealand": {"Auckland": "奥克兰 奧克蘭"}, "Philippines": {"Manila": "马尼拉 馬尼拉"},
    "Indonesia": {"Jakarta": "雅加达"}, "France": {"Paris": "巴黎"}, "Germany": {"Berlin": "柏林"},
    "Vietnam": {"Ho Chi Minh": "胡志明", "Hanoi": "河内 河內"},
}


def _key(value: str) -> str:
    return re.sub(r"[\s.·-]", "", unicodedata.normalize("NFKC", value).casefold())


_COUNTRY = {_key(alias): country for country, names in REGIONS.items() for alias in [country, *names.split()]}
_CITY = {_key(alias): (country, city) for country, cities in CITIES.items()
         for city, names in cities.items() for alias in [city, *names.split()]}


_PREFIXES = sorted(_COUNTRY, key=len, reverse=True)
_LOCAL_NAMES = {
    "Tsuen Wan": ("荃灣", "荃湾"), "Tsim Sha Tsui": ("Tin Sha Tsui", "尖沙咀"),
    "New Territories": ("新界",), "Kowloon": ("九龍",), "Seoul": ("서울",), "Busan": ("부산",),
}
_NEIGHBOURHOODS = {"Akihabara", "Shinjuku", "Shibuya", "Ikebukuro"}


def _place(name: str) -> tuple[str, str] | None:
    key = _key(name)
    if key.startswith("中国") or key.startswith("中國"):
        key = key[2:]
    if key in _COUNTRY:
        return _COUNTRY[key], ""
    key = re.sub(r"(?:市|县|縣|city)$", "", key)
    if key in _CITY:
        return _CITY[key]
    for prefix in _PREFIXES:
        if key.startswith(prefix) and len(key) > len(prefix):
            city = _CITY.get(key[len(prefix):])
            if city and city[0] == _COUNTRY[prefix]:
                return city
    return None


def _matches(city: str, address: str, name: str) -> bool:
    # ZIv appends the locality after the last comma. A ward may be the
    # locality in Japan, Korea or Taiwan, with the city earlier in the address.
    if city == "Taipei" and re.search(r"new\s*taipei|新北", address, re.I):
        return False
    if city == "New York":
        return address.rsplit(",", 1)[-1].strip().casefold() in {
            "new york", "brooklyn", "queens", "flushing", "manhattan", "bronx", "staten island"}
    if city in _NEIGHBOURHOODS and city.casefold() in name.casefold():
        return True
    if any(alias in address for alias in _LOCAL_NAMES.get(city, ())):
        return True
    return bool(re.search(r"(?<![a-z])" + re.escape(city) +
                          r"(?![a-z]|\s+(?:road|rd|street|st|ave|avenue|blvd)\b)", address, re.I))


def world_query(name: str, load: Callable[[], tuple[int, CityShopQueryResult] | None]) -> CityShopQueryResult | None:
    """Only consult the international cache for regional aliases or a local spelling."""
    place = _place(name)
    if not place and not re.search(r"[a-zA-Zぁ-ヿ가-힣]", name):
        return None
    cached = load()
    if not cached or not cached[1].source_date:
        raise RuntimeError("海外及港澳台地图正在同步，请稍后再试。")
    epoch, snapshot = cached
    if place:
        region, city = place
        shops = tuple(s for s in snapshot.shops if s.region == region and
                      (not city or _matches(city, s.address, s.name)))
    else:
        key = _key(name).removesuffix("city")
        shops = tuple(s for s in snapshot.shops if key and key in {
            _key(s.region), _key(s.address.rsplit(",", 1)[-1]).removesuffix("city")})
        if not shops:
            raise ValueError(f"地图未收录「{name}」，请试试当地城市名或国家名。")
        if len({s.region for s in shops}) > 1:
            raise ValueError("有多个同名城市，请先查国家并按城市筛选，例如「美国哪有鼓 Melbourne」。")
    return replace(snapshot, city=replace(WORLD, name=name.strip()), area_name=name.strip(),
                   shops=shops, total_arcade_records=len(shops), returned_arcade_records=len(shops),
                   fallback_epoch=epoch if time.time() - epoch > 2 * REFRESH_SECONDS else 0)
