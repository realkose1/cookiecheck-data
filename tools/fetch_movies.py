#!/usr/bin/env python3
"""data.js 갱신 — TMDB에서 한국 현재 상영작을 받아온다.

별도 프로젝트 SweetSpot 의 TMDBService.swift 와 같은 방식이다:
  - /movie/now_playing?region=KR&language=ko-KR 로 목록을 받고
  - 작품 상세(append_to_response=release_dates)의 KR 항목에서 실제 국내 개봉일을 뽑는다
    (type 우선순위 3 극장 > 2 극장 제한 > 1 프리미어, 같은 type 안에서는 최소값)

now_playing 이 빠뜨린 KOBIS 박스오피스 TOP 10 작품은 제목으로 /search/movie 를
다시 쳐서 보충한다 — TMDB 의 '현재 상영작' 판단과 실제 국내 상영관은 자주 어긋난다.

쿠키(쿠키 영상) 정보는 TMDB에 없어서 tools/sources.py 가 따로 채운다.
aftercredits(색인 우선) · mediastinger 색인 · 나무위키 색인 · 자동 조사(data/verdicts-auto.json)
· TMDB 키워드의 답을 모두 모아 대조하고(enrich / resolve_answers), 있음/없음이 엇갈리면
미확인으로 둔다. 아무도 답하지 않으면 라이브 나무위키를 본다. data.overrides.json 은 항상 이긴다.

나무위키는 색인을 먼저 본다. GitHub Actions 러너 IP 가 나무위키에 막혀 있어서
라이브 조회는 러너에서 늘 실패하기 때문이다 — 색인은 나무위키가 닿는 곳(맥)에서
tools/sync_namu.py 가 채우고 tools/publish_index.sh 가 올린다.

사용법:
  export TMDB_READ_TOKEN="<TMDB v4 read access token>"
  python3 tools/fetch_movies.py

토큰은 이 저장소의 ios/Config/Secrets.xcconfig 에 있다:
  grep '^TMDB_READ_TOKEN' ios/Config/Secrets.xcconfig
"""

import datetime
import http.client
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import reports  # noqa: E402
import sources  # noqa: E402

API = "https://api.themoviedb.org/3"
ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_MOVIES = 18
CONFLICTS_PATH = "/tmp/conflicts.md"  # 새 출처 충돌 목록 (워크플로가 이슈로 올린다)
# 아래 둘은 '비어 있음 = 정상, 없음 = 확인하기 전에 죽음' 으로 읽힌다. 워크플로는 파일이
# 없을 때 이슈를 닫지 않는다 — 모르는 채로 '해결됐다'며 닫으면 안 되기 때문이다.
SERVER_ALERT_PATH = "/tmp/server-alert.md"  # 제보 서버에 닿지 못했을 때의 사유
FEED_WARNINGS_PATH = "/tmp/feed-warnings.md"  # '있음인데 쿠키 목록이 비어' 경고 모음
# 관객 제보가 다른 출처와 어긋난 작품 중 이미 알린 것. 피드를 바꾸지 않아 피드에서는 알 수 없다.
REPORT_CONFLICTS_PATH = ROOT / "data" / "report-conflicts.json"
PAGES = (1, 2)

# TMDB 가 잠깐 끊겼을 때 다시 시도하기까지의 대기(초). 첫 목록 조회가 한 번 실패하면 그
# 회차의 피드가 통째로 안 만들어진다 (2026-12-26 에 시작 1초 만에 죽었다).
GET_RETRY_WAITS = (2, 5, 15)

TOKEN = os.environ.get("TMDB_READ_TOKEN", "").strip()
if not TOKEN:
    sys.exit("TMDB_READ_TOKEN 환경변수가 필요합니다. (docstring 참고)")


def get(path, **params):
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {TOKEN}", "accept": "application/json"}
    )
    for wait in (*GET_RETRY_WAITS, None):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            # 4xx 는 다시 물어도 같은 답이다 (429 만 잠깐 기다리면 풀린다).
            if wait is None or (e.code < 500 and e.code != 429):
                raise
            err = e
        except (OSError, http.client.HTTPException, ValueError) as e:  # 연결 끊김·시간 초과·잘린 응답
            if wait is None:
                raise
            err = e
        print(f"  TMDB 재시도 {wait}초 뒤 ({path}): {type(err).__name__}: {err}")
        time.sleep(wait)


def kr_release_date(detail):
    """KR 극장 개봉일. 없으면 TMDB 기본 release_date 로 폴백."""
    for country in detail.get("release_dates", {}).get("results", []):
        if country["iso_3166_1"] != "KR":
            continue
        entries = country["release_dates"]
        for preferred in (3, 2, 1):
            dates = [e["release_date"][:10] for e in entries if e["type"] == preferred]
            if dates:
                return min(dates)
        dates = [e["release_date"][:10] for e in entries]
        if dates:
            return min(dates)
    return detail.get("release_date") or None


