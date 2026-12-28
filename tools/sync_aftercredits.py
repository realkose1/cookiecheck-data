#!/usr/bin/env python3
"""aftercredits.com 전체 카탈로그를 로컬 색인으로 동기화한다.

검색 기능의 뼈대다: 사용자가 아무 영화나 검색하면(TMDB), 그 영화의 쿠키 유무를
이 색인에서 즉시 대조한다. 영화당 API 를 부르는 대신 카탈로그 전체(~7,900편)를
한 번 받아두고, 이후에는 마지막 동기화 이후 **새로 올라왔거나 수정된** 글만 증분으로 받는다.

증분은 수정 시각(modified) 기준이다. 예전에는 작성 시각(date) 기준이라 이미 받은 글이
나중에 고쳐지면(개봉 전 '없음'으로 올렸다가 관람 후 '있음'으로 바꾸는 일이 흔하다)
색인에 영영 반영되지 않았다 — 베헤모스!는 12-11 에 '중간 쿠키 있음'으로 고쳐졌는데
색인은 계속 '없음'이었다. 새 글도 수정 시각이 작성 시각 이후라 같은 질의에 함께 걸린다.

판정은 카테고리로만 한다 (본문은 받지 않는다 — 100편씩 79페이지로 끝나는 이유):
  7  Stingers          → yes        6  Non-Stingers      → no
  14 During Credits    → 중간        15 After Credits     → 종료 후
  16 Both During&After → 중간+종료 후  8  Unknown           → unknown

출력: data/ac-index.json
  { "syncedAt": ISO8601, "modifiedAt": ISO8601, "entries": { "<정규화제목>|<연도>": {"s","d","a","u","t"?} } }
  syncedAt: 받은 글 중 가장 늦은 작성 시각 · modifiedAt: 가장 늦은 수정 시각(증분 기준)
  s: yes|no|unknown · d/a: 중간/종료후 쿠키 존재(0|1) · u: 출처 URL
  t: 쿠키 설명. 동기화는 영어 원문을 담는다. 기존 항목은 한 번 한국어로 옮겨
     두었고(원문은 data/ac-desc-en.json), 그 번역 스크립트는 이 저장소에 없다 —
     새로 들어온 항목은 따로 번역하기 전까지 영어로 남는다.

사용법:
  python3 tools/sync_aftercredits.py          # 증분 — 새 글 + 수정된 글 (색인 없으면 전체)
  python3 tools/sync_aftercredits.py --full   # 전체 다시
"""

import datetime
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from sources import _parse_extras, normalize_title  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX_PATH = ROOT / "data" / "ac-index.json"
API = "https://aftercredits.com/wp-json/wp/v2/posts"
UA = "cookiecheck/0.1 (+personal project)"

CAT_MOVIES = 5
CAT_STINGERS, CAT_NON, CAT_UNKNOWN = 7, 6, 8
CAT_DURING, CAT_AFTER, CAT_BOTH = 14, 15, 16


# 본문(content)까지 받으면 글 하나가 1만 자쯤 된다. 100편씩 받으면 응답이
# 페이지당 1MB 를 넘어 서버가 연결을 끊는다 — 그래서 25편씩 나눠 받는다.
PER_PAGE = 25
RETRIES = 4

# 색인에 modifiedAt 이 아직 없을 때(이 방식으로 처음 도는 회차) 수정분을 얼마나
# 거슬러 올라가 볼지. syncedAt(마지막 새 글의 작성 시각) 이전에 고쳐진 글도 잡으려면
# 여유가 필요하다 — 베헤모스!는 12-11 에 고쳐졌고 syncedAt 은 12-17 이었다.
FIRST_MODIFIED_LOOKBACK_DAYS = 45


def fetch_page(page, modified_after=None):
    """영화 글 한 페이지. modified_after 가 있으면 그 뒤에 수정된 글만, 수정 시각 역순으로."""
    params = {
        "categories": CAT_MOVIES,
        "per_page": PER_PAGE,
        "page": page,
        "_fields": "title,link,categories,date,modified,content",
        "orderby": "modified" if modified_after else "date",
        "order": "desc",
    }
    if modified_after:
        params["modified_after"] = modified_after
    req = urllib.request.Request(
        f"{API}?{urllib.parse.urlencode(params)}",
        headers={"User-Agent": UA, "accept": "application/json"},
    )
    # 끊기면 잠깐 쉬었다 다시. 79페이지를 연달아 받다 보면 한두 번은 끊긴다.
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                total_pages = int(r.headers.get("X-WP-TotalPages", "1"))
                return json.load(r), total_pages
        except urllib.error.HTTPError:
            raise            # 400(범위 초과) 등은 호출한 쪽이 판단한다
        except Exception:
            if attempt == RETRIES - 1:
                raise
            time.sleep(3 * (attempt + 1))


def year_of(title):
    m = re.search(r"\((19|20)\d{2}\)", title)
    return m.group(0)[1:-1] if m else ""


