#!/usr/bin/env python3
"""관객 제보 집계(Cloudflare Worker)를 쿠키 판정으로 바꾼다 — fetch_movies.py 가 부른다.

제보 서버(cloudflare/README.md)의 `GET /rest/v1/movie_tallies` 는 작품별 집계
[{movie_id, up, down, yes, no, during, after}] 를 공개로 돌려준다. movie_id 는 피드의
작품 "id" 와 같다.

**가장 약한 출처다.** 클라이언트 id 를 위조할 수 있어서 한 사람이 여러 명인 척할 수 있고,
제보자가 영화를 끝까지 봤는지도 알 수 없다. 그래서 다른 출처가 아무 답도 못 한 작품에만
쓰고(fetch_movies.main), 다른 출처의 판정을 절대 바꾸지 않는다 — 어긋나면 사람이 보게
목록에만 올린다(contradiction 처리). 설명문은 제보자가 쓴 글을 쓰지 않고 고정 문장만
쓴다 — 익명 입력이 그대로 화면에 실리면 안 된다.

규칙은 예전 로컬 도구(tools/apply_reports.py)와 같다: 최소 3건, 다수 의견 70% 이상.
"""

import json
import os
import pathlib
import sys
import time
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sources  # noqa: E402

DEFAULT_API = "https://cookiecheck-api.jumo-cheer-server.workers.dev"
# 시험 때 로컬 서버로 돌릴 수 있게 환경변수로 덮는다. 운영에서는 설정하지 않는다.
API = os.environ.get("COOKIECHECK_API_URL", "").strip().rstrip("/") or DEFAULT_API

MIN_REPORTS = 3
MIN_RATIO = 0.7

TIMEOUT = 10
ATTEMPTS = 3
BACKOFF = (1.0, 3.0)  # 첫 재시도·둘째 재시도 전 대기(초). 7회/일이라 길게 매달리지 않는다.
MAX_BYTES = 2_000_000  # 응답 상한 — 이상하게 큰 응답을 통째로 메모리에 올리지 않는다.
USER_AGENT = "Mozilla/5.0 (compatible; cookiecheck-feed)"

SOURCE_PREFIX = "관객 제보"

# 설명은 고정 문장이다 (제보자의 글을 쓰지 않는다).
DESC_DURING = "크레딧 중간에 장면이 있다는 관객 제보가 있습니다."
DESC_AFTER = "크레딧이 끝난 뒤 장면이 있다는 관객 제보가 있습니다."
DESC_UNKNOWN_POS = "쿠키 영상이 있다는 관객 제보가 있습니다. 위치는 아직 확인되지 않았습니다."

POS_UNKNOWN = "위치 미확인"

OVERRIDE_FIELDS = ("status", "cookies", "tip", "source", "sourceUrl", "creditsLen")


def is_report_source(source):
    """판정의 출처 문구가 관객 제보인가. 이월·조사 대상 선정에서 구분하는 기준이다."""
    return isinstance(source, str) and source.startswith(SOURCE_PREFIX)


# ---------------------------------------------------------------------------
# 서버 조회
# ---------------------------------------------------------------------------

def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        body = r.read(MAX_BYTES + 1)
        status = r.status
    if len(body) > MAX_BYTES:
        raise ValueError("응답이 너무 큼")
    return status, body


def _with_retries(fn, sleep=time.sleep):
    """fn() 을 ATTEMPTS 번까지 시도한다. 마지막 예외를 그대로 올린다."""
    last = None
    for i in range(ATTEMPTS):
        try:
            return fn()
        except Exception as e:  # 네트워크·HTTP 오류·JSON 오류 모두 같은 취급
            last = e
            if i < ATTEMPTS - 1:
                sleep(BACKOFF[min(i, len(BACKOFF) - 1)])
    raise last


def _is_count(v):
    # bool 은 int 의 하위 클래스라 따로 거른다.
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def parse_tallies(payload):
    """서버 응답을 {movie_id: {yes, no, during, after}} 로. 이상한 항목은 건너뛴다.

    같은 movie_id 가 두 번 나오면 어느 쪽이 맞는지 모르므로 둘 다 버린다.
    목록이 아니면 ValueError.
    """
    if not isinstance(payload, list):
        raise ValueError("목록이 아님")
    out, dup = {}, set()
    for item in payload:
        if not isinstance(item, dict):
            continue
        mid = item.get("movie_id")
        if not isinstance(mid, str) or not mid.strip():
            continue
        if not (_is_count(item.get("yes")) and _is_count(item.get("no"))):
            continue
        during, after = item.get("during", 0), item.get("after", 0)
        if not (_is_count(during) and _is_count(after)):
            continue
        if mid in out or mid in dup:
            dup.add(mid)
            out.pop(mid, None)
            continue
        out[mid] = {"yes": item["yes"], "no": item["no"], "during": during, "after": after}
    return out


def fetch_tallies(base=None, sleep=time.sleep):
    """(집계 dict, 오류 문자열 | None). 실패하면 ({}, 사유) — 피드는 어쨌든 만들어야 한다.

    /health 가 200 + {"ok":true} 가 아니면(DB 가 안 만들어졌을 때 등) 집계도 믿지 않는다.
    """
    base = (base or API).rstrip("/")

    def health():
        status, body = _get(base + "/health")
        if status != 200 or json.loads(body).get("ok") is not True:
            raise ValueError(f"/health 가 ok 가 아님 (HTTP {status})")

    def tallies():
        status, body = _get(base + "/rest/v1/movie_tallies?select=*")
        if status != 200:
            raise ValueError(f"HTTP {status}")
        return parse_tallies(json.loads(body))

    try:
        _with_retries(health, sleep)
    except Exception as e:
        return {}, f"/health 실패 — {type(e).__name__}: {e}"
    try:
        return _with_retries(tallies, sleep), None
    except Exception as e:
        return {}, f"movie_tallies 실패 — {type(e).__name__}: {e}"