def slug(detail):
    """영문 원제에서 안정적인 id 를 만든다.

    한국어/일본어 원제는 ascii 를 거의 남기지 않으므로 (예: "오케이 마담 2" -> "2")
    알파벳이 3자 미만이면 읽기 좋은 id 를 포기하고 tmdb-<id> 로 간다.
    """
    src = detail.get("original_title") or detail.get("title") or ""
    keep = [c.lower() if c.isascii() and c.isalnum() else "-" for c in src]
    s = "".join(keep).strip("-")
    while "--" in s:
        s = s.replace("--", "-")
    s = s[:32].strip("-")
    if sum(c.isalpha() for c in s) < 3:
        return f"tmdb-{detail['id']}"
    return s


def build(detail, today):
    kr = kr_release_date(detail)
    directors = [c["name"] for c in detail.get("credits", {}).get("crew", []) if c.get("job") == "Director"]
    genres = [g["name"] for g in detail.get("genres", [])]
    runtime = detail.get("runtime") or 0

    original = detail.get("release_date") or ""
    original_year = original[:4] if original else ""

    # 화면에는 장르와 러닝타임만 보여준다. 감독·개봉일은 쿠키 유무를 확인하러 온
    # 사람에게 소음이라 숨겼다 — 감독은 나무위키 문서 대조(_directors), 개봉일은
    # 정렬(releaseDate)에 내부적으로만 쓰인다.
    meta = " · ".join(genres[:3]) or "정보 없음"
    meta2 = f"{runtime}분" if runtime else ""

    return {
        "id": slug(detail),
        "tmdbId": detail["id"],
        "title": detail.get("title") or detail.get("original_title"),
        "meta": meta,
        "meta2": meta2,
        "posterPath": detail.get("poster_path"),
        "releaseDate": kr,
        # 박스오피스 TOP 10 에 든 작품만 채워진다.
        "audience": None,
        "boRank": None,
        # 쿠키 정보는 TMDB에 없다 — enrich() 가 채운다.
        "status": "unknown",
        "creditsLen": None,
        "cookies": [],
        "tip": sources.TIP_UNKNOWN,
        "source": "",
        # enrich() 전용, 출력 전에 제거된다.
        "_originalTitle": detail.get("original_title"),
        "_originalYear": original_year,
        "_directors": directors,
        "_keywords": {k["name"] for k in detail.get("keywords", {}).get("keywords", [])},
    }


def boxoffice_backfill(bo_index, matched, movies, today):
    """어느 작품에도 안 붙은 KOBIS 항목을 TMDB 에서 직접 찾아 목록에 보충한다.

    작품 목록이 now_playing 하나뿐이면, TMDB 가 상영 종료로 판단했거나 제목이
    안 맞는 TOP 10 작품은 관객수가 아무리 많아도 앱에서 통째로 사라진다.
    박스오피스 화면이 1·3·7위만 보여 주던 이유다.

    확실한 후보가 없으면 그 항목은 건너뛴다 — 1위 자리에 엉뚱한 영화를 앉히느니
    비어 있는 편이 낫다.
    """
    leftovers = [(k, e) for k, e in bo_index.items() if k not in matched]
    if not leftovers:
        return []

    by_id = {m["tmdbId"]: m for m in movies}
    added = []
    for _key, entry in sorted(leftovers, key=lambda kv: kv[1]["rank"] or 99):
        label = f"{entry['rank']}위 '{entry['title']}'"
        found = sources.boxoffice_tmdb_search(entry["title"], entry["openDt"], get)
        if not found:
            print(f"  박스오피스 {label} — TMDB 에 확실한 후보가 없어 건너뜀")
            continue

        exist = by_id.get(found["id"])
        if exist:
            # now_playing 에는 있었는데 제목 표기가 달라 못 붙은 경우다
            # (KOBIS 와 TMDB 의 부제·띄어쓰기 차이). 새로 만들지 말고 붙이기만 한다.
            exist["audience"], exist["boRank"] = entry["audience"], entry["rank"]
            print(f"  박스오피스 {label} — 제목 표기만 달랐음, '{exist['title']}' 에 연결")
            continue

        try:
            detail = get(
                f"/movie/{found['id']}",
                language="ko-KR",
                append_to_response="credits,release_dates,keywords",
            )
        except Exception as e:
            print(f"  박스오피스 {label} — TMDB 상세 조회 실패: {e}")
            continue

        m = build(detail, today)
        # 개봉일은 정렬 키다. TMDB 에 국내 개봉일이 없으면 KOBIS 개봉일로 채운다.
        if not m["releaseDate"]:
            o = entry["openDt"]
            m["releaseDate"] = f"{o[:4]}-{o[4:6]}-{o[6:8]}"
        m["audience"], m["boRank"] = entry["audience"], entry["rank"]
        by_id[m["tmdbId"]] = m
        added.append(m)
        print(f"  박스오피스 {label} — now_playing 에 없어 TMDB #{m['tmdbId']} '{m['title']}' 로 보충")
    return added


