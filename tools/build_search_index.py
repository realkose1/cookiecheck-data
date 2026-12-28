#!/usr/bin/env python3
"""앱의 옛 영화 검색이 읽는 목록 한 벌(data/search-index.json)을 만든다.

지금까지 앱은 색인 세 벌(ac·ms·ko)을 따로 싣고 앱 안에서 합쳤다. 그래서 출처마다 다른
함정을 앱이 그대로 떠안았다 — 키에 섞인 HTML 엔티티 번호(릴로 & 스티치), 크레딧 중간을
모르는 mediastinger 의 '없음'(모아나 2), 영어 제목으로만 실린 한국·일본 영화. 여기서 한 번에
정리해 발행하면 앱은 찾기만 하면 되고, 앱을 새로 내지 않아도 목록이 갱신된다.

원칙은 하나다: **틀린 판정은 없느니만 못하다.** 애매하면 뺀다 — 빠진 작품은 앱에서
'미확인'으로 보일 뿐이다.

입력
  data/ac-index.json · ms-index.json · ko-index.json   색인 (sync_*.py)
  data/search-extra.json      옛 영화 손 판정
  data.overrides.json         상영작 손 판정 (status 가 yes/no 로 적힌 것만)
  data/verdicts-auto.json     자동 조사 (research.py. 없을 수 있다)
  data/imdb-tmdb.json         aftercredits 글의 IMDb 번호 → TMDB 작품 (이 도구가 채운다)
  data/tmdb-names.json        id 판정과 제목 판정을 맞춰 볼 때 쓰는 TMDB 제목 (이 도구가 채운다)
  TMDB                        TMDB_READ_TOKEN 이 있을 때만 (아래 tmdb_ids)

출력: data/search-index.json
  { "version": 1, "generatedAt": ISO8601(+09:00),
    "titles": { "<정규화제목>|<연도>": E },   # ac + ms
    "ids":    { "<TMDB id>": E } }            # 손 판정 > 나무위키 > 자동 조사 > IMDb 번호 > TMDB 로 맞춘 것
  E = { "s": yes|no, "d","a": 0|1, "t"?: 한국어 설명, "src": 출처 이름, "u"?: 근거 URL }

내용이 이전과 같으면 파일을 건드리지 않는다 — 데이터 저장소는 바뀐 파일이 있을 때만 커밋한다.

사용법:
  python3 tools/build_search_index.py
  python3 tools/build_search_index.py --verdicts 다른/verdicts-auto.json
  python3 tools/build_search_index.py --matches /tmp/matches.json   # TMDB 로 맞춘 목록을 남긴다 (검토용)

TMDB 가 실패해도 종료 코드는 0 이다(이전 산출물의 TMDB 몫을 그대로 쓴다). 색인이 없거나
깨져서 titles 가 MIN_TITLES 에 못 미치면 쓰지 않고 1 로 끝난다.
"""

import argparse
import datetime
import json
import os
import pathlib
import re
import sys
import threading
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import research  # noqa: E402  (판정 근거 규칙과 사이트 이름만 쓴다)
from sources import _ENTITY_TOKENS, POS_AFTER, POS_DURING, normalize_title  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "data" / "search-index.json"
NAMES_PATH = ROOT / "data" / "tmdb-names.json"
IMDB_PATH = ROOT / "data" / "imdb-tmdb.json"
KST = datetime.timezone(datetime.timedelta(hours=9))

VERSION = 1
MIN_TITLES = 5000   # 정상이면 6,800편이 넘는다. 이보다 적으면 입력이 깨진 것이다.

SRC_AC, SRC_MS, SRC_KO, SRC_KW = "aftercredits.com", "mediastinger.com", "나무위키", "TMDB 키워드"


# ---------------------------------------------------------------------------
# 공통
# ---------------------------------------------------------------------------

def load(path, required=True):
    """JSON 을 읽는다. 꼭 있어야 하는 입력이 없거나 깨졌으면 멈춘다 — 빈 것으로 치고 만들면
    한 출처가 통째로 빠진 목록이 조용히 발행된다."""
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        if required:
            sys.exit(f"입력을 읽지 못했습니다: {path} ({type(e).__name__}: {e})")
        return {}


def has_hangul(s):
    return bool(re.search(r"[가-힣]", s or ""))


def entry(s, d, a, src, u=None, t=None):
    e = {"s": s, "d": int(bool(d)) if s == "yes" else 0, "a": int(bool(a)) if s == "yes" else 0, "src": src}
    if u:
        # 나무위키 주소를 손으로 적으면 한글·공백이 그대로 들어온다. 앱의 URL 파서가 못 읽을 수 있다.
        e["u"] = urllib.parse.quote(u, safe=":/?#[]@!$&'()*+,;=%~")
    if t and s == "yes":
        e["t"] = t.strip()
    return e


def split_key(key):
    title, _, year = key.rpartition("|")
    return title, int(year) if year.isdigit() else None


def clean_key(key):
    """HTML 엔티티 번호를 뺀 키. 'lilo 038 stitch|2025' → 'lilo stitch|2025'."""
    title, _, year = key.rpartition("|")
    return " ".join(t for t in title.split() if t not in _ENTITY_TOKENS) + "|" + year


# ---------------------------------------------------------------------------
# titles — aftercredits + mediastinger
# ---------------------------------------------------------------------------