# ---------------------------------------------------------------------------
# 판정
# ---------------------------------------------------------------------------

def verdict_from_tally(t):
    """집계 하나 → 판정 dict (status·cookies·tip·source·sourceUrl). 규칙에 못 미치면 None.

    정수로만 비교한다 — 7/10 이 부동소수점 때문에 0.7 에 못 미치는 일이 없게.
    """
    yes, no = t["yes"], t["no"]
    total = yes + no
    if total < MIN_REPORTS:
        return None
    pct = round(MIN_RATIO * 100)
    source = f"{SOURCE_PREFIX} {total}건"
    if yes * 100 >= pct * total:
        cookies = []
        # 위치는 있음 제보 중 절반 이상이 꼽은 것만. 둘 다 절반 이상일 수 있다
        # (중간·종료 후 쿠키가 둘 다 있는 영화에서 제보자가 둘 다 적는 경우).
        if t.get("during", 0) * 2 >= yes:
            cookies.append({"pos": sources.POS_DURING, "len": "", "desc": DESC_DURING})
        if t.get("after", 0) * 2 >= yes:
            cookies.append({"pos": sources.POS_AFTER, "len": "", "desc": DESC_AFTER})
        if not cookies:
            cookies = [{"pos": POS_UNKNOWN, "len": "", "desc": DESC_UNKNOWN_POS}]
        return {"status": "yes", "cookies": cookies, "tip": "", "source": source, "sourceUrl": None}
    if no * 100 >= pct * total:
        return {"status": "no", "cookies": [], "tip": sources.TIP_NONE, "source": source, "sourceUrl": None}
    return None


def apply_to_movies(movies, tallies, overrides, today):
    """미확인 작품에만 제보 판정을 싣는다. (싣은 작품 목록, 어긋난 작품 목록) 을 돌려준다.

    건드리지 않는 작품: 출처 충돌(_conflict), override 가 status 를 정한 작품(사람이
    이미 판단했다), 아직 개봉 전인 작품(개봉 전 제보는 장난이 쉽다).
    다른 출처의 판정이 있는 작품은 **절대 바꾸지 않는다.** 제보가 그 판정을 규칙대로
    뒤집는 쪽이면(있음↔없음) 어긋난 작품 목록에 담아 사람이 보게 한다.
    """
    applied, contradictions = [], []
    for m in movies:
        # 판정 필드를 하나라도 적은 override 는 사람이 손댄 작품이다 (status 만이 아니다 —
        # tip 만 적은 override 도 제보 판정이 덮어쓰면 안 된다).
        ov = overrides.get(str(m["tmdbId"]), {})
        if m.get("_conflict") or any(k in ov for k in OVERRIDE_FIELDS):
            continue
        if not m.get("releaseDate") or m["releaseDate"] > today:
            continue
        t = tallies.get(m["id"])
        v = verdict_from_tally(t) if t else None
        if not v:
            continue
        if m["status"] == "unknown":
            m.update(v)
            m["_fromReports"] = True
            applied.append(m)
        elif m["status"] != v["status"] and not is_report_source(m.get("source")):
            contradictions.append({
                "tmdbId": m["tmdbId"], "title": m["title"], "boRank": m.get("boRank"),
                "releaseDate": m.get("releaseDate"), "feed": m["status"], "feedSource": m.get("source") or "?",
                "reports": v["status"], "yes": t["yes"], "no": t["no"],
            })
    return applied, contradictions


# ---------------------------------------------------------------------------
# 어긋난 작품 알림 — 이미 알린 것은 다시 알리지 않는다
# ---------------------------------------------------------------------------

def load_state(path):
    try:
        d = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def split_new(contradictions, state):
    """(새로 알릴 것, 갱신된 상태). 피드·제보 판정이 모두 같으면 이미 알린 것이다.

    피드는 바뀌지 않으므로(제보가 다른 출처를 덮지 않는다) 충돌 보류처럼 피드 필드로
    '이미 알림'을 알아볼 수 없다. 그래서 작은 상태 파일을 커밋해 둔다. 어긋남이 풀리면
    (제보가 갈리거나 사람이 override 로 정하면) 상태에서 빠지고, 나중에 다시 어긋나면
    다시 알린다.
    """
    new_state, fresh = {}, []
    for c in contradictions:
        key = str(c["tmdbId"])
        new_state[key] = {"feed": c["feed"], "reports": c["reports"]}
        if state.get(key) != new_state[key]:
            fresh.append(c)
    return fresh, new_state


def contradictions_markdown(fresh):
    if not fresh:
        return ""
    names = {"yes": "있음", "no": "없음"}
    lines = ["## 관객 제보와 어긋난 판정 (피드는 그대로 둠)", ""]
    for c in fresh:
        rank = f"{c['boRank']}위 · " if c.get("boRank") else ""
        lines.append(f"### {c['title']} ({rank}개봉 {c.get('releaseDate') or '?'} · tmdbId `{c['tmdbId']}`)")
        lines.append("")
        lines.append(f"- 피드: **{names[c['feed']]}** ({c['feedSource']})")
        lines.append(f"- 관객 제보: **{names[c['reports']]}** (있음 {c['yes']} · 없음 {c['no']})")
        lines.append("")
    lines += [
        "---",
        "관객 제보는 가장 약한 출처라 다른 출처의 판정을 바꾸지 않았습니다. 피드가 틀렸다면 `data.overrides.json` 에"
        " tmdbId 를 키로 적어 주세요. 이 목록은 같은 어긋남을 다시 올리지 않습니다.",
    ]
    return "\n".join(lines) + "\n"