def stale_backfill(prev_all, movies, today):
    """직전 집계를 그대로 쓰는 회차에서, 목록에서 사라진 박스오피스 진입작을 되살린다.

    KOBIS 조회가 실패하면 bo_index 가 비어 역검색할 제목조차 없다. 하지만 직전
    피드에는 관객수와 순위가 남아 있으니, now_playing 에서 빠진 작품만 TMDB
    상세로 다시 만들어 붙인다 — 이름 해석이 한 번 흔들렸다고 1·2위가 화면에서
    사라지면 안 된다.
    """
    have = {m["tmdbId"] for m in movies}
    added = []
    for tmdb_id, p in prev_all.items():
        if tmdb_id in have or not p.get("audience"):
            continue
        try:
            detail = get(
                f"/movie/{tmdb_id}",
                language="ko-KR",
                append_to_response="credits,release_dates,keywords",
            )
        except Exception as e:
            print(f"  직전 박스오피스 {p.get('title')} 복원 실패: {e}")
            continue
        m = build(detail, today)
        m["releaseDate"] = m["releaseDate"] or p.get("releaseDate") or today
        m["audience"], m["boRank"] = p["audience"], p.get("boRank")
        added.append(m)
    if added:
        print(f"  직전 집계에서 박스오피스 {len(added)}편 복원 ({', '.join(m['title'] for m in added)})")
    return added


def load_auto_verdicts(path):
    """tools/research.py 가 남긴 자동 조사 판정. 없으면 빈 dict.

    main() 에서 **한 번만** 읽는다 (ko_index 와 같은 이유 — enrich() 는 스레드
    풀에서 돌아 파일을 여러 번 파싱하게 된다).
    """
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def auto_verdict_lookup(tmdb_id, verdicts):
    """자동 조사 판정에서 쿠키 정보를 꺼낸다. 판정이 없으면 None.

    'unknown' 기록은 **무시한다.** 그건 '조사했지만 근거를 못 찾았다'는 재조사
    일정표일 뿐 판정이 아니다 — 여기서 쓰면 뒤의 나무위키·TMDB 키워드 조회를
    막아버린다.
    """
    rec = (verdicts or {}).get(str(tmdb_id))
    if not rec or rec.get("status") not in ("yes", "no"):
        return None
    return {
        "status": rec["status"],
        "cookies": rec.get("cookies", []),
        "tip": rec.get("tip", ""),
        "source": rec.get("source", ""),
        "sourceUrl": rec.get("sourceUrl"),
    }


# 출처 우선순위. **판정을 고르는 순서가 아니다** — 판정은 모든 출처의 답을 모아
# 대조해서 정한다(resolve_answers). 이 순서는 답이 서로 맞을 때 화면에 보일 출처
# (설명·위치·링크)를 고르는 데만 쓴다. 위치·설명이 구체적인 출처일수록 앞이다:
#   ac   aftercredits — 편집자가 중간/종료 후를 각각 Yes/No 로 적고 설명을 단다.
#   ms   mediastinger — 글마다 분류가 있지만 '종료 후' 분류만 담는다(sync_mediastinger.py).
#   ko   나무위키 색인 — 자유 서술 휴리스틱. 위치는 서술에 있을 때만.
#   auto 자동 조사 — 인용문 대조를 통과한 기록이지만 위치는 대개 미확인.
#   namu 나무위키 라이브 — 색인과 같은 휴리스틱(러너에서는 막힌다).
#   kw   TMDB 키워드 — '있음'만, 태깅이 성기다.
# data.overrides.json 은 이 목록에 없다. 조회가 끝난 뒤 main() 이 덮어쓰므로 항상 이긴다.
SOURCE_ORDER = ("ac", "ms", "ko", "auto", "namu", "kw")

# 피드에 실을 필드. 조회 결과의 matchedTitle·scope 같은 내부 값은 싣지 않는다.
HIT_FIELDS = ("status", "cookies", "tip", "source", "sourceUrl")


def _has_position(hit):
    return any(c.get("pos") in (sources.POS_DURING, sources.POS_AFTER) for c in hit.get("cookies") or [])


def resolve_answers(answers):
    """모은 답 [(tag, hit), ...] 을 하나로 정한다. (hit | None, 충돌 목록 | None) 을 돌려준다.

    **처음 답한 출처를 쓰지 않는 이유.** 예전에는 위 순서대로 물어 처음 답한 쪽을
    썼다. 그러면 앞 출처가 한 번 답을 못 하면(검색 순위 밖으로 밀림 등) 뒤 출처의
    정반대 판정이 그대로 실렸고, 같은 작품이 하루에도 몇 번씩 '있음' ↔ '없음'으로
    뒤집혔다. 이제는 모두 모아 있음/없음이 엇갈리면 어느 쪽도 싣지 않는다 —
    틀린 판정은 없느니만 못하다. 엇갈린 작품은 미확인 + 안내 문구로 두고 사람이 본다.

    mediastinger 의 '없음'(scope='after')은 '종료 후 장면이 없다'는 뜻뿐이라
    - '종료 후' 쿠키가 있다는 답과만 충돌로 치고,
    - 그 자체로는 '없음' 판정이 되지 않는다(중간 쿠키를 모른다).
    """
    yes = [(t, h) for t, h in answers if h["status"] == "yes"]
    full_no = [(t, h) for t, h in answers if h["status"] == "no" and h.get("scope") != "after"]
    after_no = [(t, h) for t, h in answers if h["status"] == "no" and h.get("scope") == "after"]

    clash = []
    if yes and full_no:
        clash = yes + full_no
    elif after_no:
        claims_after = [(t, h) for t, h in yes if any(c.get("pos") == sources.POS_AFTER for c in h["cookies"])]
        if claims_after:
            clash = claims_after + after_no
    if clash:
        return None, clash

    def rank(pair):
        return SOURCE_ORDER.index(pair[0])

    if yes:
        # 다 '있음'이면 위치가 구체적인 출처를 고른다 — 나무위키 '위치 미확인'과
        # aftercredits '중간·종료 후'가 같이 있으면 후자를 싣는다. 예전에는 어느 쪽이
        # 먼저 답했느냐에 따라 회차마다 둘이 번갈아 실렸다(어벤져스: 둠스데이).
        positioned = [p for p in yes if _has_position(p[1])]
        return min(positioned or yes, key=rank)[1], None
    if full_no:
        return min(full_no, key=rank)[1], None
    return None, None