def merge_ac(entries):
    """엔티티 번호를 뺀 키로 다시 묶는다. 겹치면 판정이 같을 때만 합친다.

    판정이 다르면 원래 깨끗했던 키 쪽을 둔다. 깨끗한 쪽이 없으면 가릴 근거가 없으니 뺀다.
    """
    groups = {}
    for key, e in entries.items():
        if e.get("s") in ("yes", "no"):
            groups.setdefault(clean_key(key), []).append((key, e))
    out = {}
    for key, group in groups.items():
        if key.startswith("|"):
            continue  # 제목이 통째로 지워진 글(한자·가나 제목). 앱도 빈 제목은 찾지 않는다.
        if len({e["s"] for _, e in group}) > 1:
            group = [(k, e) for k, e in group if k == key]
            if not group:
                continue
        first = next((e for k, e in group if k == key), group[0][1])
        out[key] = entry(
            first["s"],
            any(e.get("d") for _, e in group),
            any(e.get("a") for _, e in group),
            SRC_AC,
            first.get("u"),
            first.get("t") or next((e["t"] for _, e in group if e.get("t")), None),
        )
    return out


def near_keys(titles, key):
    """같은 제목에 연도가 ±1 이거나 연도가 없는 항목의 키 (자기 자신 포함)."""
    title, year = split_key(key)
    years = [""] if year is None else [year, year - 1, year + 1, ""]
    return [k for k in (f"{title}|{y}" for y in years) if k in titles]


def merge_titles(ac_index, ms_index, extra=None):
    ac = merge_ac(ac_index.get("entries") or {})
    during = {clean_key(k): v for k, v in (ms_index.get("during") or {}).items()}
    if not during:
        # 크레딧 중간 분류를 모르면 mediastinger 의 '없음'은 하나도 확인할 수 없다.
        print("  경고: ms-index 에 during 이 없어 mediastinger 의 '없음'을 모두 뺍니다")

    titles, stats = dict(ac), {"ms_no_during": 0, "ms_vs_ac": 0}
    for key, e in (ms_index.get("entries") or {}).items():
        key = clean_key(key)
        if key.startswith("|") or e.get("s") not in ("yes", "no") or key in ac:
            continue
        near = near_keys(ac, key)
        # 두 사이트가 개봉 연도를 한 해 다르게 적은 같은 작품일 수 있다. 판정이 다르면
        # aftercredits 를 따른다 — 둘 다 두면 앱이 연도가 맞는 mediastinger 쪽을 먼저 집는다.
        if any(ac[k]["s"] != e["s"] for k in near):
            stats["ms_vs_ac"] += 1
            continue
        # mediastinger 의 '없음'은 '크레딧 뒤에는 없다'는 뜻뿐이다. 크레딧 중간 분류에도 있으면
        # 무엇이 있긴 한 것이고, 그게 쿠키인지 장식인지는 여기서 가릴 수 없다. 그래서 뺀다.
        if e["s"] == "no" and not near and (not during or key in during):
            stats["ms_no_during"] += 1
            continue
        # d=1 은 예전에 크레딧 중간 분류를 섞어 담던 때의 값이다. 장식이 대부분인 'extras' 뿐이면
        # 믿지 않는다 (sync_mediastinger.CATEGORIES 의 주석).
        titles[key] = entry(e["s"], e.get("d") and during.get(key) == "scene", e.get("a"), SRC_MS, e.get("u"), e.get("t"))
    # 손으로 읽고 고친 mediastinger 글 (search-extra.json 의 _README). aftercredits 판정은 건드리지 않는다.
    fixes = {**dict.fromkeys((extra or {}).get("_games") or []), **((extra or {}).get("_titles") or {})}
    for key, fix in fixes.items():
        if titles.get(key, {}).get("src") != SRC_MS:
            continue
        if fix:
            titles[key] = entry(fix["s"], fix.get("d"), fix.get("a"), SRC_MS, titles[key].get("u"), titles[key].get("t"))
        else:
            del titles[key]
    return titles, stats


# ---------------------------------------------------------------------------
# ids — 손 판정 · 나무위키 · 자동 조사
# ---------------------------------------------------------------------------

def from_cookies(cookies):
    """피드의 cookies 목록 → (중간, 종료 후, 설명)."""
    cookies = [c for c in cookies or [] if isinstance(c, dict)]
    pos = {c.get("pos") for c in cookies}
    # E 의 설명은 한 칸이다. 장면마다 설명이 다르면 이어 붙인다.
    desc = " ".join(dict.fromkeys((c.get("desc") or "").strip() for c in cookies)).strip()
    return POS_DURING in pos, POS_AFTER in pos, desc


def override_ids(overrides):
    out = {}
    for key, v in overrides.items():
        if not key.isdigit() or not isinstance(v, dict) or v.get("status") not in ("yes", "no"):
            continue  # 안내 문구만 덧댄 항목은 판정이 아니다
        u = v.get("sourceUrl") or ""
        out[key] = entry(v["status"], *from_cookies(v.get("cookies"))[:2],
                         v.get("source") or research.site_label(u), u, from_cookies(v.get("cookies"))[2])
    return out


def extra_ids(extra):
    return {
        key: entry(v["s"], v.get("d"), v.get("a"), v.get("src") or research.site_label(v.get("u") or ""), v.get("u"), v.get("t"))
        for key, v in extra.items()
        if key.isdigit() and isinstance(v, dict) and v.get("s") in ("yes", "no")
    }


