#!/usr/bin/env python3
"""쿠키 '미확인' 작품 자동 조사 — 웹에서 근거를 찾고, 근거가 확실할 때만 기록한다.

사람이 손으로 하던 '미확인 전수조사'를 매일 파이프라인이 대신한다. 작품마다 Claude
한 번을 호출하고, 서버 도구(web_search / web_fetch)로 직접 찾아보게 한 뒤 결과를
data/verdicts-auto.json 에 남긴다. fetch_movies.enrich() 가 다음 회차부터 그 파일을
읽고, 이 스크립트 끝에서 오늘 피드(cookies.json / data.js)도 제자리에서 고친다.

**이 파일의 핵심은 모델이 아니라 그 뒤의 검증이다.** 모델이 "이 URL 에 이렇게
적혀 있다"고 말하면, 파이썬이 그 URL 을 직접 받아 그 문장이 **정말 거기 있는지**
확인한다. 없으면 그 출처는 버린다. 남은 출처가 규칙(아래 STRONG_DOMAINS / 2건 규칙)에
못 미치면 판정을 unknown 으로 강등한다. LLM 이 그럴듯하게 지어낸 인용은 이 단계에서
전부 걸러진다 — 원칙은 '틀린 판정은 없느니만 못하다' 하나다.

사용법:
  export TMDB_READ_TOKEN=...            # 원제·연도·감독을 프롬프트에 넣는 데 쓴다
  python3 tools/research.py             # 최대 RESEARCH_BUDGET 편
  python3 tools/research.py --dry-run   # 모델을 부르지 않고 대상 목록만
  python3 tools/research.py --only 607833   # 한 편만 (재조사 규칙 무시, 검증용)
  python3 tools/research.py --top-rank 10 --budget 3   # 저녁 재확인: 10위 안만, 끝나면 /tmp/top-unknown.md
  python3 tools/research.py --recheck --budget 3       # 옛 규칙으로 기록된 yes/no 판정을 새 검증 규칙으로 다시 본다

인증(ANTHROPIC_AUTH_TOKEN / ANTHROPIC_API_KEY)이 없으면 아무 것도 하지 않고
'자동 조사 건너뜀 — 인증 없음' 만 찍고 정상 종료한다.
"""

import argparse
import datetime
import html
import json
import os
import pathlib
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import reports  # noqa: E402  (is_report_source 만 쓴다)
import sources  # noqa: E402  (TIP_NONE 등 상수만 쓴다)

ROOT = pathlib.Path(__file__).resolve().parent.parent
FEED_PATH = ROOT / "ios" / "data" / "cookies.json"
DATA_JS_PATH = ROOT / "data.js"
VERDICTS_PATH = ROOT / "data" / "verdicts-auto.json"
OVERRIDES_PATH = ROOT / "data.overrides.json"
REVIEW_PATH = pathlib.Path("/tmp/verdict-review.md")
TOP_UNKNOWN_PATH = pathlib.Path("/tmp/top-unknown.md")  # --top-rank 모드가 남기는 '10위 안 미확인' 목록

MODEL = "claude-sonnet-5-6"  # translate.py 와 같은 모델을 쓴다

# --- 예산과 재조사 주기 ------------------------------------------------------
# 한 회차에 조사할 작품 수. 비용 상한이자 남의 서버(검색 대상 사이트)에 대한
# 배려다. 미확인이 10편이어도 오늘 6편, 내일 나머지 — 쿠키 유무는 급한 정보가
# 아니고, 하루 이틀 늦게 채워도 틀린 것보다 낫다.
RESEARCH_BUDGET = 6

# 판정(yes/no)이 한 번 나오면 다시 조사하지 않는다. 쿠키 유무는 개봉 후 변하지
# 않는 사실이라 재조사에 돈을 쓸 이유가 없다 (틀렸다면 data.overrides.json 으로
# 사람이 고친다 — override 가 항상 이긴다).
#
# 'unknown' 으로 끝난 작품만 다시 본다. 개봉 직후에는 아직 아무도 안 썼다가
# 며칠 뒤 리뷰가 올라오는 일이 흔하기 때문이다. 다만 영원히 두드리면 예산을
# 전부 잡아먹으므로 문을 여러 개 둔다.
#
# 간격은 점점 늘어난다 — 자료는 보통 개봉 첫 주(언론·후기)나 나무위키 문서가
# 자라는 몇 주 안에 나오고, 그 뒤로는 거의 안 나온다. 4회(=3항목, 첫 시도 포함
# 4번째에서 중단)면 3+7+14=24일, 즉 개봉 후 약 24일을 덮는다 — 그 이상은 결과가
# 전부 unknown 이었던 실측(6편 중 6편, $5.14)에 비추어 돈만 쓰는 쪽에 가깝다.
RETRY_SCHEDULE_DAYS = (3, 7, 14)  # N번째 시도 뒤 대기일: 1→3일, 2→7일, 3→14일, 4번째면 중단
# 박스오피스 순위가 없는 작품(=관객이 적어 후기·보도가 나올 가능성도 낮고, 앱
# 화면에서도 아래쪽이다)은 짧은 일정으로 총 3회만 본다. 9/19~10/1 실측에서 순위 밖
# 해외 독립·예술영화는 재조사까지 약 20회 두드려 판정이 한 건도 나오지 않아 한동안
# 첫 시도 한 번으로 끝냈다. 그런데 레이 건 같은 작품이 개봉 다음 날(후기가 생기기
# 전) 한 번 보고 영영 다시 안 보는 문제가 있어, 일정을 3·7일로 다시 열었다.
# 순위 있는 작품의 일정(3·7·14일)보다 한 단계 짧다 — 14일 문은 닫아 둔다.
# 순위가 나중에 생기면 위 일정으로 승격된다 — select_targets 는 매 실행 시점의
# boRank 로 판단하기 때문에 별도 처리가 필요 없다. 예산 순서는 순위 있는 작품이 먼저다.
RETRY_SCHEDULE_DAYS_UNRANKED = (3, 7)  # 1→3일, 2→7일, 3번째면 중단 (총 3회, 첫 시도 뒤 약 10일)
GIVE_UP_AFTER_DAYS = 60  # 개봉 60일이 지나도록 자료가 없으면 앞으로도 안 나온다 (둘 중 먼저 오는 쪽에서 중단)

# 예외 — 지금 박스오피스 TOP_RANK 위 안 작품은 위 일정(3/7/14일)·시도 횟수 상한·
# GIVE_UP_AFTER_DAYS 를 모두 건너뛰고 계속 다시 본다(처음 몇 번은 매일). 이 작품들의 '미확인'이 앱 첫
# 화면에서 가장 눈에 띄기 때문이다. 쿠키 여부를 답하는 기사는 보통 개봉 다음 날 오전
# 늦게(11시 전후) 올라와서 아침 조사(08:17)는 그보다 먼저 돌고 unknown 으로 끝난다.
#
# 처음에는 '개봉 14일 안'으로 한정했는데, 입소문으로 늦게 순위에 오르는 작품이 빠졌다
# — 룩백(2026-10-08 개봉)은 16일째에 10위 안에 들어와 옛 일정대로 11/1 까지 기다렸고,
# 그동안 "쿠키 영상은 없다" 기사가 이미 두 건 있었다. 그래서 개봉일은 보지 않는다.
# 비용은 한 회차 RESEARCH_BUDGET 이 상한이고, 10위 안 미확인은 많아야 몇 편이다.
# 순위 밖으로 밀려나면 위 일정이 그대로 적용된다(대개 거기서 멈춘다).
TOP_RANK = 10
# 유료 시사회만으로 순위에 든 개봉 전 작품도 이 기간 안이면 조사한다. 예전에는 '개봉 전엔
# 자료가 있을 수 없다'며 뺐는데, 언론 시사회 뒤에 "쿠키 영상은 없다"는 기사와 관객 답변이
# 올라온다 (실조찬: 개봉 12/30, 시사회 12/22, 기사 12/25). 순위에 없는 작품은 여전히 뺀다.
PREVIEW_DAYS = 14
# 매일(아침·저녁) 다시 보는 것은 처음 몇 번까지다. 그 뒤로는 띄엄띄엄 아침에만 본다 — 글이
# 없는 작품은 몇 번을 물어도 없다(아기상어: 19회, 약 $3 을 쓰고 0건). 개봉 전 작품도 기사가
# 드물게 나오므로 이틀에 한 번이면 충분하다.
TOP_EAGER_ATTEMPTS = 4
TOP_SLOW_DAYS = 3
PREVIEW_EVERY_DAYS = 2