def enrich(movie, ko_index=None, auto_verdicts=None, ac_index=None, ms_index=None):
    """쿠키 정보를 채운다. 출처의 답을 모두 모아 resolve_answers() 로 정한다.

    어느 쪽도 답하지 않으면 'unknown' 그대로 둔다 — '없음'으로 단정하지 않는다.
    출처끼리 엇갈리면 'unknown' + sources.TIP_CONFLICT 로 두고 movie['_conflict'] 에
    각 출처의 답을 남긴다 (main() 이 /tmp/conflicts.md 로 모은다).

    **나무위키 색인이 라이브보다 먼저인 이유.** GitHub Actions 러너는 나무위키에 막혀
    있어(Cloudflare) 라이브 조회가 영원히 실패한다. data/ko-index.json 은 나무위키가
    닿는 곳에서 미리 확인해 커밋해 둔 판정이라, 러너도 이것만 있으면 한국 영화
    쿠키를 채울 수 있다. 라이브 나무위키는 **다른 출처가 아무 답도 없을 때만** 두드린다
    — 남의 서버 부담을 줄이고(문서당 1초씩 여러 변형을 연다), 러너에서는 어차피 실패한다.

    나무위키 색인에는 항목별 기록 시각이 없어서, 개봉 전에 적힌 판정을 걸러내지는
    못한다(문서가 개봉 전 예상·루머를 적었다가 고쳐지는 경우). 충돌 검사가 그 몫을 대신한다.
    """
    # aftercredits 는 영어 제목으로 색인돼 있다. ko-KR 응답의 title 은 한국어라 못 쓴다.
    try:
        en_title = get(f"/movie/{movie['tmdbId']}", language="en-US").get("title")
    except Exception:
        en_title = None

    year = int(movie["_originalYear"]) if movie["_originalYear"] else None
    original = movie["_originalTitle"]

    answers = []

    def add(tag, hit):
        if hit is not None and hit.get("status") in ("yes", "no"):
            answers.append((tag, hit))

    add("ac", sources.aftercredits_lookup(en_title, original, year, index=ac_index))
    add("ms", sources.ms_index_lookup(en_title, original, year, ms_index))
    # 한국·일본 로컬 영화는 영어권 소스에 없다 — 나무위키 색인으로 보강.
    add("ko", sources.ko_index_lookup(movie["tmdbId"], ko_index))
    # 자동 조사 판정(tools/research.py). 인용문을 원문과 대조해 통과한 기록이다.
    add("auto", auto_verdict_lookup(movie["tmdbId"], auto_verdicts))

    kw = movie["_keywords"]
    if kw and (sources.KW_AFTER in kw or sources.KW_DURING in kw):
        add("kw", sources.tmdb_keyword_lookup(movie["tmdbId"], get))

    if not answers:
        kr_year = int(movie["releaseDate"][:4]) if movie["releaseDate"] else year
        add("namu", sources.namu_lookup(movie["title"], kr_year, movie["_directors"]))

    hit, clash = resolve_answers(answers)
    if clash:
        movie["_conflict"] = [
            {
                "tag": t,
                "status": h["status"] + (" (종료 후만)" if h.get("scope") == "after" else ""),
                "pos": [c["pos"] for c in h.get("cookies") or []],
                "source": h.get("source") or t,
                "url": h.get("sourceUrl") or "",
            }
            for t, h in clash
        ]
        movie.update({"status": "unknown", "cookies": [], "tip": sources.TIP_CONFLICT, "source": "", "sourceUrl": None})
        return movie

    if hit:
        tag = next(t for t, h in answers if h is hit)
        if tag == "ko":
            movie["_fromKoIndex"] = True
        elif tag == "auto":
            movie["_fromAuto"] = True
        movie.update({k: hit[k] for k in HIT_FIELDS if k in hit})
        if movie["status"] == "yes" and not movie["cookies"]:
            # 어느 출처의 파서가 깨지더라도 '있음인데 0개'는 싣지 않는다.
            print(f"  경고: {movie['title']} — '있음'인데 쿠키 목록이 비어 위치 미확인으로 채움 ({movie['source']})")
            # 스레드 풀에서 도는 함수라 파일에 직접 쓰지 않고 작품에 달아 둔다 (main 이 모은다).
            movie.setdefault("_warnings", []).append(
                f"- {movie['title']} (tmdbId `{movie['tmdbId']}`) — '있음'인데 쿠키 목록이 비어 위치 미확인으로 채움 ({movie['source']})"
            )
            movie["cookies"] = [{"pos": "위치 미확인", "len": "", "desc": sources.NAMU_DESC_FALLBACK}]
    return movie