def ko_ids(ko_index):
    return {
        key: entry(v["s"], v.get("d"), v.get("a"), SRC_KO, v.get("u"), v.get("t"))
        for key, v in (ko_index.get("entries") or {}).items()
        if key.isdigit() and v.get("s") in ("yes", "no")
    }


def auto_trusted(rec):
    """자동 조사 판정을 옛 영화 검색에 실어도 되는가 — research.evidence_ok 와 같은 기준.

    기록은 근거 규칙이 지금보다 느슨할 때 쌓인 것(rule 없음)이 대부분이다. 그때 '없음'은
    기사 한 건으로도 통과했다. 상영작 피드에서는 --recheck 가 차례로 다시 보지만, 상영이 끝난
    작품은 아무도 다시 보지 않으므로 여기서 지금 기준에 못 미치는 것을 거른다.
    """
    if rec.get("status") not in ("yes", "no"):
        return False  # unknown 은 재조사 일정표일 뿐이다
    if (rec.get("rule") or 1) >= research.EVIDENCE_RULE:
        return True
    # 옛 기록에는 출처 목록이 없고 화면용 이름("a.com · b.com (자동 조사)")만 남아 있다.
    names = {v: k for k, v in research.SITE_LABELS.items()}
    labels = re.sub(r"\s*\(자동 조사\)\s*$", "", rec.get("source") or "").split(" · ")
    domains = {names.get(x.strip(), x.strip()) for x in labels if x.strip()}
    kept = [
        {
            "domain": d,
            "strong": research._domain_in(d, research.STRONG_DOMAINS) or research._domain_in(d, research.NEWS_DOMAINS),
            "scope": research.quote_scope(rec.get("quote")),
        }
        for d in domains
    ]
    return research.evidence_ok(kept, rec["status"])[0]


def auto_ids(verdicts):
    out = {}
    for key, v in verdicts.items():
        if not key.isdigit() or not isinstance(v, dict) or not auto_trusted(v):
            continue
        d, a, t = from_cookies(v.get("cookies"))
        out[key] = entry(v["status"], d, a, v.get("source") or research.site_label(v.get("sourceUrl") or ""),
                         v.get("sourceUrl"), t)
    return out


# ---------------------------------------------------------------------------
# id 판정과 제목 판정 맞춰 보기
# ---------------------------------------------------------------------------
#
# 나무위키 색인은 문서 제목으로 찾은 것이라 동명의 다른 작품에 붙을 수 있다. 실사판 모아나(2026)에
# 2016년 애니메이션 문서의 쿠키가 붙어 있었다. 문서는 맞아도 '쿠키 영상에서 ~' 한 문장만 보고
# 판정하므로 전작 이야기를 이 작품 것으로 읽기도 한다. 앱은 id 판정을 먼저 쓰기 때문에 이런 것이
# aftercredits 의 맞는 판정을 가린다. 그래서 같은 작품의 제목 판정과 어긋나면 id 판정을 싣지 않는다.
#
# 맞춰 보려면 id 마다 TMDB 제목이 필요하다. 제목은 변하지 않으므로 data/tmdb-names.json 에 남겨
# 두고, TMDB 없이 돌 때도 같은 결론이 나오게 한다.
#   { "<id>": {"en","ko","orig": 제목, "lang", "date", "votes", "key"?: 같은 작품으로 확인한 titles 키} }

# 설명이 이 작품이 아니라 전작·다른 편의 쿠키를 말하는 경우
_OTHER_WORK_RE = re.compile(
    r"(?:전작|전편)[^.]{0,25}쿠키|(?:\d+\s*[편장화]|마지막\s*화|극장판|상영 버전)의?\s*쿠키|작품인 [^.]{0,30}쿠키"
)


def fetch_names(names, wanted, get):
    """names 에 없는 id 의 제목을 TMDB 에서 받아 채운다. 하나가 실패해도 나머지는 채운다."""
    def one(key):
        try:
            d = get(f"/movie/{key}", language="en-US", append_to_response="translations")
        except Exception as e:
            print(f"  TMDB 제목 조회 실패 ({key}): {type(e).__name__}")
            return None
        if not d:
            return None
        ko = next((t["data"].get("title") for t in (d.get("translations") or {}).get("translations", [])
                   if t.get("iso_639_1") == "ko"), None)
        orig, lang = d.get("original_title") or "", d.get("original_language") or ""
        if lang == "ko":
            ko = orig  # 원어 제목은 번역 목록에 비어 있다
        return key, {"en": d.get("title") or "", "ko": ko or "", "orig": orig, "lang": lang, "date": d.get("release_date") or "",
                     "votes": d.get("vote_count") or 0}

    with ThreadPoolExecutor(WORKERS) as pool:
        names.update(x for x in pool.map(one, [k for k in sorted(wanted) if k not in names]) if x)


def as_movie(key, n):
    """names 의 한 줄을 TMDB 목록 응답과 같은 모양으로."""
    return {"id": int(key), "title": n["en"], "original_title": n["orig"], "original_language": n["lang"],
            "release_date": n["date"], "vote_count": n["votes"]}