# --- 모델 호출 --------------------------------------------------------------
# 첫 실제 실행에서 8회/6회를 꽉 채우고도(48회 검색, 편당 8회) 결과가 전부
# unknown 이었다 — 강한 출처(aftercredits·언론·나무위키)는 있다면 검색 첫
# 페이지에 나오므로, 한도를 낮춰도 놓치는 건 애초에 2건 규칙으로도 못 미더운
# 후기·블로그 뒤쪽 페이지뿐이다.
# 10/4~10/18 Sonnet 5.5 실측: 미확인 18건 중 약 15건이 "검색 한도 초과로 근거 문장을
# 하나도 읽지 못함"이었다 — 검색만 5회 하고 web_fetch 까지 가지 못했다. 한도를 늘리기
# 전에 SYSTEM '검색 요령'에서 검색 결과가 보이면 먼저 열어 보라고 지시했다.
MAX_SEARCHES = 5   # 작품 하나에 허용하는 웹 검색 횟수
MAX_FETCHES = 3    # 작품 하나에 허용하는 페이지 열람 횟수
# 페이지 하나에서 모델이 읽는 본문 상한. 한 편에 입력 18만 토큰($0.99, 검색 2회)이
# 나온 실측이 있다 — 비용 대부분이 web_fetch 로 연 페이지 본문이다. 쿠키 언급은
# 기사 앞부분이나 위키의 '쿠키 영상' 절에 있으니 이 정도면 충분하다. 너무 낮추면
# 근거 문장이 잘려 unknown 이 늘어난다. (검증은 파이썬이 페이지를 따로 받으므로
# 이 상한과 무관하다.)
MAX_FETCH_TOKENS = 20000
# 8000 일 때 Sonnet 에서 '모델 응답을 해석하지 못함'이 15회 중 5회 나왔다 — 생각에
# 출력 한도를 다 쓰고 JSON 을 못 낸 것으로 의심된다. 실패 시 stop_reason 을 찍는다.
MAX_TOKENS = 16000
MAX_PAUSE_RESUMES = 3  # 서버 도구 루프가 pause_turn 으로 끊길 때 이어 붙일 횟수

# 서버 도구 타입은 모델/SDK 세대마다 이름이 다르다. 최신형을 먼저
# 시도하고, API 가 모르는 타입이라고 거절하면 구형으로 한 번 물러선다. 러너의
# `pip install anthropic` 이 어느 버전을 깔든 이 목록 중 하나는 통한다.
TOOL_VARIANTS = [
    ("web_search_20260318", "web_fetch_20260318"),  # Sonnet 5.6 세대
    ("web_search_20260209", "web_fetch_20260209"),
    ("web_search_20250305", "web_fetch_20250910"),
]
_tool_variant = None  # 한 번 통한 조합을 기억해 두 번 실패하지 않는다

# --- 검증 -------------------------------------------------------------------
VERIFY_UA = (
    "Mozilla/5.0 (compatible; cookiecheck-verify/0.1; "
    "+personal project; contact via repo)"
)
VERIFY_TIMEOUT = 20
QUOTE_MIN_CHARS = 20  # 이보다 짧은 인용은 우연히 일치할 수 있어 근거로 안 친다
VERIFY_MAX_BYTES = 4_000_000

# 이 도메인 하나만으로 판정을 인정한다. 쿠키 유무를 본업으로 다루거나(앞의 둘),
# 편집 이력이 남아 대조가 가능한 곳(나무위키), 또는 취재된 보도다.
STRONG_DOMAINS = {"aftercredits.com", "mediastinger.com", "namu.wiki"}

# 언론사. 완벽한 목록일 필요는 없다 — 여기 없으면 '2건 규칙'으로 떨어질 뿐이고,
# 그 방향의 실수는 판정을 못 하는 쪽(안전한 쪽)이다.
NEWS_DOMAINS = {
    "yna.co.kr", "news1.kr", "newsis.com", "chosun.com", "donga.com",
    "joongang.co.kr", "hani.co.kr", "khan.co.kr", "mk.co.kr", "mt.co.kr",
    "hankyung.com", "sedaily.com", "edaily.co.kr", "seoul.co.kr",
    "kmib.co.kr", "segye.com", "munhwa.com", "hankookilbo.com",
    "ytn.co.kr", "sbs.co.kr", "imbc.com", "kbs.co.kr", "jtbc.co.kr",
    "osen.co.kr", "sportschosun.com", "sportsseoul.com", "spotvnews.co.kr",
    "tvreport.co.kr", "xportsnews.com", "newspim.com", "gukjenews.com",
    "ggilbo.com", "etoday.co.kr", "topstarnews.net", "cine21.com",
    "variety.com", "hollywoodreporter.com", "slashfilm.com", "screenrant.com",
    "collider.com", "empireonline.com", "ign.com", "polygon.com",
    "thewrap.com", "deadline.com", "ew.com", "cbr.com", "gamesradar.com",
    "digitalspy.com", "radiotimes.com", "denofgeek.com",
}

# 운영자가 API 를 잠근 사이트다. 인용도 하지 않는다.
BANNED_DOMAINS = {"kukiit.co.kr"}

# '없음'은 '있음'보다 근거를 더 엄하게 본다. 쿠키를 본업으로 다루는 이 두 곳이 아니면
# 서로 다른 도메인 2건이 있어야 한다. 기사 한 건짜리 '없음'은 대개 '나는 못 봤다'거나
# '크레딧 뒤에는 없다'(중간 쿠키는 말하지 않음)였다 — 듄: 파트 3 처럼 그 한 건이 틀리면
# 관객이 중간 쿠키를 놓친다. 나무위키도 '없음' 단독 근거에서는 뺀다(자유 서술이다).
NO_STRONG_DOMAINS = {"aftercredits.com", "mediastinger.com"}

# 인용문 주변 몇 글자 안에 작품 제목이 있어야 그 작품 이야기로 본다. 기사 하나가 여러
# 작품을 다루면(개봉작 모음, 프랜차이즈 문서) 옆 작품의 쿠키 문장을 가져오기 쉽다.
TITLE_WINDOW = 300
# 글 하나가 작품 하나인 사이트. 제목이 페이지 어디에 있든 그 작품 글이다.
SINGLE_MOVIE_DOMAINS = {"aftercredits.com", "mediastinger.com"}

# 판정 기록의 검증 규칙 판. 2 = 제목 근접·방향·'없음' 강화 규칙(이 파일의 verify_sources /
# evidence_ok). 이 값이 없는(=1) 옛 기록은 --recheck 가 다시 본다.
EVIDENCE_RULE = 2

# 화면에 보이는 출처 이름. 목록에 없으면 도메인을 그대로 쓴다.
SITE_LABELS = {
    "namu.wiki": "나무위키",
    "aftercredits.com": "aftercredits.com",
    "mediastinger.com": "mediastinger.com",
}

# --- 비용 추정 (대략) --------------------------------------------------------
# 로그에 "대략"이라고 찍는 이유: 서버 도구 내부 토큰까지는 세지 않는다.
# 단가가 바뀌면 여기만 고치면 된다.
PRICE_IN_PER_MTOK = 2.00     # claude-sonnet-5-6 입력 $/1M tokens (5.5 와 같다)
PRICE_OUT_PER_MTOK = 10.00   # claude-sonnet-5-6 출력 $/1M tokens (5.5 와 같다)
CACHE_WRITE_MULT = 1.25      # 캐시 쓰기(5분 TTL)는 입력 단가의 1.25배
CACHE_READ_MULT = 0.05       # 캐시 적중은 입력 단가의 0.05배 (Sonnet 5.5·5.6 공통)
PRICE_SEARCH_PER_1K = 10.00  # 웹 검색 $/1,000회 (web_fetch 는 현재 과금 없음)

VALID_POS = ("크레딧 중간", "크레딧 종료 후", "위치 미확인")