def conflicts_markdown(movies, prev_all, overrides):
    """이번 회차에 **새로** 엇갈린 작품을 마크다운으로. 없으면 빈 문자열.

    워크플로가 이 내용을 `conflict` 라벨 이슈에 올린다. 하루 일곱 번 도는데 같은
    충돌을 매번 올리면 알림이 쌓여 아무도 안 보므로, 직전 피드에서 이미 충돌
    보류(TIP_CONFLICT)였던 작품은 뺀다. override 로 status 를 정해 둔 작품은
    사람이 이미 판단한 것이라 뺀다.
    """
    lines = []
    for m in movies:
        rows = m.get("_conflict")
        if not rows or "status" in overrides.get(str(m["tmdbId"]), {}):
            continue
        if (prev_all.get(m["tmdbId"]) or {}).get("tip") == sources.TIP_CONFLICT:
            continue
        rank = f"{m['boRank']}위 · " if m.get("boRank") else ""
        lines.append(f"### {m['title']} ({rank}개봉 {m.get('releaseDate') or '?'} · tmdbId `{m['tmdbId']}`)")
        lines.append("")
        for r in rows:
            where = f" [{', '.join(r['pos'])}]" if r["pos"] else ""
            lines.append(f"- {r['source']}: **{r['status']}**{where} {r['url']}")
        lines.append("")
    if not lines:
        return ""
    lines += [
        "---",
        "출처끼리 있음/없음이 엇갈려 피드에는 미확인으로 실었습니다. 맞는 쪽을 `data.overrides.json` 에"
        " tmdbId 를 키로 적어 주세요 — override 가 항상 이깁니다.",
    ]
    return "\n".join(lines) + "\n"


def carry_over_verdicts(movies, prev_all, keep_reports):
    """미확인인 작품에 직전 피드의 확정 판정(있음/없음)을 채운다. 채운 편수를 돌려준다.

    출처 충돌(_conflict)은 이월하지 않고, 관객 제보 판정은 keep_reports 일 때만 이월한다
    (main 의 주석 참고).
    """
    prev = {
        k: p for k, p in prev_all.items()
        if p.get("status") in ("yes", "no") and (keep_reports or not reports.is_report_source(p.get("source")))
    }
    carried = 0
    for m in movies:
        if m["status"] == "unknown" and m["tmdbId"] in prev and not m.get("_conflict"):
            p = prev[m["tmdbId"]]
            m.update({k: p[k] for k in ("status", "cookies", "tip", "creditsLen", "source") if k in p})
            m["sourceUrl"] = p.get("sourceUrl")
            carried += 1
    return carried


def feed_warnings_markdown(movies):
    """enrich 가 모은 '있음인데 쿠키 목록이 비어' 경고. 없으면 빈 문자열."""
    lines = [w for m in movies for w in m.get("_warnings", [])]
    if not lines:
        return ""
    return "\n".join(
        lines + ["", "---", "어느 출처의 파서가 쿠키 목록을 못 읽었다는 뜻일 수 있습니다. 위치 미확인으로 채워 피드는 정상 발행했습니다."]
    ) + "\n"


def server_alert_markdown(err):
    if not err:
        return ""
    return (
        f"제보 서버({reports.API})에 닿지 못했거나 /health 가 ok 가 아닙니다.\n\n- 사유: {err}\n\n"
        "피드는 정상 발행했고, 직전 피드의 관객 제보 판정을 그대로 유지했습니다.\n"
        "서버를 고치면(`cloudflare/README.md` 의 배포 순서 참고) 다음 회차에 이 이슈가 자동으로 닫힙니다.\n"
    )


def write_alert(path, text):
    try:
        pathlib.Path(path).write_text(text, encoding="utf-8")
    except OSError as e:
        print(f"  {path} 기록 실패: {e}")