def same_title_key(key, names, titles):
    """이 작품의 제목 판정이 있는 titles 키. 없거나 같은 작품인지 모르면 None."""
    n = names[key]
    hit = app_lookup(titles, [n["orig"], n["ko"]], year_of(as_movie(key, n)))
    if hit and is_latin(n["orig"]):
        return hit  # 앱이 보여 줄 판정이므로 이것과 어긋나는지가 중요하다
    return n["key"] if n.get("key") in titles else None


def title_verdict_stands(title_entry, ms_says, during):
    """id 판정과 어긋난 제목 판정을 그래도 믿을 만한가.

    셋째 출처가 같은 말을 하거나, '있음'이면서 무엇이 나오는지까지 적혀 있을 때만 남긴다.
    나머지는 어느 쪽이 맞는지 가릴 근거가 없다. ms_says 는 mediastinger 가 같은 제목에 단 판정들이다.
    """
    if title_entry["src"] != SRC_AC:
        return False
    if title_entry["s"] == "yes":
        return ms_says == {"yes"} or (not ms_says and bool(title_entry.get("t")))
    return ms_says == {"no"} and "scene" not in during


def cross_check(ids, names, titles, ms_index, previous):
    """제목 판정과 어긋나는 id 판정을 뺀다. (남길 ids, 보류할 id 들, 뺄 titles 키, 기록).

    보류한 id 는 뒤에서 TMDB 키워드로도 채우지 않는다 — 출처가 엇갈린 작품이다.
    """
    ms, during = ms_index.get("entries") or {}, ms_index.get("during") or {}
    out, held, drop, log = {}, set(), set(), []
    for key, e in ids.items():
        n = names.get(key)
        if not n:
            # 아직 대조하지 못했다. 앞서 실은 적이 있는 판정만 이어 가고, 새것은 다음에 싣는다.
            if ((previous.get("ids") or {}).get(key) or {}).get("s") == e["s"]:
                out[key] = e
            continue
        other = bool(_OTHER_WORK_RE.search(e.get("t") or ""))
        base = re.split(r"\s*[:\-–—]\s*", n["ko"])[0].strip()
        doc = urllib.parse.unquote((e.get("u") or "").partition("namu.wiki/w/")[2])
        series = doc and doc == base and base != n["ko"].strip()  # 이 편이 아니라 시리즈 전체 문서다
        tk = same_title_key(key, names, titles)
        if tk and titles[tk]["s"] == e["s"]:
            out[key] = {k: v for k, v in e.items() if not (k == "t" and other)}
            continue
        if not tk and not (other or series):
            out[key] = e
            continue
        stands = None
        if tk and not (other or series):
            # 두 사이트가 연도를 다르게 적었을 수 있으니 ±1 까지 같이 본다. 뺄 때도 마찬가지다 —
            # 하나만 빼면 앱이 옆 연도의 글을 집는다.
            stands = title_verdict_stands(titles[tk], {ms[k]["s"] for k in near_keys(ms, tk)},
                                          {during[k] for k in near_keys(during, tk)})
            if not stands:
                held.add(key)
                drop.update(near_keys(titles, tk))
        log.append({"id": key, "title": n["ko"] or n["en"], "s": e["s"], "src": e["src"], "t": e.get("t"),
                    "key": tk, "titleS": titles[tk]["s"] if tk else None,
                    "why": "전작·다른 편 이야기" if other else "시리즈 전체 문서" if series else "제목 판정과 어긋남",
                    "shown": titles[tk]["s"] if tk and stands is not False else "미확인"})
    return out, held, drop, log


# ---------------------------------------------------------------------------
# ids — IMDb 번호로 맞춘 것
# ---------------------------------------------------------------------------
#
# aftercredits 글에는 IMDb 링크가 있다. 제목이 달라도(Léon ↔ The Professional, Philosopher's ↔
# Sorcerer's Stone) 번호는 같으므로 가장 확실한 짝이다. 번호 → TMDB 작품은 변하지 않아
# data/imdb-tmdb.json 에 남겨 두고 새 글만 물어본다.
#   { "tt0110413": [TMDB id, 연도, 로마자 원제 또는 ""] }   짝이 없으면 []

FIND_PER_RUN = 100


def imdb_keys(ac_entries, titles):
    """{IMDb 번호: titles 키}. 한 번호가 두 글에 걸리면 판정이 같을 때만 쓴다."""
    out, bad = {}, set()
    for key, e in ac_entries.items():
        key, i = clean_key(key), e.get("i")
        if not i or titles.get(key, {}).get("u") != entry("no", 0, 0, SRC_AC, e.get("u")).get("u"):
            continue
        if i in out and titles[out[i]]["s"] != titles[key]["s"]:
            bad.add(i)
        out.setdefault(i, key)
    return {i: k for i, k in out.items() if i not in bad}


def fetch_imdb(table, wanted, get):
    def one(i):
        try:
            res = get(f"/find/{i}", external_source="imdb_id")
        except Exception as e:
            print(f"  IMDb 번호 조회 실패 ({i}): {type(e).__name__}")
            return None
        if res is None:
            return None
        found = res.get("movie_results") or []
        if len(found) != 1:
            return i, []
        m = found[0]
        orig = m.get("original_title") or ""
        return i, [m["id"], year_of(m) or 0, orig if is_latin(orig) else ""]

    # 새 글이 먼저 오도록 번호가 큰 쪽부터
    todo = sorted((i for i in wanted if i not in table), reverse=True)[:FIND_PER_RUN]
    with ThreadPoolExecutor(WORKERS) as pool:
        table.update(x for x in pool.map(one, todo) if x)