SYSTEM = """너는 영화의 '쿠키 영상'(post-credits / mid-credits scene) 유무를 확인하는 조사원이다.
한국 앱 '쿠키이써'가 쓸 판정을 만든다. 이 앱의 원칙은 하나다 — **틀린 판정은 없느니만 못하다.**

## 목표
채우는 게 목표가 아니다. **맞는 것만 채우는 게** 목표다. 못 찾으면 unknown 이 정답이고,
unknown 은 실패가 아니다. 억지로 yes/no 를 만들어내는 것이 유일한 실패다.

## 근거 규칙
- 근거 없이 추측하지 마라. 웹에서 실제로 읽은 문장만 근거다.
- **'없음'도 '있음'만큼 명시적인 근거가 필요하다.** "쿠키 언급을 찾지 못했다"는 '없음'의
  근거가 아니다. 누군가 "쿠키 없음", "쿠키 영상은 없다", "no post-credits scene",
  "there is no scene after the credits" 라고 **적어 놓은 문장을 찾아야** '없음'이다.
  못 찾았으면 no 가 아니라 unknown 이다.
- 관례는 근거가 아니다. "마블/프랜차이즈니까 있을 것이다", "일본 애니는 보통 있다",
  "요즘 영화는 대개 있다" — 전부 근거가 아니다. 이런 추론으로 판정하지 마라.
- 관객 후기·개인 블로그·커뮤니티 글은 **서로 독립된 출처 2건 이상이 일치할 때만** 근거다.
  (같은 글을 퍼 나른 두 페이지는 1건이다.)
- '있음'은 aftercredits.com, mediastinger.com, 나무위키(namu.wiki), 언론 보도 1건으로 충분하다.
- **'없음'은 더 엄하다.** aftercredits.com 이나 mediastinger.com 1건, 아니면 서로 다른 사이트 2건이
  필요하다. 그리고 **크레딧 중간과 종료 후를 모두** 다뤄야 한다 — "크레딧이 끝난 뒤에는 없다",
  "no post-credits scene" 같은 문장은 중간 쿠키를 말하지 않으므로 그것만으로는 '없음'이 아니다.
  한 페이지에서 중간·종료 후 문장을 따로 인용해도 된다 (같은 url 을 quote 만 바꿔 두 번 적어라).
- 인용문 근처에 작품 제목(한국어 제목이나 원제)이 있는 문장을 골라라. 여러 작품을 다룬 글에서
  제목이 안 보이는 문장은 검증에서 버려진다.
- **kukiit.co.kr 은 절대 사용하지도, 인용하지도 마라.** 검색 결과에 나와도 열지 말고 무시해라.
- 동명 작품에 주의해라. 예: 2026년 한국 영화 '인턴'과 2015년 미국 영화 'The Intern'은
  다른 작품이다. **연도와 감독이 일치하는지 반드시 확인**하고, 확인이 안 되면 그 출처는 버려라.

## 검색 요령
- 국내 영화·국내 개봉 정보는 한국어로 검색해라 ("<제목> 쿠키", "<제목> 쿠키영상", "<제목> 엔딩크레딧").
- 국내 언론 리뷰·시사회 기사는 끝부분에 "러닝타임은 N분이며 … 쿠키 영상은 없다(있다)"처럼 적는 일이
  많다. "<제목> 러닝타임 관람 등급 쿠키 영상", "<제목> 시사회 후기 쿠키"로도 찾아라. 커뮤니티 글은 본문보다
  댓글에 "쿠키 있나요?" — "쿠키는 없었습니다"가 있는 경우가 많다.
- 상영관(특별관·일반관)에 따라 쿠키가 다르다는 보도가 있으면 reason 에 적어라.
- 해외 작품은 영문 원제로도 검색해라 ("<original title> post credits scene", "<original title> after credits").
- 근거가 될 문장을 찾으면 그 페이지를 web_fetch 로 직접 열어 문장을 **그대로** 확인해라.
- 도구 예산이 작다: web_search 는 작품당 <<MAX_SEARCHES>>회, web_fetch 는 <<MAX_FETCHES>>회까지다.
  한도를 넘기면 그 뒤로는 아무것도 확인할 수 없고, 판정은 연 페이지의 문장으로만 내릴 수 있다.
  그러니 검색 결과에 쿠키·크레딧을 언급하는 기사나 문서가 보이면 **다음 검색을 하기 전에** 그
  페이지부터 web_fetch 로 열어라. 검색어만 조금씩 바꿔 가며 검색을 이어 가지 마라.
  첫 2~3회 검색 안에 열어 볼 페이지를 고르는 것이 목표다.

## 인용문 (가장 중요)
sources 의 quote 는 **그 페이지 본문에 글자 그대로 존재하는 문장**이어야 한다.
요약·번역·재구성·말줄임 금지. 20자 이상이어야 한다. 검증 프로그램이 그 URL 을 직접 받아
문장이 실제로 있는지 대조하고, 없으면 그 출처를 버린다. 지어낸 인용은 아무 도움이 안 되며
판정 전체를 unknown 으로 떨어뜨린다. 확신이 없으면 그 출처를 넣지 마라.

## 출력
설명·머리말·코드펜스 없이 **JSON 객체 하나만** 출력해라.

{"status":"yes"|"no"|"unknown",
 "cookies":[{"pos":"크레딧 중간"|"크레딧 종료 후"|"위치 미확인","desc":"한국어 1~3문장"}],
 "sources":[{"url":"...","quote":"페이지에 실제로 있는 문장 그대로, 20자 이상"}],
 "reason":"왜 이 판정인지 한 줄"}

- status 가 "no" 거나 "unknown" 이면 cookies 는 빈 배열이다.
- status 가 "unknown" 이면 sources 는 비어 있어도 된다.
- desc 는 한국어로 쓴다. 스포일러를 흐리지 말고 있는 그대로 적는다(앱이 가려서 보여준다)."""
# 도구 한도는 위 상수가 원본이다 — 프롬프트 숫자가 어긋나지 않게 여기서 채운다.
# (SYSTEM 은 JSON 예시의 중괄호 때문에 f-string 으로 쓸 수 없다.)
SYSTEM = SYSTEM.replace("<<MAX_SEARCHES>>", str(MAX_SEARCHES)).replace("<<MAX_FETCHES>>", str(MAX_FETCHES))


# ---------------------------------------------------------------------------
# 유틸
# ---------------------------------------------------------------------------

def _load_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def domain_of(url):
    """호스트명에서 www. 를 떼고 소문자로. 판별이 안 되면 빈 문자열."""
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        return ""
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def is_banned(url):
    d = domain_of(url)
    return any(d == b or d.endswith("." + b) for b in BANNED_DOMAINS)


def _domain_in(d, group):
    return any(d == g or d.endswith("." + g) for g in group)


def site_label(url):
    d = domain_of(url)
    return SITE_LABELS.get(d, d or "웹")