def main():
    today = datetime.date.today().isoformat()

    # 알림 파일은 이번 회차가 확인을 끝낸 뒤에만 있어야 한다. 앞 실행(로컬 재실행 등)의
    # 파일이 남아 있으면 확인도 못 하고 죽은 회차가 '정상'으로 읽힌다.
    for stale in (SERVER_ALERT_PATH, FEED_WARNINGS_PATH):
        pathlib.Path(stale).unlink(missing_ok=True)

    ids = []
    for page in PAGES:
        for item in get("/movie/now_playing", region="KR", language="ko-KR", page=page)["results"]:
            if item["id"] not in ids:
                ids.append(item["id"])

    with ThreadPoolExecutor(8) as pool:
        details = list(
            pool.map(
                lambda mid: get(
                    f"/movie/{mid}",
                    language="ko-KR",
                    append_to_response="credits,release_dates,keywords",
                ),
                ids,
            )
        )

    movies = [build(d, today) for d in details]
    # 이미 개봉한 작품만.
    movies = [m for m in movies if m["releaseDate"] and m["releaseDate"] <= today]

    # 직전 피드. 박스오피스 퇴행 방지와 쿠키 판정 이월에 함께 쓴다.
    prev_path = ROOT / "ios" / "data" / "cookies.json"
    prev_feed = json.loads(prev_path.read_text(encoding="utf-8")) if prev_path.exists() else {}
    prev_all = {p["tmdbId"]: p for p in prev_feed.get("movies", [])}

    # 박스오피스 관객수를 붙인다.
    bo_index, bo_date = sources.boxoffice_fetch()
    prev_bo_date = prev_feed.get("boxofficeDate")
    # KOBIS 는 전날 집계를 아침에야 낸다. 그 전에 돌면 하루 더 오래된 집계가
    # 돌아오는데, 그대로 쓰면 관객수와 기준일이 뒤로 간다. 조회에 실패했을 때도
    # 마찬가지다 — 둘 다 직전 집계를 그대로 지킨다.
    stale_bo = bool(prev_bo_date) and (not bo_date or bo_date < prev_bo_date)
    if stale_bo:
        print(f"  박스오피스 {bo_date or '조회 실패'} — 직전({prev_bo_date})보다 오래됨. 직전 집계 유지")
        bo_index, bo_date = {}, prev_bo_date

    matched = set()
    for m in movies:
        key = sources.boxoffice_match_key(m["title"], bo_index)
        if key:
            matched.add(key)
            m["audience"] = bo_index[key]["audience"]
            m["boRank"] = bo_index[key]["rank"]
        elif stale_bo and (p := prev_all.get(m["tmdbId"])) and p.get("audience") is not None:
            m["audience"] = p["audience"]
            m["boRank"] = p.get("boRank")

    # TOP 10 에 있는데 now_playing 에 없던 작품을 TMDB 에서 찾아 더한다.
    # (개봉 여부 필터 뒤에 붙이는 게 맞다 — KOBIS 집계에 있다는 건 지금 걸려 있다는 뜻이다.)
    if stale_bo:
        movies += stale_backfill(prev_all, movies, today)
    else:
        movies += boxoffice_backfill(bo_index, matched, movies, today)

    # 최신 개봉순 상위 MAX_MOVIES 편에, 박스오피스 진입작은 개봉일과 무관하게 합집합으로
    # 더한다 — 흥행 중인데 개봉한 지 오래됐다는 이유로 빠지면 박스오피스 목록이 아니다.
    movies.sort(key=lambda m: m["releaseDate"], reverse=True)
    keep = movies[:MAX_MOVIES] + [m for m in movies[MAX_MOVIES:] if m.get("audience")]

    # 관객수 내림차순 — 집계된 작품이 먼저, 나머지는 최신 개봉순으로 뒤에 붙는다.
    keep.sort(key=lambda m: (m.get("audience") is not None, m.get("audience") or 0, m["releaseDate"]), reverse=True)
    movies = keep

    # 나무위키 색인은 여기서 **한 번만** 읽는다. enrich() 안에서 읽으면 스레드마다
    # 같은 파일(수십만 자)을 다시 파싱하게 된다.
    ko_index = sources.load_ko_index(ROOT / "data" / "ko-index.json")
    auto_verdicts = load_auto_verdicts(ROOT / "data" / "verdicts-auto.json")
    # aftercredits·mediastinger 색인도 같은 이유로 여기서 한 번만 읽는다.
    ac_index = sources.load_title_index(ROOT / "data" / "ac-index.json")
    ms_index = sources.load_title_index(ROOT / "data" / "ms-index.json")

    # 쿠키 정보 조회. aftercredits 는 남의 서버라 동시 요청을 3개로 묶어 둔다.
    print(
        f"쿠키 정보 조회 중… ({len(movies)}편, aftercredits 색인 {len(ac_index['entries'])}편,"
        f" mediastinger 색인 {len(ms_index['entries'])}편, 나무위키 색인 {len(ko_index['entries'])}편,"
        f" 자동 조사 판정 {sum(1 for v in auto_verdicts.values() if v.get('status') in ('yes', 'no'))}편)"
    )
    with ThreadPoolExecutor(3) as pool:
        movies = list(pool.map(lambda m: enrich(m, ko_index, auto_verdicts, ac_index, ms_index), movies))

    # 색인/자동 조사에서 채운 작품 (아래 요약 로그에 '(색인)' '(자동)' 으로 표시).
    # 언더스코어 키는 출력 직전에 지워지므로 여기서 미리 걷어 둔다.
    ko_filled = {m["tmdbId"] for m in movies if m.pop("_fromKoIndex", False)}
    write_alert(FEED_WARNINGS_PATH, feed_warnings_markdown(movies))
    auto_filled = {m["tmdbId"] for m in movies if m.pop("_fromAuto", False)}

    # 쿠키 설명 한국어 번역 — 항상 수행한다. 캐시에 있으면 API 없이 즉시,
    # 새 문장은 Claude API(자격증명 있을 때)로, 어느 쪽도 안 되면 영어 원문 유지.
    if "--no-translate" not in sys.argv:
        import translate

        translate.translate_movies(movies)

    # 확인된 쿠키 정보 병합 (tmdbId 기준) — 자동 조회 결과보다 우선한다.
    overrides_path = ROOT / "data.overrides.json"
    overrides = json.loads(overrides_path.read_text(encoding="utf-8")) if overrides_path.exists() else {}
    for m in movies:
        patch = overrides.get(str(m["tmdbId"]))
        if patch:
            m.update(patch)

    # 관객 제보 집계. 서버가 안 닿아도 피드는 만든다 — 실패하면 빈 집계와 사유가 온다.
    report_tallies, reports_err = reports.fetch_tallies()
    write_alert(SERVER_ALERT_PATH, server_alert_markdown(reports_err))

    # 직전 피드의 확정 판정 이월. 소스가 일시적으로 막혀도(예: GitHub Actions
    # 러너 IP 를 나무위키 Cloudflare 가 차단) 이미 확정된 사실이 '미확인'으로
    # 퇴행하면 안 된다 — 쿠키 유무는 개봉 후 바뀌지 않는 사실이므로, 이번 조회가
    # 답을 못 준 작품만 이전 판정으로 채운다 (새 판정이 있으면 항상 새 것 우선).
    # 출처끼리 엇갈려 미확인으로 둔 작품(_conflict)은 이월하지 않는다 — 이번 조회가
    # 답을 못 한 게 아니라 '어느 쪽도 믿을 수 없다'고 답한 것이다. 이월하면 직전
    # 회차에 실렸던 한쪽 판정이 그대로 굳는다.
    # 관객 제보 판정은 이월하지 않는다 — 매 회차 제보 집계로 새로 계산한다. 이월하면 제보가
    # 줄거나 갈려도 직전 판정이 굳는다. 단, 제보 서버에 닿지 못한 회차는 새로 계산할 수
    # 없으니 이월한다 (서버 장애 한 번에 앱 전체가 '미확인'으로 뒤집히면 안 된다).
    carried = carry_over_verdicts(movies, prev_all, keep_reports=bool(reports_err))
    if carried:
        print(f"  직전 피드에서 판정 이월 {carried}편")

    # 관객 제보 판정 — 위 모든 출처를 거치고도 미확인인 작품에만. 다른 출처의 판정은 바꾸지 않는다.
    applied, contradictions = reports.apply_to_movies(movies, report_tallies, overrides, today)
    if reports_err:
        print(f"  관객 제보 서버 조회 실패: {reports_err} — 직전 판정 유지")
    else:
        print(f"  관객 제보 집계 {len(report_tallies)}편 수신 · 판정 반영 {len(applied)}편"
              + (f": {', '.join(m['title'][:18] for m in applied)}" if applied else ""))

    for m in movies:
        if m["status"] == "unknown" and m["tip"] == sources.TIP_UNKNOWN and m["releaseDate"] > today:
            y, mo, d = m["releaseDate"].split("-")
            m["tip"] = sources.TIP_UPCOMING.format(date=f"{int(mo)}월 {int(d)}일")

    # 출처 충돌. 워크플로가 /tmp/conflicts.md 를 `conflict` 라벨 이슈로 올린다.
    # 새 충돌이 없으면 빈 파일을 남긴다 (워크플로는 비어 있으면 아무것도 안 한다).
    conflicted = [m for m in movies if m.get("_conflict") and "status" not in overrides.get(str(m["tmdbId"]), {})]
    print(f"  출처 충돌 {len(conflicted)}편"
          + (f": {', '.join(m['title'][:18] for m in conflicted)}" if conflicted else ""))
    # 관객 제보와 어긋난 다른 출처 판정. 피드는 그대로 두고 사람이 보게 같은 파일에 덧붙인다.
    # 서버에 못 닿은 회차(contradictions 가 비어 있다)는 '해소됐다'는 뜻이 아니므로 상태를 건드리지 않는다.
    fresh = []
    if not reports_err:
        fresh, new_state = reports.split_new(contradictions, reports.load_state(REPORT_CONFLICTS_PATH))
        if new_state != reports.load_state(REPORT_CONFLICTS_PATH):
            try:
                REPORT_CONFLICTS_PATH.write_text(
                    json.dumps(new_state, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
                )
            except OSError as e:
                print(f"  {REPORT_CONFLICTS_PATH} 기록 실패: {e}")
    if contradictions:
        print(f"  관객 제보와 어긋난 판정 {len(contradictions)}편 (새로 알림 {len(fresh)}편)"
              f": {', '.join(c['title'][:18] for c in contradictions)}")
    try:
        text = conflicts_markdown(movies, prev_all, overrides)
        extra = reports.contradictions_markdown(fresh)
        pathlib.Path(CONFLICTS_PATH).write_text(text + ("\n" if text and extra else "") + extra, encoding="utf-8")
    except OSError as e:
        print(f"  {CONFLICTS_PATH} 기록 실패: {e}")

    for m in movies:
        for key in [k for k in m if k.startswith("_")]:
            del m[key]

    body = json.dumps(movies, ensure_ascii=False, indent=2)
    votes = json.dumps({m["id"]: {"up": 0, "down": 0} for m in movies}, ensure_ascii=False, indent=2)
    (ROOT / "data.js").write_text(
        f"""/* 쿠키이써 — 현재 상영작.
   자동 생성 파일입니다. 직접 고치지 말고 `python3 tools/fetch_movies.py` 를 실행하세요.
   작품 정보: TMDB /movie/now_playing?region=KR (조회일 {today})
   관객수: KOBIS 일별 박스오피스 (기준일 {bo_date or '없음'})
   쿠키 정보: aftercredits.com + 나무위키 + 자동 조사 + TMDB 키워드 + data.overrides.json */

const DATA_UPDATED = '{today}';
const BOXOFFICE_DATE = {json.dumps(bo_date)};

const MOVIES = {body};

const INITIAL_VOTES = {votes};
""",
        encoding="utf-8",
    )
    # iOS 앱 번들용 사본. 웹과 같은 데이터를 쓰되, 앱은 JSON 만 읽으면 되도록 한다.
    ios_data = ROOT / "ios" / "data"
    if ios_data.parent.exists():
        ios_data.mkdir(parents=True, exist_ok=True)
        (ios_data / "cookies.json").write_text(
            json.dumps(
                {"updated": today, "boxofficeDate": bo_date, "movies": movies},
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"  ios/data/cookies.json 갱신")

    tally = {"yes": 0, "no": 0, "unknown": 0}
    for m in movies:
        tally[m["status"]] = tally.get(m["status"], 0) + 1
    ranked = [m for m in movies if m.get("audience")]
    print(f"\ndata.js 갱신 완료 — {len(movies)}편 (조회일 {today})")
    print(f"  쿠키 있음 {tally['yes']} · 없음 {tally['no']} · 미확인 {tally['unknown']}")
    # TOP 10 중 몇 편을 실었는지까지 찍는다 — 예전에는 '집계 3편'만 보여서
    # 나머지 일곱 편이 통째로 빠졌다는 사실을 로그만 봐서는 알 수 없었다.
    coverage = f" · KOBIS TOP {len(bo_index)} 중 {len([m for m in ranked if m.get('boRank')])}편" if bo_index else ""
    print(f"  박스오피스 집계 {len(ranked)}편 (기준일 {bo_date or '없음'}){coverage}")
    for m in ranked:
        print(f"    {m['audience']:>9,}명  {m['title'][:26]:<28} [{m['status']}]")
    # 나무위키 판정이 색인에서 왔는지 라이브 조회에서 왔는지 구분해 찍는다.
    # 러너에서는 라이브가 늘 막히므로, 여기 '(색인)' 이 붙어 있어야 발행 경로가
    # 살아 있다는 뜻이다 — 색인 줄이 0편이면 색인이 낡았거나 안 붙은 것이다.
    ko_used = [m for m in movies if m["tmdbId"] in ko_filled and m.get("source") == "나무위키"]
    print(f"  나무위키 색인에서 채움 {len(ko_used)}편"
          + (f": {', '.join(m['title'][:18] for m in ko_used)}" if ko_used else ""))

    # 자동 조사(tools/research.py)가 채운 작품. 0편이 며칠씩 이어지면 조사 단계가
    # 안 돌고 있거나 근거를 계속 못 찾고 있다는 뜻이다.
    auto_used = [m for m in movies if m["tmdbId"] in auto_filled]
    print(f"  자동 조사에서 채움 {len(auto_used)}편"
          + (f": {', '.join(m['title'][:18] for m in auto_used)}" if auto_used else ""))

    # aftercredits 조회가 재시도까지 실패한 작품. 조용히 실패하면 '없음'인지
    # '못 읽었음'인지 구분이 안 돼 판정이 통째로 빈다 — 반드시 눈에 띄어야 한다.
    ac_failures = getattr(sources, "AC_FAILURES", [])
    if ac_failures:
        print(f"  aftercredits 조회 실패 {len(ac_failures)}편: {', '.join(str(t) for t in ac_failures)}")

    for m in movies:
        if m["status"] != "unknown":
            where = ", ".join(c["pos"] for c in m["cookies"]) or "-"
            src = m["source"]
            if m["tmdbId"] in ko_filled and m["source"] == "나무위키":
                src += " (색인)"
            elif m["tmdbId"] in auto_filled:
                src += " (자동)"
            print(f"    [{m['status']:<7}] {m['title'][:24]:<26} {where:<24} ← {src}")


if __name__ == "__main__":
    main()