def imdb_ids(keys, table, titles, known):
    """앱이 제목으로는 못 찾거나 다른 판정을 집는 작품만 id 로 싣는다."""
    out = {}
    for i, key in keys.items():
        if not table.get(i) or key not in titles:
            continue
        mid, year, orig = table[i]
        hit = app_lookup(titles, [orig], year)
        if str(mid) not in known and (not hit or titles[hit]["s"] != titles[key]["s"]):
            out[str(mid)] = dict(titles[key])
    return out


# ---------------------------------------------------------------------------
# ids — TMDB 로 맞춘 것
# ---------------------------------------------------------------------------
#
# 앱은 TMDB 의 원제와 한국어 제목으로만 titles 를 찾는다. 그래서 원제가 한글·가나인 영화는
# aftercredits 에 영어 제목으로 실려 있어도 못 찾는다. 여기서 TMDB 의 영어 제목으로 미리
# 짝을 맞춰 id 로 실어 둔다.

MAX_REQUESTS = 950          # 하루 한 번. 재시도까지 쳐도 1,000번쯤에 그치게 둔다
WORKERS = 8
MIN_VOTES = 30              # 투표가 이보다 적은 작품은 짝을 맞출 만큼 정보가 없고 찾는 사람도 드물다
# 원어 → 투표 많은 순으로 볼 쪽수 (한 쪽 20편). 한국·일본은 검색이 가장 잦은데 원제로는 못 찾는다.
LANGUAGE_PAGES = {
    "ko": 45, "ja": 75, "fr": 40, "es": 35, "it": 25, "de": 20, "zh": 15, "cn": 10, "hi": 12,
    "ru": 8, "pt": 8, "sv": 6, "da": 6, "no": 5, "pl": 5, "tr": 5, "nl": 4, "th": 4, "id": 3,
    "ta": 3, "te": 3, "fa": 2, "fi": 2, "ar": 2, "cs": 2, "hu": 2, "is": 1, "he": 1, "el": 1, "vi": 1,
}
RECENT_PAGES = {"ko": 5, "ja": 5}  # 최근작은 투표가 적어 위 순서에 안 걸린다. 인기순으로 따로 본다
KEYWORD_IDS = {"a": 179430, "d": 179431}  # aftercreditsstinger · duringcreditsstinger (sources.py)
KEYWORD_PAGES = 45          # 넉넉한 상한. 지금은 합쳐 60쪽쯤이다
SEARCH_PAGES = 3            # 동명 작품을 찾을 때 볼 검색 쪽수
# 이름이 같은 다른 작품이 있어도, 이쪽이 이만큼 더 알려졌고 저쪽이 무명이면 짝으로 인정한다.
RIVAL_MAX_VOTES = 10
RIVAL_RATIO = 20


class Budget:
    """TMDB 요청 수를 센다. 상한을 넘으면 None 을 돌려준다 (여러 스레드가 함께 쓴다)."""

    def __init__(self, get, limit=MAX_REQUESTS):
        self._get, self.limit, self.used, self._lock = get, limit, 0, threading.Lock()

    def __call__(self, path, **params):
        with self._lock:
            if self.used >= self.limit:
                return None
            self.used += 1
        return self._get(path, **params)


def year_of(movie):
    y = (movie.get("release_date") or "")[:4]
    return int(y) if y.isdigit() else None


def is_latin(s):
    """로마자로만 된 제목인가. '7번방의 선물' 은 정규화하면 '7' 만 남아 엉뚱한 작품과 맞는다."""
    return not any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN") for c in s or "")


def match_title(s):
    """짝을 맞추는 데 쓸 정규화 제목. 쓸 수 없는 제목이면 빈 문자열."""
    return normalize_title(s) if s and is_latin(s) else ""


def app_lookup(titles, names, year):
    """앱의 찾기 규칙 중 titles 쪽 (contract: 제목 차례로, 연도 [y, y-1, y+1, ""] 차례로)."""
    for name in names:
        n = match_title(name)  # '님포매니악: 볼륨 1' 은 정규화하면 '1' 만 남는다. 앱도 이런 제목은 찾지 않는다.
        if not n:
            continue
        for y in ([year, year - 1, year + 1, ""] if year else [""]):
            if f"{n}|{y}" in titles:
                return f"{n}|{y}"
    return None


def discover(get):
    """TMDB 에서 후보를 모은다. ({id: movie}, {id: 키워드 위치들}). movie 의 title 은 영어 제목이다."""
    queries = []  # (키워드 위치, 볼 쪽수, 조건)
    for lang, pages in LANGUAGE_PAGES.items():
        queries.append((None, pages, {"with_original_language": lang, "sort_by": "vote_count.desc", "vote_count.gte": MIN_VOTES}))
    for lang, pages in RECENT_PAGES.items():
        queries.append((None, pages, {"with_original_language": lang, "sort_by": "popularity.desc"}))
    for pos, kw in KEYWORD_IDS.items():
        # 투표가 거의 없는 작품의 키워드는 한 사람이 단 것이라 믿지 않는다
        queries.append((pos, KEYWORD_PAGES, {"with_keywords": kw, "sort_by": "vote_count.desc", "vote_count.gte": MIN_VOTES}))

    def fetch(job):
        pos, page, q = job
        return pos, get("/discover/movie", language="en-US", include_adult="false", page=page, **q) or {}

    movies, keywords = {}, {}
    with ThreadPoolExecutor(WORKERS) as pool:
        first = list(pool.map(fetch, [(pos, 1, q) for pos, _, q in queries]))
        rest = [(pos, p, q) for (pos, pages, q), (_, res) in zip(queries, first)
                for p in range(2, min(pages, res.get("total_pages") or 1) + 1)]
        for pos, res in [*first, *pool.map(fetch, rest)]:
            for m in res.get("results") or []:
                movies[m["id"]] = m
                if pos:
                    keywords.setdefault(m["id"], set()).add(pos)
    if not movies or not keywords:
        raise RuntimeError("TMDB 목록이 비었습니다")  # 정상 응답인데 비면 조회 조건이 깨진 것이다
    return movies, keywords