def normalize_text(s):
    """인용문 대조를 위한 정규화. 본문과 인용문에 **똑같이** 적용해야 한다.

    같은 문장이 페이지에서는 전각 따옴표에 줄바꿈이 섞여 있고 모델 응답에서는
    반각 따옴표 한 줄로 오는 일이 흔하다. 그 차이 때문에 멀쩡한 근거를 버리면
    자동 조사가 통째로 무력해지므로, 의미를 바꾸지 않는 표기 차이는 지운다.
    """
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("​", "").replace("﻿", "").replace("\xad", "")
    for ch in "‘’ʼ′`´":
        s = s.replace(ch, "'")
    for ch in "“”″「」":
        s = s.replace(ch, '"')
    for ch in "‐‑‒–—―−":
        s = s.replace(ch, "-")
    s = s.replace("…", "...")
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def _aftercredits_body(url):
    """aftercredits.com 글의 본문을 WP JSON API 로 따로 받아 온다.

    그 사이트는 기사 본문을 렌더된 HTML 에 싣지 않아서(내려받으면 메뉴와 태그만
    나온다), 인용문 대조가 늘 실패한다. 멀쩡한 근거를 표기 방식 때문에 버리는
    셈이라, 같은 글을 API 에서 한 번 더 받아 본문에 덧댄다. sources.py 가 이미
    쓰는 바로 그 엔드포인트다 (상수만 빌려 온다).
    """
    slug = urllib.parse.urlsplit(url).path.strip("/").rsplit("/", 1)[-1]
    if not slug:
        return ""
    api = f"{sources.AC_API}?slug={urllib.parse.quote(slug)}"
    req = urllib.request.Request(api, headers={"User-Agent": VERIFY_UA, "accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=VERIFY_TIMEOUT) as r:
            posts = json.load(r)
    except Exception:
        return ""
    parts = []
    for p in posts if isinstance(posts, list) else []:
        for field in ("title", "content", "excerpt"):
            parts.append((p.get(field) or {}).get("rendered") or "")
    return html.unescape(re.sub(r"<[^>]+>", " ", " ".join(parts)))


def page_text(url):
    """페이지를 받아 태그를 벗긴 본문 텍스트로. 실패하면 (None, 사유)."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": VERIFY_UA,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "ko,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=VERIFY_TIMEOUT) as r:
            raw = r.read(VERIFY_MAX_BYTES)
            charset = r.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}"
    except Exception as e:  # DNS, 타임아웃, TLS 등
        return None, type(e).__name__

    page = raw.decode(charset, "ignore")
    # script/style 안의 코드가 본문으로 섞이면 엉뚱한 문자열이 '포함'될 수 있다.
    page = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    if _domain_in(domain_of(url), {"aftercredits.com"}):
        text += " " + _aftercredits_body(url)
    return text, None


# ---------------------------------------------------------------------------
# 대상 선정
# ---------------------------------------------------------------------------

def _days_since(iso_date, today):
    try:
        d = datetime.date.fromisoformat(iso_date[:10])
    except (TypeError, ValueError):
        return None
    return (today - d).days


def next_attempt_number(verdicts, key):
    """이 작품이 몇 번째 시도가 될지. 재시도 간격(RETRY_SCHEDULE_DAYS 등) 계산과
    verdicts-auto.json 에 남길 attempts 값에 함께 쓴다.

    기록이 없으면 이번이 1번째다. 기록이 있는데 attempts 가 없으면(과거 포맷)
    이미 1회 시도한 것으로 간주하고 이번을 2번째로 센다.
    """
    prev = verdicts.get(key)
    if not prev:
        return 1
    done = prev.get("attempts")
    return (1 if done is None else done) + 1


def _is_top(movie, since_release):
    """박스오피스 TOP_RANK 위 안이고, 개봉했거나(개봉일을 모르면 개봉한 것으로 본다)
    개봉이 PREVIEW_DAYS 안으로 다가온 작품인가."""
    rank = movie.get("boRank")
    if not rank or rank > TOP_RANK:
        return False
    return since_release is None or since_release >= -PREVIEW_DAYS


def select_recheck(movies, verdicts, overrides, today, budget=RESEARCH_BUDGET):
    """--recheck: 옛 검증 규칙(rule 없음)으로 기록된 yes/no 판정이 있는 피드 작품.

    판정은 원래 다시 묻지 않지만, 검증 규칙이 엄해졌으니(EVIDENCE_RULE) 옛 판정이
    새 규칙도 통과하는지 본다. 기록은 지우지 않는다 — run() 이 결과를 'previous' 와
    함께 남긴다. override 가 있는 작품과 개봉 전 작품은 뺀다.
    """
    picked = []
    for m in movies:
        key = str(m["tmdbId"])
        rec = verdicts.get(key) or {}
        if rec.get("status") not in ("yes", "no") or (rec.get("rule") or 1) >= EVIDENCE_RULE:
            continue
        if key in overrides or (m.get("releaseDate") or "") > today.isoformat():
            continue
        picked.append(m)
    picked.sort(key=lambda m: (m.get("boRank") or 999, m.get("releaseDate") or "", m["title"]))
    return picked[:budget]


def select_targets(movies, verdicts, overrides, today, budget=RESEARCH_BUDGET, verbose=True,
                   top_rank=None, recheck=False):
    """조사할 작품을 고른다. 로그를 남기며 거르고, 박스오피스 순위 순으로 자른다.

    top_rank 가 있으면(저녁 재확인) 박스오피스 그 순위 안 작품만 후보다. 이 모드에서는
    오늘 이미 본 TOP 작품도 다시 본다 — 하루 한 번 규칙은 아침 조사용이다.

    recheck=True 면 미확인 대신 옛 규칙 판정을 다시 볼 작품을 고른다 (select_recheck).
    """
    if recheck:
        return select_recheck(movies, verdicts, overrides, today, budget)
    picked = []
    for m in movies:
        if not _researchable(m):
            continue
        if _conflicted(m):
            if verbose:
                print(f"  건너뜀 {m['title'][:20]} — 출처끼리 엇갈려 보류 중 (사람이 override 로 정한다)")
            continue
        if top_rank is not None and not (m.get("boRank") and m["boRank"] <= top_rank):
            continue
        key = str(m["tmdbId"])

        # 사람이 data.overrides.json 에 손을 댄 작품은 건드리지 않는다. override 는
        # 언제나 자동 판정을 이기므로 조사해 봐야 화면에 반영되지 않고, 사람이
        # '자료가 없더라'고 확인해 둔 작품일 수도 있다.
        if key in overrides:
            if verbose:
                print(f"  건너뜀 {m['title'][:20]} — data.overrides.json 에 사람 판정이 있음")
            continue

        # 개봉 전 작품은 유료 시사회로 순위에 든 것만 본다 (PREVIEW_DAYS 옆 주석 참고).
        # 이때의 unknown 은 시도 횟수에 넣지 않는다(run 이 attempts 0 으로 적는다) —
        # 개봉하고 나면 '처음 조사하는' 취급을 받아야 한다.
        release_date = m.get("releaseDate") or ""
        if release_date > today.isoformat() and not _is_top(m, _days_since(release_date, today)):
            if verbose:
                print(f"  건너뜀 {m['title'][:20]} — 개봉 전 ({release_date})")
            continue

        rec = verdicts.get(key)
        if rec:
            if rec.get("status") in ("yes", "no"):
                continue  # 확정된 사실은 다시 묻지 않는다

            since_release = _days_since(m.get("releaseDate") or "", today)

            # TOP 작품: 횟수 상한·개봉 경과일 없이 계속 보되, TOP_EAGER_ATTEMPTS 번까지만
            # 매일 보고 그 뒤로는 TOP_SLOW_DAYS 일에 한 번 본다.
            # 저녁 재확인(top_rank 모드)은 오늘 아침에 본 것도 다시 본다. attempts 는
            # 평소처럼 올라간다. 중단 규칙보다 먼저 본다 (상수 옆 주석 참고).
            if _is_top(m, since_release):
                age = _days_since(rec.get("checkedAt", ""), today)
                if release_date > today.isoformat():
                    wait = PREVIEW_EVERY_DAYS
                elif (rec.get("attempts") or 1) >= TOP_EAGER_ATTEMPTS:
                    wait = TOP_SLOW_DAYS
                else:
                    wait = 0 if top_rank is not None else 1  # 저녁 재확인은 아침에 본 것도 본다
                if age is not None and age < wait:
                    continue
                picked.append(m)
                continue

            if since_release is not None and since_release > GIVE_UP_AFTER_DAYS:
                if verbose:
                    print(f"  건너뜀 {m['title'][:20]} — 개봉 {since_release}일 경과, 재조사 중단")
                continue

            # 순위 없는 작품(=관객이 적음)은 더 짧은 일정으로 더 적게 재시도한다.
            # 순위는 매 실행 시점 것을 쓴다 — 나중에 순위가 붙으면 자동으로
            # 일반 일정으로 승격된다.
            #
            # attempts_done 은 '지금까지 몇 번 unknown 으로 끝났는지'다(기록에
            # attempts 가 없으면 1회로 간주). schedule 의 길이만큼 시도했으면
            # 그다음(=schedule 길이+1 번째) 시도는 하지 않는다 — 예를 들어
            # RETRY_SCHEDULE_DAYS 는 3개짜리라 attempts_done==4 에서 영구 중단한다.
            schedule = RETRY_SCHEDULE_DAYS if m.get("boRank") else RETRY_SCHEDULE_DAYS_UNRANKED
            attempts_done = rec.get("attempts")
            if attempts_done is None:
                attempts_done = 1
            if attempts_done == 0:  # 개봉 전에만 본 작품 — 개봉 뒤 첫 조사다
                picked.append(m)
                continue
            if attempts_done > len(schedule):
                if verbose:
                    print(f"  건너뜀 {m['title'][:20]} — {attempts_done}회 시도, 재조사 중단")
                continue
            wait_days = schedule[attempts_done - 1]
            age = _days_since(rec.get("checkedAt", ""), today)
            if age is not None and age < wait_days:
                continue
        picked.append(m)

    # 박스오피스 순위가 있는 작품 먼저. 많이 보는 영화의 '미확인'이 가장 아프다.
    picked.sort(key=lambda m: (m.get("boRank") or 999, m.get("releaseDate") or "", m["title"]))
    return picked[:budget]


# ---------------------------------------------------------------------------
# TMDB 보강 — 프롬프트에 넣을 원제·연도·감독
# ---------------------------------------------------------------------------

def tmdb_context(tmdb_id):
    """원제·원 개봉연도·감독·영문 제목. 토큰이 없거나 실패하면 빈 dict."""
    try:
        import fetch_movies  # TMDB_READ_TOKEN 이 없으면 import 중 SystemExit
    except SystemExit:
        print("  TMDB_READ_TOKEN 이 없어 원제·감독 없이 조사합니다 (동명 작품 오인 위험 ↑)")
        return {}
    except Exception:
        return {}
    try:
        detail = fetch_movies.get(f"/movie/{tmdb_id}", language="en-US", append_to_response="credits")
    except Exception as e:
        print(f"  TMDB 조회 실패 (#{tmdb_id}): {type(e).__name__}")
        return {}
    return {
        "englishTitle": detail.get("title"),
        "originalTitle": detail.get("original_title"),
        "originalLanguage": detail.get("original_language"),
        "year": (detail.get("release_date") or "")[:4],
        "directors": [c["name"] for c in detail.get("credits", {}).get("crew", []) if c.get("job") == "Director"],
    }


def build_prompt(movie, ctx):
    lines = [
        f"한국 제목: {movie['title']}",
        f"TMDB id: {movie['tmdbId']}",
    ]
    if ctx.get("originalTitle"):
        lines.append(f"원제: {ctx['originalTitle']}")
    if ctx.get("englishTitle") and ctx.get("englishTitle") != ctx.get("originalTitle"):
        lines.append(f"영문 제목: {ctx['englishTitle']}")
    if ctx.get("year"):
        lines.append(f"제작/원 개봉 연도: {ctx['year']}")
    if movie.get("releaseDate"):
        lines.append(f"국내 개봉일: {movie['releaseDate']}")
    if ctx.get("directors"):
        lines.append(f"감독: {', '.join(ctx['directors'])}")
    if movie.get("meta"):
        lines.append(f"장르: {movie['meta']}")
    lines.append(
        "\n이 작품에 쿠키 영상이 있는지 조사해라. 연도와 감독으로 동명 작품을 반드시 배제해라."
        " 근거를 못 찾으면 unknown 으로 답해라. JSON 하나만 출력해라."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 모델 호출
# ---------------------------------------------------------------------------

def _extract_json(text):
    """응답 텍스트에서 JSON 객체 하나를 꺼낸다. 실패하면 None.

    서버 도구를 쓰면 텍스트 블록이 여러 개로 쪼개지고 앞뒤에 설명이 붙기도 한다.
    그래서 '마지막 중괄호 덩어리'를 괄호 균형으로 직접 찾는다.
    """
    if not text:
        return None
    text = re.sub(r"```(?:json)?|```", "", text)
    depth = end = -1
    for i in range(len(text) - 1, -1, -1):
        c = text[i]
        if c == "}":
            if depth < 0:
                depth, end = 0, i
            depth += 1
        elif c == "{" and depth > 0:
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[i : end + 1])
                except json.JSONDecodeError:
                    depth, end = -1, -1
    return None


def call_model(client, movie, ctx):
    """작품 하나를 조사시킨다. (결과 dict | None, usage dict) 를 돌려준다."""
    global _tool_variant
    import anthropic

    usage = {"in": 0, "out": 0, "cache_write": 0, "cache_read": 0, "searches": 0}
    variants = [_tool_variant] if _tool_variant else list(TOOL_VARIANTS)

    for search_type, fetch_type in variants:
        tools = [
            {"type": search_type, "name": "web_search", "max_uses": MAX_SEARCHES},
            {
                "type": fetch_type,
                "name": "web_fetch",
                "max_uses": MAX_FETCHES,
                "max_content_tokens": MAX_FETCH_TOKENS,
            },
        ]
        messages = [{"role": "user", "content": build_prompt(movie, ctx)}]
        try:
            for _ in range(MAX_PAUSE_RESUMES + 1):
                # 캐시 두 군데:
                # - system 끝: 도구 정의 + 지시문은 모든 작품이 똑같으므로, 한 회차에
                #   연달아 조사하는 두 번째 작품부터 캐시에서 읽는다. (SYSTEM 에
                #   날짜 같은 가변 값을 넣으면 이 캐시가 매번 깨진다.)
                # - 최상위 cache_control: 요청 끝을 자동으로 캐시한다. pause_turn 으로
                #   이어 보낼 때 앞서 받은 검색 결과를 캐시 가격으로 다시 읽는다.
                resp = client.messages.create(
                    model=MODEL,
                    max_tokens=MAX_TOKENS,
                    system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
                    messages=messages,
                    tools=tools,
                    cache_control={"type": "ephemeral"},
                    # 5.5 의 기본 effort 는 high 였고 5.6 은 medium 이다. 생략하면 조사 깊이가
                    # 조용히 낮아져 unknown 이 늘 수 있으므로 high 를 명시한다.
                    # (5.6 은 temperature·top_p·top_k, 강제 tool_choice, prefill 을 받지 않는다.
                    # 여기서는 어느 것도 쓰지 않는다. thinking 도 생략 = 기본값.)
                    output_config={"effort": "high"},
                )
                u = getattr(resp, "usage", None)
                if u:
                    usage["in"] += getattr(u, "input_tokens", 0) or 0
                    usage["out"] += getattr(u, "output_tokens", 0) or 0
                    usage["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
                    usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
                    stu = getattr(u, "server_tool_use", None)
                    usage["searches"] += (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
                # 서버 도구 루프가 한도에 닿으면 pause_turn 으로 끊긴다. 응답을
                # 그대로 되돌려 보내면 서버가 이어서 계속한다 ("계속해" 같은 말을
                # 덧붙이면 안 된다).
                if getattr(resp, "stop_reason", None) != "pause_turn":
                    break
                messages = messages + [{"role": "assistant", "content": resp.content}]
            _tool_variant = (search_type, fetch_type)
            # 5.6 은 거절(refusal)로 끝날 수 있다. 그 응답의 텍스트는 판정이 아니므로
            # 파싱하지 않고 실패로 취급한다 (unknown 으로 남고 다음 일정에 다시 본다).
            if getattr(resp, "stop_reason", None) in ("refusal", "schema_enforcement_failed"):
                print(f"  모델 응답 거절/실패: stop_reason={resp.stop_reason}")
                return None, usage
            # 응답이 thinking 블록으로 시작할 수 있어 content[0] 을 읽지 않고 text 블록만 모은다.
            text = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
            parsed = _extract_json(text)
            if parsed is None:
                # 원인을 남겨 둔다: max_tokens(출력 한도 소진) / pause_turn(이어 붙이기
                # 한도 소진) / end_turn(JSON 없이 끝남) 중 무엇인지에 따라 고칠 곳이 다르다.
                tail = " ".join(text.split())[-200:] if text.strip() else "(텍스트 없음)"
                print(
                    f"  응답 해석 실패: stop_reason={getattr(resp, 'stop_reason', None)}"
                    f" · 출력 {usage['out']:,}토큰 · 끝부분: {tail}"
                )
            return parsed, usage
        except anthropic.BadRequestError as e:
            msg = str(e)
            if search_type in msg or fetch_type in msg or "tool" in msg.lower():
                print(f"  서버 도구 {search_type} 거절됨 — 이전 세대 타입으로 재시도")
                continue
            print(f"  모델 호출 실패: BadRequestError: {msg[:200]}")
            return None, usage
        except Exception as e:
            print(f"  모델 호출 실패: {type(e).__name__}: {str(e)[:200]}")
            return None, usage
    print("  서버 도구 타입을 하나도 쓰지 못했습니다 — SDK/모델 조합을 확인하세요")
    return None, usage


# ---------------------------------------------------------------------------
# 결정적 검증 — 여기가 안전장치다
# ---------------------------------------------------------------------------

def _compact(s):
    """제목 대조용 — normalize_text 뒤 글자·숫자만 남긴다 ('듄: 파트 3' == '듄 파트3')."""
    return re.sub(r"[\W_]+", "", normalize_text(s or ""))


def title_variants(titles):
    """페이지에서 찾을 제목 꼴들. 너무 짧아 우연히 걸릴 꼴은 뺀다.

    부제가 있으면 부제만으로도 찾는다('극장판 짱구는 못말려: 기기괴괴! 나의 요괴 바캉스'를
    기사는 '기기괴괴 나의 요괴 바캉스'로 줄여 쓴다). 앞 제목('어벤져스')만으로는 찾지
    않는다 — 그건 시리즈의 다른 작품에도 붙는다.
    """
    out = set()
    for t in titles:
        if not t:
            continue
        t = re.sub(r"^\s*극장판\s*", "", t)
        out.add(_compact(t))
        if ":" in t:
            sub = _compact(t.split(":", 1)[1])
            # '파트 3', 'Part Three' 같은 부제는 다른 시리즈에도 붙는다 — 고유한 부제만 쓴다.
            if len(sub) >= 5 and not re.match(r"(?:part|파트|chapter|챕터|episode|vol)", sub):
                out.add(sub)
    return {v for v in out if len(v) >= 2}


def title_near(page_norm, quote_norm, url, titles):
    """인용문(또는 앞뒤 TITLE_WINDOW 자)이나 URL 에 작품 제목이 있는가.

    page_norm·quote_norm 은 normalize_text 를 거친 값이다. 글 하나가 작품 하나인
    사이트는 페이지 전체를 본다. URL 경로(슬러그)에 제목이 있어도 인정한다 —
    'aftercredits.com/2026/11/focker-in-law-2026/' 처럼 글이 어느 작품인지를 밝힌다.
    """
    variants = title_variants(titles)
    if not variants:
        return False
    path = _compact(urllib.parse.unquote(urllib.parse.urlsplit(url).path))
    if any(v in path for v in variants):
        return True
    if _domain_in(domain_of(url), SINGLE_MOVIE_DOMAINS):
        window = page_norm
    else:
        i = page_norm.find(quote_norm)
        window = page_norm[max(0, i - TITLE_WINDOW): i + len(quote_norm) + TITLE_WINDOW]
    window = _compact(window)
    return any(v in window for v in variants)


# 인용문이 '있음'/'없음' 중 어느 쪽을 말하는지 — 키워드 휴리스틱이다. 보수적으로:
# 두 신호가 같이 있거나 아무 신호도 없으면 판단하지 않는다(None). 그런 인용은 근거로
# 치지 않는다. "post-credits scene" 같은 명사는 '없다' 문장에도 들어가므로 신호가 아니다.
_DIR_YES_RE = re.compile(
    r"있(?!는지|을지|을까|나요|는가|으면)"
    r"|나온다|나왔|나오며|나오고|나오는(?!지)|나와"
    r"|등장한다|등장했|등장하며|등장하고|등장하는(?!지)|등장해"
    r"|이어진다|이어졌|이어지며|존재한다|존재했|존재하며|공개된다|공개됐|담겼|담겨"
    r"|(?:놓치지|뜨지|일어나지|나가지)\s*(?:말|마)"
    r"|쿠키\s*영상\s*에서"  # "쿠키 영상에서 ~한다" — 내용 서술 = 존재 (sources._NAMU_YES_NARRATIVE 와 같다)
    r"|\byes\b|\bthere (?:is|are|'s|was|were) (?:a|an|one|two|three|\d+|several|multiple|both)\b"
    r"|\b(?:has|have|had|includes?|features?|contains?|gets?) (?:a|an|one|two|three|\d+|both)\b"
    r"|\bstick around\b|\bstay (?:seated|put|until|through|for|after)\b"
    r"|\b(?:mid|post|end)[- ]?credits? (?:scene|sequence|stinger|tag|tease)s? (?:shows|reveals|teases|sets up|features|introduces)\b"
    # 장면 내용을 서술하는 문장 ("In the mid-credits sequence, he ...", "Then we get the post-credits scene").
    r"|\b(?:in|during) (?:the|a) (?:mid|post|end)[- ]?credits? (?:scene|sequence|stinger|tag)"
    r"|\bwe (?:get|see) (?:the|a) (?:mid|post|end)[- ]?credits?"
)
# "Don't leave early" 류는 부정어가 들어 있지만 '있음' 신호다. 부정 검사 전에 지운다.
_DIR_STAY_RE = re.compile(r"\b(?:don't|do not|doesn't|not) (?:leave|walk out|miss|skip|rush)\b")
_DIR_NO_RE = re.compile(
    r"(?<!빠짐)(?<!어김)(?<!틀림)(?<!끊임)(?<!거침)(?<!상관)(?<!관계)(?<!재미)(?<!문제)(?<!쓸모)(?<!어이)(?<!하염)없"
    r"|(?:존재하|나오|등장하|포함되|제공되|붙어\s*있)지\s*않"
    r"|\bno\b|\bnot\b|n't\b|\bnone\b|\bnothing\b|\bwithout\b|\bnope\b"
)
# '없음' 인용이 다루는 위치. 위치 말이 없으면("쿠키 영상은 없다") 둘 다 다룬 것으로 본다.
_SCOPE_DURING_RE = re.compile(r"\bduring\b|\bmid(?:-|\b)|크레딧\s*(?:중간|도중|중에|사이)|미드\s*크레딧|중간\s*쿠키|중간에")
_SCOPE_AFTER_RE = re.compile(
    r"\bafter\b|\bpost[- ]?credits?\b|\bend[- ]?credits?\b"
    r"|크레딧\s*(?:이\s*)?(?:이후|후|뒤|종료|끝|모두|다\s*올라)|엔딩\s*(?:후|이후)|올라간\s*(?:후|뒤)"
)


def quote_direction(quote):
    """'yes' | 'no' | None(판단 안 함)."""
    q = normalize_text(quote or "")
    yes = bool(_DIR_YES_RE.search(q)) or bool(_DIR_STAY_RE.search(q))
    no = bool(_DIR_NO_RE.search(_DIR_STAY_RE.sub(" ", q)))
    if yes and not no:
        return "yes"
    if no and not yes:
        return "no"
    return None


def quote_scope(quote):
    """'없음' 인용이 다루는 위치: 'all' | 'after' | 'during'."""
    q = normalize_text(quote or "")
    during, after = bool(_SCOPE_DURING_RE.search(q)), bool(_SCOPE_AFTER_RE.search(q))
    if during and not after:
        return "during"
    if after and not during:
        return "after"
    return "all"


def verify_sources(raw_sources, log=print, status=None, titles=()):
    """모델이 준 출처를 하나씩 직접 받아 인용문을 대조한다.

    돌려주는 값: (통과한 출처 리스트, 탈락 사유 리스트)
    통과한 출처는 {"url","quote","domain","strong","agrees","scope"} 형태다.

    status 를 주면 두 가지를 더 본다 (EVIDENCE_RULE 2):
      - 인용문 주변(±TITLE_WINDOW 자)이나 URL 에 작품 제목(titles)이 있는가 — 없으면 탈락.
      - 인용문이 말하는 방향(quote_direction)이 판정과 같은가. 판단이 안 서면 탈락,
        **반대면** agrees=False 로 남긴다 — evidence_ok 가 판정 전체를 거부한다.
    """
    kept, dropped = [], []
    seen = set()
    pages = {}  # 같은 페이지에서 문장 두 개(중간·종료 후)를 인용하면 한 번만 받는다
    for s in raw_sources or []:
        url = (s or {}).get("url") or ""
        quote = (s or {}).get("quote") or ""
        if not url.startswith(("http://", "https://")):
            dropped.append(f"{url[:60] or '(빈 URL)'}: URL 아님")
            continue
        if is_banned(url):
            # 운영자가 막아 둔 사이트다. 받지도 않고 버린다.
            log(f"      ⚠ 금지 출처 인용 시도 — 폐기: {url[:80]}")
            dropped.append(f"{domain_of(url)}: 사용 금지 사이트")
            continue
        norm_quote = normalize_text(quote)
        if (url, norm_quote) in seen:
            continue
        seen.add((url, norm_quote))

        if len(norm_quote) < QUOTE_MIN_CHARS:
            dropped.append(f"{domain_of(url)}: 인용문이 {QUOTE_MIN_CHARS}자 미만")
            continue

        if url not in pages:
            text, err = page_text(url)
            pages[url] = (normalize_text(text) if text is not None else None, err)
        page_norm, err = pages[url]
        if page_norm is None:
            dropped.append(f"{domain_of(url)}: 페이지를 받지 못함 ({err})")
            continue
        if norm_quote not in page_norm:
            dropped.append(f"{domain_of(url)}: 인용문이 페이지에 없음")
            continue

        d = domain_of(url)
        agrees = True
        if status is not None:
            if not title_near(page_norm, norm_quote, url, titles):
                dropped.append(f"{d}: 인용문 근처에 작품 제목이 없음")
                continue
            direction = quote_direction(quote)
            if direction is None:
                dropped.append(f"{d}: 인용문이 있음/없음 중 어느 쪽인지 분명하지 않음")
                continue
            agrees = direction == status
        kept.append({
            "url": url,
            "quote": quote.strip(),
            "domain": d,
            "strong": _domain_in(d, STRONG_DOMAINS) or _domain_in(d, NEWS_DOMAINS),
            "agrees": agrees,
            "scope": quote_scope(quote),
        })
    return kept, dropped


def evidence_ok(kept, status=None):
    """검증을 통과한 출처가 판정을 뒷받침하기에 충분한가.

    '있음': 강한 출처(쿠키 전문 사이트·나무위키·언론)는 1건, 그 밖(후기·블로그·커뮤니티)은
    서로 다른 도메인 2건. 목록에 없는 언론사가 2건 규칙으로 떨어지는 건
    괜찮다 — 그 방향의 실수는 판정을 못 하는 쪽이다.

    '없음'(status='no'): aftercredits/mediastinger 1건이거나 서로 다른 도메인 2건이고,
    크레딧 중간까지 다룬 인용이 있어야 한다 ("크레딧 뒤엔 없다"만으로는 안 된다).

    검증을 통과한 출처 중 하나라도 판정과 **반대** 방향이면 거부한다.
    """
    if any(not s.get("agrees", True) for s in kept):
        against = ", ".join(dict.fromkeys(s["domain"] for s in kept if not s.get("agrees", True)))
        return False, f"반대 방향 근거가 있음 ({against})"
    if status == "no":
        domains = {s["domain"] for s in kept}
        if not kept:
            return False, "검증을 통과한 출처가 없음"
        if not (any(_domain_in(d, NO_STRONG_DOMAINS) for d in domains) or len(domains) >= 2):
            return False, f"'없음' 근거가 1곳뿐 ({', '.join(domains)}) — aftercredits/mediastinger 가 아니면 2곳 필요"
        scopes = {s.get("scope", "all") for s in kept}
        if "all" not in scopes and not {"during", "after"} <= scopes:
            return False, "크레딧 종료 후만 다룬 '없음' — 크레딧 중간을 다룬 출처가 없음"
        return True, ""
    if any(s["strong"] for s in kept):
        return True, ""
    domains = {s["domain"] for s in kept}
    if len(domains) >= 2:
        return True, ""
    if not kept:
        return False, "검증을 통과한 출처가 없음"
    return False, f"독립 출처 1건뿐 ({', '.join(domains)}) — 후기·블로그는 2건 필요"


def normalize_cookies(raw, status):
    if status != "yes":
        return []
    out = []
    for c in raw or []:
        if not isinstance(c, dict):
            continue
        pos = c.get("pos") if c.get("pos") in VALID_POS else "위치 미확인"
        desc = (c.get("desc") or "").strip()
        out.append({"pos": pos, "len": "", "desc": desc})
    return out or [{"pos": "위치 미확인", "len": "", "desc": "쿠키 영상이 있습니다. 자세한 내용은 출처를 확인하세요."}]


def make_record(result, kept, today):
    """검증을 통과한 근거로 verdicts-auto.json 에 넣을 기록을 만든다."""
    status = result.get("status")
    label = " · ".join(dict.fromkeys(site_label(s["url"]) for s in kept[:2]))
    return {
        "status": status,
        "cookies": normalize_cookies(result.get("cookies"), status),
        # '없음'일 때만 안내 문구를 넣는다. '있음'은 cookies 가 화면을 채운다.
        "tip": sources.TIP_NONE if status == "no" else "",
        # 화면에서 자동 판정임이 보여야 한다. 사람이 "이건 누가 확인한 거지?"
        # 하고 물을 수 있어야 검토 루프가 돈다.
        "source": f"{label} (자동 조사)",
        "sourceUrl": kept[0]["url"],
        "quote": kept[0]["quote"],
        "checkedAt": today,
        "model": MODEL,
        "reason": (result.get("reason") or "").strip()[:200],
        "rule": EVIDENCE_RULE,
    }


# ---------------------------------------------------------------------------
# 제자리 패치 — 오늘 피드에 바로 반영
# ---------------------------------------------------------------------------

PATCH_FIELDS = ("status", "cookies", "tip", "source", "sourceUrl")


def _patch_movie(movie, rec):
    movie.update({k: rec[k] for k in PATCH_FIELDS if k in rec})


def _researchable(movie):
    """조사 대상이 될 수 있는 상태인가: 미확인이거나, 관객 제보로만 채워진 작품.

    관객 제보 판정(fetch_movies 가 미확인에만 싣는다)은 가장 약한 출처다 — 위조가 쉽다.
    그래서 제보로 채워졌다고 조사를 멈추지 않고 진짜 출처를 계속 찾는다. 조사가 판정을
    내면 patch_feed 가 제보 판정을 덮고, 다음 fetch_movies 회차에는 자동 조사 판정이
    출처로 잡혀 제보가 끼어들 자리가 없다.
    """
    return movie.get("status") == "unknown" or (
        movie.get("status") in ("yes", "no") and reports.is_report_source(movie.get("source"))
    )


def _conflicted(movie):
    """fetch_movies 가 출처 충돌로 미확인에 둔 작품인가.

    그 작품은 '답이 없는' 미확인이 아니라 '답이 엇갈리는' 미확인이다. 자동 판정으로
    덮으면 엇갈린 한쪽이 다시 실려 충돌 보류가 무의미해진다. 조사해도 출처가 하나
    늘 뿐 충돌은 그대로라 조사 대상에서도 뺀다(돈만 쓴다). 사람이 override 로 정한다.
    """
    return movie.get("tip") == sources.TIP_CONFLICT


def patch_feed(verdicts, overrides):
    """cookies.json 과 data.js 의 미확인(·관객 제보로만 채운) 작품을 자동 판정으로 덮는다.

    research.py 는 fetch_movies.py **뒤에** 돈다 (오늘 피드의 미확인을 보고
    조사하니까). 그대로 두면 판정이 내일 피드에나 실린다. fetch_movies 를 한 번
    더 돌리면 TMDB·aftercredits 를 두 번 두드리게 되므로, override 병합과 같은
    방식으로 두 파일을 제자리에서 고친다.

    override 가 있는 작품은 건드리지 않는다 — override 가 최종 권위다.
    """
    usable = {k: v for k, v in verdicts.items() if v.get("status") in ("yes", "no")}
    if not usable:
        return 0

    patched = set()

    feed = _load_json(FEED_PATH, None)
    if feed and isinstance(feed.get("movies"), list):
        for m in feed["movies"]:
            key = str(m.get("tmdbId"))
            if key in overrides or not _researchable(m) or key not in usable or _conflicted(m):
                continue
            _patch_movie(m, usable[key])
            patched.add(key)
        if patched:
            FEED_PATH.write_text(
                json.dumps(feed, ensure_ascii=False, indent=1), encoding="utf-8"
            )

    if DATA_JS_PATH.exists():
        js = DATA_JS_PATH.read_text(encoding="utf-8")
        m = re.search(r"(?s)(const MOVIES = )(\[.*?\n\];)", js)
        if m:
            try:
                movies = json.loads(m.group(2)[:-1])
            except json.JSONDecodeError:
                movies = None
            if movies is not None:
                hit = False
                for mv in movies:
                    key = str(mv.get("tmdbId"))
                    if key in overrides or not _researchable(mv) or key not in usable or _conflicted(mv):
                        continue
                    _patch_movie(mv, usable[key])
                    hit = True
                if hit:
                    body = json.dumps(movies, ensure_ascii=False, indent=2)
                    DATA_JS_PATH.write_text(
                        js[: m.start(2)] + body + ";" + js[m.end(2):], encoding="utf-8"
                    )

    return len(patched)


# ---------------------------------------------------------------------------
# 사람 검토용 기록
# ---------------------------------------------------------------------------

REVIEW_FOOTER = "---\n틀린 판정이 있으면 `data.overrides.json` 에서 고쳐 주세요 — override 가 항상 이깁니다.\n"


def write_review(new_records, path=REVIEW_PATH, append=False):
    """새로 생긴 자동 판정을 사람이 훑어볼 수 있는 마크다운으로 남긴다.

    워크플로가 이 파일을 GitHub 이슈로 올린다. 틀린 게 보이면 사용자가
    data.overrides.json 으로 고친다 — override 가 항상 이기므로 그걸로 끝이다.

    append=True 는 수동 실행에서 같은 job 이 research.py 를 두 번(전체 조사 → 10위
    저녁 재확인) 돌 때 쓴다. 뒤의 실행이 앞 실행의 검토 내용을 지우거나 덮어쓰면
    안 된다. 꼬리말은 파일 끝에 한 번만 있어야 하므로 앞 실행 것을 떼고 새로 붙인다.
    """
    prior = ""
    if append and path.exists():
        prior = path.read_text(encoding="utf-8").replace(REVIEW_FOOTER, "").rstrip("\n")
        prior = prior + "\n\n" if prior else ""
    if not new_records:
        if not append and path.exists():
            path.unlink()
        return
    mark = {"yes": "🍪 있음", "no": "🚫 없음", "unknown": "↩ 재검토에서 미확인으로 내림"}
    lines = []
    for title, rec in new_records:
        lines.append(f"### {title} — {mark.get(rec['status'], rec['status'])}")
        lines.append("")
        if rec["status"] == "unknown":
            # --recheck 강등. 옛 판정을 보여 주고 사람이 override 로 되살릴지 정한다.
            prev = rec.get("previous") or {}
            lines.append(f"- 옛 판정: {prev.get('status')} · {prev.get('source')} · {prev.get('sourceUrl')}")
            lines.append(f"- 사유: {rec['reason']}")
            lines.append("")
            continue
        if rec.get("previous"):
            lines.append(f"- 재검토 통과 (옛 판정 {rec['previous'].get('status')})")
        lines.append(f"- 출처: {rec['source']}")
        lines.append(f"- URL: {rec['sourceUrl']}")
        lines.append(f"- 인용: “{rec['quote']}”")
        lines.append(f"- 근거 요약: {rec['reason']}")
        for c in rec.get("cookies", []):
            lines.append(f"- 쿠키: [{c['pos']}] {c['desc']}")
        lines.append("")
    lines.append(REVIEW_FOOTER.rstrip("\n"))
    path.write_text(prior + "\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 10위 안 미확인 알림
# ---------------------------------------------------------------------------

def top_unknown_markdown(movies, verdicts, overrides, top_rank):
    """피드에서 박스오피스 top_rank 위 안인데 아직 미확인인 작품 목록 (마크다운).

    없으면 빈 문자열이다. 워크플로가 이 파일로 이슈를 열거나(내용 있음) 닫는다(비어 있음).
    사람이 override 를 달아 둔 작품은 뺀다 — tip 만 적은 override 는 status 를 안 바꿔
    피드에 계속 unknown 으로 남는데, 이미 사람이 본 작품을 매일 알리면 이슈가 안 닫힌다.
    """
    rows = [
        m for m in movies
        if m.get("status") == "unknown" and m.get("boRank") and m["boRank"] <= top_rank
        and str(m.get("tmdbId")) not in overrides
    ]
    if not rows:
        return ""
    rows.sort(key=lambda m: (m["boRank"], m.get("title") or ""))
    lines = []
    for m in rows:
        reason = " ".join(((verdicts.get(str(m["tmdbId"])) or {}).get("reason") or "조사 기록 없음").split())
        if len(reason) > 120:
            reason = reason[:119] + "…"
        lines.append(
            f"- **{m['boRank']}위** {m.get('title')} · 개봉 {m.get('releaseDate') or '?'}"
            f" · tmdbId `{m['tmdbId']}` — 마지막 사유: {reason}"
        )
    lines += ["", "---", "`data.overrides.json` 에 tmdbId 를 키로 넣어 채울 수 있습니다 — override 가 항상 이깁니다."]
    return "\n".join(lines) + "\n"


def write_top_unknown(top_rank, path=TOP_UNKNOWN_PATH):
    """조사·제자리 패치가 끝난 뒤의 피드를 읽어 알림 파일을 쓴다 (없으면 빈 파일)."""
    movies = _load_json(FEED_PATH, {}).get("movies", [])
    if not movies:
        # 피드를 못 읽은 것을 '10위 안 미확인이 없다'로 알리면 안 된다 — 파일을 만들지 않는다.
        return
    path.write_text(
        top_unknown_markdown(movies, _load_json(VERDICTS_PATH, {}), load_overrides(), top_rank),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def have_credentials():
    return bool(
        os.environ.get("ANTHROPIC_AUTH_TOKEN", "").strip()
        or os.environ.get("ANTHROPIC_API_KEY", "").strip()
    )


def load_overrides():
    return {k: v for k, v in _load_json(OVERRIDES_PATH, {}).items() if not k.startswith("_")}


def main(argv=None):
    ap = argparse.ArgumentParser(description="미확인 작품 쿠키 자동 조사")
    ap.add_argument("--dry-run", action="store_true", help="모델을 부르지 않고 대상 목록만 찍는다")
    ap.add_argument("--only", type=str, default=None, help="이 tmdbId 한 편만 조사한다 (재조사 규칙 무시)")
    ap.add_argument("--budget", type=int, default=RESEARCH_BUDGET)
    ap.add_argument(
        "--top-rank", type=int, default=None, metavar="N",
        help="박스오피스 N위 안만 조사한다(저녁 재확인). 끝나면 /tmp/top-unknown.md 에 남은 미확인을 적는다",
    )
    ap.add_argument(
        "--recheck", action="store_true",
        help="옛 검증 규칙으로 기록된 yes/no 판정을 새 규칙으로 다시 조사한다 (통과 못 하면 unknown 으로 내리고 옛 기록은 previous 로 남긴다)",
    )
    args = ap.parse_args(argv)
    if args.recheck and args.top_rank is not None:
        ap.error("--recheck 와 --top-rank 는 같이 쓸 수 없습니다")
    if args.top_rank is not None and args.top_rank < 1:
        ap.error("--top-rank 는 1 이상이어야 합니다")

    # 알림 파일은 '이번 실행이 끝까지 돈 결과'여야 한다. 먼저 지워 두면 조사가 도중에
    # 죽었을 때 워크플로가 파일 없음으로 알아보고 아무것도 하지 않는다 (낡은 목록으로
    # 알리거나, 빈 파일로 오해해 이슈를 닫는 일이 없다). 대상이 하나도 없어 일찍
    # 끝나도 목록은 쓴다 — 그때 피드 상태가 바로 알려야 할 내용이다.
    alert = args.top_rank is not None and not args.dry_run
    if alert:
        TOP_UNKNOWN_PATH.unlink(missing_ok=True)
    rc = run(args)
    if alert and rc == 0:
        write_top_unknown(args.top_rank)
    return rc


def run(args):
    today = datetime.date.today().isoformat()
    feed = _load_json(FEED_PATH, {})
    movies = feed.get("movies", [])
    if not movies:
        print(f"자동 조사 건너뜀 — 피드가 없습니다 ({FEED_PATH})")
        return 0

    verdicts = _load_json(VERDICTS_PATH, {})
    overrides = load_overrides()

    if args.only:
        targets = [m for m in movies if str(m.get("tmdbId")) == args.only]
        if not targets:
            print(f"--only {args.only} — 피드에 없는 tmdbId 입니다")
            return 1
    else:
        targets = select_targets(movies, verdicts, overrides, datetime.date.today(),
                                 budget=args.budget, top_rank=args.top_rank, recheck=args.recheck)

    if not targets:
        print("자동 조사 대상 없음 — 미확인 작품이 없거나 모두 최근에 조사했습니다")
        return 0

    print(f"자동 조사 대상 {len(targets)}편 (미확인 {sum(1 for m in movies if m.get('status') == 'unknown')}편 중):")
    for m in targets:
        rank = f"BO {m['boRank']}위" if m.get("boRank") else "순위 없음"
        attempt = next_attempt_number(verdicts, str(m["tmdbId"]))
        print(
            f"  #{m['tmdbId']:<9} {m['title'][:24]:<26} {rank:<10} "
            f"개봉 {m.get('releaseDate')}  시도 {attempt}회째"
        )
    if args.dry_run:
        print("\n--dry-run — 모델을 부르지 않고 끝냅니다")
        return 0

    if not have_credentials():
        # 조용히 빠지지 않는다. 몇 주 동안 말없이 아무 것도 안 하는 게 최악이다.
        print("자동 조사 건너뜀 — 인증 없음 (ANTHROPIC_AUTH_TOKEN / ANTHROPIC_API_KEY)")
        return 0

    try:
        import anthropic
    except ImportError:
        print("자동 조사 건너뜀 — pip install anthropic 이 필요합니다")
        return 0
    client = anthropic.Anthropic()

    tally = {"yes": 0, "no": 0, "unknown": 0}
    demoted = 0
    total = {"in": 0, "out": 0, "cache_write": 0, "cache_read": 0, "searches": 0}
    new_records = []

    for m in targets:
        key = str(m["tmdbId"])
        print(f"\n▸ {m['title']} (#{key})")
        ctx = tmdb_context(m["tmdbId"])
        result, usage = call_model(client, m, ctx)
        for k in total:
            total[k] += usage[k]

        # 재시도 간격(RETRY_SCHEDULE_DAYS)이 시도 횟수를 보고 판단하므로, unknown
        # 으로 남길 때마다 몇 번째 시도였는지 같이 적어 둔다.
        attempts = next_attempt_number(verdicts, key)
        if (m.get("releaseDate") or "") > today:
            attempts = 0  # 개봉 전 조사는 횟수에 넣지 않는다

        # --recheck 로 다시 보는 옛 판정. 결과가 무엇이든 옛 기록은 previous 로 남긴다 —
        # 지우지 않는다. 새 규칙을 통과하지 못하면 unknown 으로 내리고 검토 목록에 올린다.
        previous = None
        if args.recheck:
            previous = {k: v for k, v in (verdicts.get(key) or {}).items() if k != "previous"}

        def leave_unknown(reason):
            rec = {"status": "unknown", "checkedAt": today, "reason": reason, "attempts": attempts}
            if previous:
                rec["previous"] = previous
                rec["reason"] = f"재검토 강등 (옛 판정 {previous.get('status')}) — {reason}"[:300]
                new_records.append((m["title"], rec))
            verdicts[key] = rec
            tally["unknown"] += 1

        if not result or result.get("status") not in ("yes", "no", "unknown"):
            reason = "모델 응답을 해석하지 못함"
            leave_unknown(reason)
            print(f"    [unknown] {reason}")
            continue

        status = result["status"]
        if status == "unknown":
            reason = (result.get("reason") or "근거를 찾지 못함").strip()[:200]
            leave_unknown(reason)
            print(f"    [unknown] {reason}")
            continue

        titles = [m.get("title"), ctx.get("originalTitle"), ctx.get("englishTitle")]
        kept, dropped = verify_sources(result.get("sources"), log=print, status=status, titles=titles)
        for d in dropped:
            print(f"      검증 탈락 — {d}")
        ok, why = evidence_ok(kept, status)
        if not ok:
            # 판정을 지우고 unknown 으로 내린다. 모델이 yes 라고 했어도,
            # 파이썬이 눈으로 확인하지 못한 판정은 기록하지 않는다.
            reason = f"'{status}' 로 답했으나 근거 부족 — {why}"
            leave_unknown(reason)
            demoted += 1
            print(f"    [강등→unknown] {reason}")
            continue

        # 판정을 뒷받침한 출처만 기록에 쓴다 (kept 에는 반대 방향 출처가 섞일 수 있다 —
        # 그 경우는 위 evidence_ok 에서 이미 거부됐다).
        rec = make_record(result, [s for s in kept if s.get("agrees", True)], today)
        if previous:
            rec["previous"] = previous
        verdicts[key] = rec
        tally[status] += 1
        new_records.append((m["title"], rec))
        print(f"    [{status}] {rec['source']} — {rec['sourceUrl']}")
        print(f"      인용: {rec['quote'][:100]}")

    VERDICTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    VERDICTS_PATH.write_text(
        json.dumps(verdicts, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8"
    )
    write_review(new_records, append=args.top_rank is not None)
    patched = patch_feed(verdicts, overrides)

    cost = (
        (total["in"] + total["cache_write"] * CACHE_WRITE_MULT + total["cache_read"] * CACHE_READ_MULT)
        / 1_000_000 * PRICE_IN_PER_MTOK
        + total["out"] / 1_000_000 * PRICE_OUT_PER_MTOK
        + total["searches"] / 1_000 * PRICE_SEARCH_PER_1K
    )
    print(
        f"\n자동 조사 {len(targets)}편 → 있음 {tally['yes']} · 없음 {tally['no']} "
        f"· 미확인 {tally['unknown']} · 검증 탈락 {demoted}"
    )
    print(
        f"  토큰 입력 {total['in']:,} (캐시 쓰기 {total['cache_write']:,} · 캐시 적중 {total['cache_read']:,})"
        f" · 출력 {total['out']:,} · 웹 검색 {total['searches']}회"
        f" → 대략 ${cost:.2f}"
    )
    if patched:
        print(f"  오늘 피드에 제자리 반영 {patched}편 (cookies.json · data.js)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
