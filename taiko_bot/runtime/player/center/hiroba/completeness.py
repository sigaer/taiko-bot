"""Reject incomplete upstream pages before they can become a full snapshot."""
import re
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from .client import HirobaError
from .parser import _is_played_crown_src, _level_from_link, parse_score_list_page

GENRES = range(1, 9)


class IncompleteScores(HirobaError):
    def __init__(self, *, first=False):
        result = "本次未写入成绩" if first else "原成绩已保留"
        super().__init__(f"部分成绩读取失败，{result}，请稍后重试。")


def _page(html):
    if not html or re.search(r"指定されたページは存在しません|非公開のため|閲覧できません", html):
        raise IncompleteScores()
    if re.search(r"<html\b", html, re.I) and not re.search(r"</html\s*>", html, re.I):
        raise IncompleteScores()
    return BeautifulSoup(html, "html.parser")


def checked_list(html, genre):
    # Even an unplayed genre contains the song catalogue with unplayed crowns.
    dom = _page(html)
    boxes = dom.select(".contentBox")
    expected = set()
    catalogued = 0
    for box in boxes:
        title = box.select_one(".songName, .songNameArea span")
        buttons = box.select_one(".buttonList")
        if title is None and buttons is None:
            continue
        if not title or not buttons or not buttons.select_one("img"):
            raise IncompleteScores()
        before = catalogued
        for link in buttons.select("a[href*='song_no=']"):
            if not link.select_one("img"):
                raise IncompleteScores()
        for image in buttons.select("img"):
            src = image.get("src", "")
            if "crown_" not in src and "crown" not in image.get("class", []):
                continue
            link = image.find_parent("a")
            href = link.get("href", "") if link else ""
            query = parse_qs(urlparse(href).query)
            if "genre" in query and query["genre"] != [str(genre)]:
                raise IncompleteScores()
            if not _is_played_crown_src(src):
                if not re.search(r"crown_(button|large)_none", src):
                    raise IncompleteScores()
                catalogued += 1
                continue
            song = query.get("song_no", [""])[0]
            level = _level_from_link(href, image.get("class", []))
            if not song.isdecimal() or level not in range(1, 6):
                raise IncompleteScores()
            catalogued += 1
            expected.add((song, level))
        if before == catalogued:
            raise IncompleteScores()
    refs = parse_score_list_page(html)
    if not catalogued or expected != {(song, level) for song, ref in refs.items() for level in ref.levels}:
        raise IncompleteScores()
    return refs


def chart_detail_html(html):
    # Section tables reuse high_score and judgment classes. Strip only the
    # marked sections before both parsing and attesting the chart totals.
    if not html or "section_crown" not in html:
        return html
    dom = _page(html)  # Reject a truncated document before HTML repair.
    for table in dom.select(".scoreDetailTable"):
        if table.select_one(".section_crown") and table.select_one(".section_lavel"):
            table.decompose()
    return str(dom)


def check_detail(html, detail, task):
    # Core fills absent fields with zero. Require an explicit score, including 0.
    if detail is None or (detail.song_no, detail.level) != task:
        raise IncompleteScores()
    dom = _page(html)
    crown = dom.select_one(".scoreDetailStatus .crown[src]")
    scores = dom.select(".high_score")
    if not crown or not _is_played_crown_src(crown["src"]) or len(scores) != 1:
        raise IncompleteScores()
    match = re.fullmatch(r"([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)点?", scores[0].get_text(strip=True))
    if not match or int(match[1].replace(",", "")) != detail.score:
        raise IncompleteScores()