def names_of(movie):
    return {n for n in (match_title(movie.get("title")), match_title(movie.get("original_title"))) if n}


def rivals_of(movie, name, years, pool):
    """이름이 같고 연도도 맞아서 헷갈릴 수 있는 다른 작품들."""
    return [
        o for o in pool
        if o["id"] != movie["id"]
        and name in names_of(o)
        and (year_of(o) is None or any(abs(year_of(o) - y) <= 1 for y in years))
        # 개봉일도 투표도 없는 자리표시 항목은 어느 글의 주인일 수 없다
        and (year_of(o) or (o.get("vote_count") or 0) > 0)
    ]


def is_clear(movie, rivals):
    """동명 작품이 있어도 이 작품이라고 볼 수 있는가."""
    votes = movie.get("vote_count") or 0
    return all((o.get("vote_count") or 0) <= RIVAL_MAX_VOTES and votes >= RIVAL_RATIO * max(o.get("vote_count") or 0, 1)
               for o in rivals)


def match_movies(movies, everyone, titles, get):
    """원어가 영어가 아닌 작품(movies)을 영어 제목 + 연도로 titles 와 맞춘다.

    제목이 같다고 같은 작품은 아니다 — 한국 영화 '콜'(The Call, 2020)과 같은 해의 미국 영화
    The Call 이 그렇다. 그래서 세 가지를 모두 요구한다:
      1. 정규화한 영어 제목이 정확히 같고, 연도 ±1 안의 titles 항목들이 같은 판정이다.
      2. TMDB 검색으로 이름과 연도가 같은 다른 작품이 없는지 확인한다(언어 상관없이).
      3. 확인하지 못했으면(요청 상한) 맞추지 않는다.
    돌려주는 값: ({id: titles 키}, 거절 [(movie, key, 이유)], 확인하지 못한 id 들)
    """
    cands = []
    for m in sorted(movies.values(), key=lambda m: -(m.get("vote_count") or 0)):
        year, name = year_of(m), match_title(m.get("title"))
        if m.get("original_language") == "en" or not year or not re.search(r"[a-z]", name):
            continue
        keys = [f"{name}|{y}" for y in (year - 1, year, year + 1) if f"{name}|{y}" in titles]
        # 원제가 로마자면 앱이 제목으로 이미 찾는다. 그런 작품에 요청을 쓰지 않는다.
        if keys and app_lookup(titles, [m.get("original_title")], year) not in keys:
            cands.append((m, name, keys))

    by_name = {}
    for m in everyone.values():
        for n in names_of(m):
            by_name.setdefault(n, []).append(m)

    matched, rejected, unchecked = {}, [], set()

    def search(m, year):
        """그해에 나온 이름이 비슷한 작품들. 요청 상한에 걸리면 None."""
        # 관사를 떼고 찾는다. 'The Imaginary' 로 찾으면 같은 이름으로 정규화되는 'Imaginary' 가 안 나온다.
        query = re.sub(r"^(the|a|an)\s+", "", m["title"], flags=re.I)
        found = []
        for page in range(1, SEARCH_PAGES + 1):
            res = get("/search/movie", query=query, language="en-US", include_adult="false", primary_release_year=year, page=page)
            if res is None:
                return None
            found += res.get("results") or []
            if page >= (res.get("total_pages") or 1):
                break
        return found

    def check(cand):
        m, name, keys = cand
        if len({titles[k]["s"] for k in keys}) > 1:
            return cand, "titles 에 판정이 다른 후보가 둘 이상", None
        # 연도가 맞는 글을 먼저, 그다음 aftercredits 를
        keys.sort(key=lambda k: (split_key(k)[1] != year_of(m), titles[k]["src"] != SRC_AC))
        if titles[keys[0]]["src"] == SRC_MS and split_key(keys[0])[1] != year_of(m):
            # mediastinger 에는 게임 글도 섞여 있다. 연도까지 다르면 같은 이름의 게임이기 쉽다
            # (영화 荡寇风云 2017 ↔ 게임 God of War 2018). TMDB 검색으로는 게임을 못 거른다.
            return cand, "mediastinger 글인데 연도가 다름", None
        years = {year_of(m), *(split_key(k)[1] for k in keys)}
        rivals = rivals_of(m, name, years, by_name.get(name, []))
        if is_clear(m, rivals):
            # 연도를 지정해야 흔한 제목에서도 그해 작품이 앞쪽에 든다.
            for y in sorted(years):
                found = search(m, y)
                if found is None:
                    return cand, None, None
                rivals += rivals_of(m, name, years, found)
        if not is_clear(m, rivals):
            names = {o["id"]: f"#{o['id']} {o.get('original_title')} ({year_of(o)}, 투표 {o.get('vote_count')})" for o in rivals}
            return cand, "동명 작품: " + ", ".join(names.values()), None
        return cand, "", keys[0]

    with ThreadPoolExecutor(WORKERS) as pool:
        for (m, _, keys), why, key in pool.map(check, cands):
            if key:
                matched[m["id"]] = key
            elif why is None:
                unchecked.add(m["id"])
            else:
                rejected.append((m, keys[0], why))

    # 두 작품이 같은 글을 가리키면 어느 쪽인지 모르는 것이다.
    by_key = {}
    for mid, key in matched.items():
        by_key.setdefault(key, []).append(mid)
    for key, mids in by_key.items():
        if len(mids) > 1:
            for mid in mids:
                rejected.append((movies[mid], key, "같은 글에 두 작품이 맞음"))
                del matched[mid]
    return matched, rejected, unchecked