def entry_of(post):
    cats = set(post.get("categories") or [])
    if CAT_STINGERS in cats:
        status = "yes"
    elif CAT_NON in cats:
        status = "no"
    else:
        return None  # Unknown / 분류 없음 — 색인해봐야 미확인이라 뺀다

    entry = {
        "s": status,
        "d": 1 if (CAT_DURING in cats or CAT_BOTH in cats) else 0,
        "a": 1 if (CAT_AFTER in cats or CAT_BOTH in cats) else 0,
        "u": post["link"],
    }

    # 글에 걸린 IMDb 링크. 제목 표기가 달라도(Léon ↔ The Professional) 같은 작품인지 알 수 있다.
    # 여럿이면 다른 작품 이야기가 섞인 글이라 어느 것이 주인인지 모른다.
    imdb = set(re.findall(r"tt\d{7,8}", (post.get("content") or {}).get("rendered") or ""))
    if len(imdb) == 1:
        entry["i"] = imdb.pop()

    # 쿠키 설명. 본문의 스포일러 블록에 들어 있고, '있음' 글은 사실상 전부 갖고
    # 있다. 담아두면 검색으로 찾은 옛 영화도 "있다"에서 그치지 않는다.
    # 영어 원문이라 화면에 내보내기 전에 번역이 필요하다. 색인을 번역하는 도구는
    # 지금 이 저장소에 없다 (위 docstring 의 t 참고).
    if status == "yes":
        body = (post.get("content") or {}).get("rendered") or ""
        if body:
            extras = _parse_extras(body)
            desc = next((d for _, d in extras.values() if d), "")
            # 'No information at this time' 같은 자리표시자는 담지 않는다.
            if desc and not re.match(r"\s*no information", desc, re.I):
                entry["t"] = desc[:600]
    return entry


def first_modified_after(synced_at):
    """modifiedAt 이 없는 색인의 첫 증분 기준 — syncedAt 에서 FIRST_MODIFIED_LOOKBACK_DAYS 만큼 앞."""
    try:
        base = datetime.datetime.fromisoformat(synced_at)
    except (TypeError, ValueError):
        return None
    return (base - datetime.timedelta(days=FIRST_MODIFIED_LOOKBACK_DAYS)).isoformat(timespec="seconds")


def main():
    full = "--full" in sys.argv
    index = {"syncedAt": None, "entries": {}}
    if INDEX_PATH.exists() and not full:
        index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))

    since = None if full else (index.get("modifiedAt") or first_modified_after(index.get("syncedAt")))
    mode = f"증분 (modified_after {since})" if since else "전체"
    print(f"aftercredits 동기화 시작 — {mode}")

    page, total_pages, added, removed = 1, 1, 0, 0
    newest_date = index.get("syncedAt")
    newest_modified = index.get("modifiedAt")
    done = False
    while page <= total_pages and not done:
        try:
            posts, total_pages = fetch_page(page, since)
        except urllib.error.HTTPError as e:
            if e.code == 400 and page > 1:
                break  # 페이지 범위 초과 (증분에서 발생 가능)
            raise
        for post in posts:
            modified = post.get("modified") or post["date"]
            # 서버가 modified_after 를 모르는 버전이면 조건 없이 전부 돌려준다. 수정
            # 시각 역순이므로 기준 이전 글이 나오면 거기서 멈춘다 — 그래야 증분이
            # 79페이지 전체 받기로 번지지 않는다.
            if since and modified <= since:
                done = True
                break
            raw = re.sub(r"<[^>]+>", "", post["title"]["rendered"])
            key = f"{normalize_title(raw)}|{year_of(raw)}"
            entry = entry_of(post)
            if entry is None:
                # 고쳐지면서 'Unknown' 으로 바뀐 글이다. 예전 판정을 남겨 두면 낡은 값이 이긴다.
                # 같은 글(링크)의 항목일 때만 뺀다 — 동명 작품의 다른 글을 지우지 않도록.
                old = index["entries"].get(key)
                if old and old.get("u") == post["link"]:
                    del index["entries"][key]
                    removed += 1
            else:
                index["entries"][key] = entry
                added += 1
            if not newest_date or post["date"] > newest_date:
                newest_date = post["date"]
            if not newest_modified or modified > newest_modified:
                newest_modified = modified
        print(f"  {page}/{total_pages} 페이지 · 누적 {added}편" + (f" · 뺌 {removed}편" if removed else ""))
        page += 1
        if not done:
            time.sleep(1.0)  # 남의 서버 — 본문까지 받으므로 넉넉히

    index["syncedAt"] = newest_date
    index["modifiedAt"] = newest_modified
    INDEX_PATH.parent.mkdir(exist_ok=True)
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")

    yes = sum(1 for e in index["entries"].values() if e["s"] == "yes")
    no = len(index["entries"]) - yes
    print(f"완료 — 색인 {len(index['entries'])}편 (있음 {yes} · 없음 {no}) → {INDEX_PATH}")

    # iOS 번들 사본
    ios_data = ROOT / "ios" / "data"
    if ios_data.exists():
        (ios_data / "ac-index.json").write_text(
            json.dumps(index, ensure_ascii=False), encoding="utf-8"
        )
        print("  ios/data/ac-index.json 갱신")


if __name__ == "__main__":
    main()