def tmdb_ids(titles, known, get):
    """TMDB 로 채운 ids 와 검토용 기록. known 은 이미 판정이 있는 id 들이다."""
    movies, keywords = discover(get)
    matched, rejected, unchecked = match_movies(
        {i: m for i, m in movies.items() if str(i) not in known}, movies, titles, get)

    out, report = {}, {"matched": [], "keyword": [], "rejected": [], "conflict": []}

    def row(m, key=None, why=None):
        return {"id": m["id"], "title": m.get("title"), "original": m.get("original_title"),
                "lang": m.get("original_language"), "date": m.get("release_date"), "votes": m.get("vote_count"),
                **({"key": key, "s": titles[key]["s"], "u": titles[key].get("u")} if key else {}), **({"why": why} if why else {})}

    for mid, key in matched.items():
        m = movies[mid]
        if titles[key]["s"] == "no" and mid in keywords:
            report["conflict"].append(row(m, key, "키워드는 있음"))
            continue
        out[str(mid)] = dict(titles[key])
        report["matched"].append(row(m, key))
    report["rejected"] = [row(m, key, why) for m, key, why in rejected]

    # 그래도 못 찾는 작품은 TMDB 키워드로 '있음'만 채운다. 키워드가 없는 것은 '없음'이 아니다.
    # 영어 제목으로 걸리는 글이 있으면(짝이라고 확신하지 못해 뺀 것 포함) 건드리지 않는다 —
    # id 로 실은 판정은 제목으로 찾은 판정을 이기므로 aftercredits 의 '없음'을 덮게 된다.
    for mid, pos in keywords.items():
        m = movies[mid]
        if str(mid) in known or str(mid) in out or mid in matched or not year_of(m):
            continue
        if app_lookup(titles, [m.get("original_title"), m.get("title")], year_of(m)):
            continue
        out[str(mid)] = entry("yes", "d" in pos, "a" in pos, SRC_KW, f"https://www.themoviedb.org/movie/{mid}")
        report["keyword"].append({**row(m), "pos": sorted(pos)})
    settled = {str(i) for i in movies} - {str(i) for i in unchecked}
    return out, settled, report


def previous_tmdb_ids(previous, titles, known, settled=None):
    """이전 산출물에서 TMDB 로 채웠던 몫.

    settled 가 None 이면(TMDB 실패·토큰 없음) 전부, 아니면 이번에 결론을 내지 못한 작품만
    돌려준다 — 투표 순위가 밀려 후보에서 빠졌다고 이미 맞춰 둔 사실까지 사라지면 안 된다.
    판정은 옛 값이 아니라 같은 글(u)의 지금 값을 쓴다. 글이 목록에서 빠졌으면 같이 뺀다.
    """
    by_url = {e["u"]: e for e in titles.values() if e.get("u")}
    out = {}
    for key, e in (previous.get("ids") or {}).items():
        if key in known or (settled is not None and key in settled):
            continue
        if e.get("src") == SRC_KW:
            if settled is None:
                out[key] = e
        elif e.get("src") in (SRC_AC, SRC_MS) and e.get("u") in by_url:
            out[key] = dict(by_url[e["u"]])
    return out


# ---------------------------------------------------------------------------
# 마무리
# ---------------------------------------------------------------------------

def keep_korean(new, old):
    """설명은 한국어만 싣는다. 새 색인의 설명이 영어거나 없으면 이전 산출물의 번역을 이어 쓴다.

    sync_aftercredits.py 는 고쳐진 글을 영어 원문으로 다시 받는다. 그때마다 옮겨 둔 설명이
    사라지지 않게, 판정이 그대로인 동안은 이전 번역을 믿는다.
    """
    for key, e in new.items():
        if has_hangul(e.get("t")):
            continue
        e.pop("t", None)
        prev = old.get(key) or {}
        if e["s"] == "yes" and prev.get("s") == "yes" and has_hangul(prev.get("t")):
            e["t"] = prev["t"]


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def write_if_changed(path, text):
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.write_text(text, encoding="utf-8")
    print(f"  씀: {path} ({len(text.encode()) / 1024:.0f}KB)")


def write_index(index):
    text = dump(index)
    write_if_changed(OUT_PATH, text)
    # 앱 번들용 사본은 앱을 빌드하는 저장소에만 둔다. 데이터 저장소에도 refresh.yml 이 만드는
    # ios/data 폴더가 있고 그 안의 파일은 모두 커밋되므로, 폴더가 아니라 Xcode 설정으로 가린다.
    if (ROOT / "ios" / "project.yml").exists() and (ROOT / "ios" / "data").is_dir():
        write_if_changed(ROOT / "ios" / "data" / "search-index.json", text)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--verdicts", default=str(ROOT / "data" / "verdicts-auto.json"), help="자동 조사 판정 파일 (읽기만)")
    ap.add_argument("--matches", help="TMDB 로 맞춘 목록을 남길 경로 (검토용)")
    args = ap.parse_args(argv)

    data = ROOT / "data"
    previous = load(OUT_PATH, required=False)
    ms_index = load(data / "ms-index.json")
    extra = load(data / "search-extra.json")
    ac_index = load(data / "ac-index.json")
    titles, stats = merge_titles(ac_index, ms_index, extra)
    if len(titles) < MIN_TITLES:
        print(f"titles 가 {len(titles)}편뿐입니다(최소 {MIN_TITLES}). 입력이 깨진 것으로 보고 쓰지 않습니다.")
        return 1
    keep_korean(titles, previous.get("titles") or {})

    hand = {**extra_ids(extra), **override_ids(load(ROOT / "data.overrides.json"))}
    ids = {**auto_ids(load(args.verdicts, required=False)), **ko_ids(load(data / "ko-index.json"))}
    ids = {k: e for k, e in ids.items() if k not in hand}

    get = None
    if os.environ.get("TMDB_READ_TOKEN", "").strip():
        import fetch_movies  # 토큰이 없으면 import 만으로 끝나 버리므로 여기서 부른다
        get = Budget(fetch_movies.get)

    imdb, keys = load(IMDB_PATH, required=False), imdb_keys(ac_index["entries"], titles)
    if get:
        fetch_imdb(imdb, keys, get)
        write_if_changed(IMDB_PATH, dump(imdb))

    names = load(NAMES_PATH, required=False)
    by_number = {str(imdb[i][0]): key for i, key in keys.items() if imdb.get(i)}
    if get:
        try:
            fetch_names(names, ids, get)
            # 원제로는 앱도 못 찾는 작품은 영어 제목으로 같은 작품인지까지 확인해 둔다.
            todo = {int(k): as_movie(k, names[k]) for k in ids if k in names and names[k].get("key") not in titles}
            for mid, key in match_movies(todo, todo, titles, get)[0].items():
                names[str(mid)]["key"] = key
            for k in ids:
                if k in names and k in by_number:
                    names[k]["key"] = by_number[k]
            write_if_changed(NAMES_PATH, dump(names))
        except Exception as e:
            print(f"  TMDB 제목 대조 실패 ({type(e).__name__}: {e}) — 확인해 둔 것만 씁니다")
    ids, held, drop, clashes = cross_check(ids, names, titles, ms_index, previous)
    for key in drop:
        del titles[key]
    ids.update(hand)
    numbered = imdb_ids(keys, imdb, titles, set(ids) | held)
    ids.update(numbered)
    known, base = set(ids) | held, len(ids)

    report = {}
    try:
        if not get:
            raise RuntimeError("TMDB_READ_TOKEN 이 없습니다")
        found, settled, report = tmdb_ids(titles, known, get)
        found.update(previous_tmdb_ids(previous, titles, known, settled))
        print(f"  TMDB 요청 {get.used}번 · 영어 제목으로 맞춤 {len(report['matched'])}편 · 키워드 {len(report['keyword'])}편"
              f" · 동명 작품 등으로 뺌 {len(report['rejected'])}편")
    except Exception as e:
        found = previous_tmdb_ids(previous, titles, known)
        print(f"  TMDB 를 쓰지 못했습니다 ({type(e).__name__}: {e}) — 이전에 맞춘 {len(found)}편을 그대로 씁니다")
    if args.matches:
        pathlib.Path(args.matches).write_text(json.dumps({**report, "clash": clashes}, ensure_ascii=False, indent=1), encoding="utf-8")
    ids.update(found)
    keep_korean(ids, previous.get("ids") or {})

    same = previous.get("version") == VERSION and previous.get("titles") == titles and previous.get("ids") == ids
    now = datetime.datetime.now(KST).isoformat(timespec="seconds")
    write_index({
        "version": VERSION,
        "generatedAt": previous["generatedAt"] if same and previous.get("generatedAt") else now,
        "titles": titles,
        "ids": ids,
    })

    yes = sum(1 for e in titles.values() if e["s"] == "yes")
    print(f"완료 — titles {len(titles)}편 (있음 {yes} · 없음 {len(titles) - yes}), ids {len(ids)}편"
          f" (손 판정·나무위키·자동 조사 {base - len(numbered)} · IMDb 번호 {len(numbered)} · TMDB {len(ids) - base})" + (" · 이전과 같음" if same else ""))
    print(f"  id 판정 중 제목 판정과 어긋나거나 다른 작품 이야기라 뺀 것 {len(clashes)}편 (그중 미확인으로 둔 것 {sum(c['shown'] == '미확인' for c in clashes)}편)")
    print(f"  뺀 mediastinger — 크레딧 중간에 무언가 있는 '없음' {stats['ms_no_during']}편 · aftercredits 와 엇갈림 {stats['ms_vs_ac']}편")
    return 0


if __name__ == "__main__":
    sys.exit(main())
