/* 쿠키이써 — 현재 상영작.
   자동 생성 파일입니다. 직접 고치지 말고 `python3 tools/fetch_movies.py` 를 실행하세요.
   작품 정보: TMDB /movie/now_playing?region=KR (조회일 2026-12-25)
   관객수: KOBIS 일별 박스오피스 (기준일 20261224)
   쿠키 정보: aftercredits.com + 나무위키 + 자동 조사 + TMDB 키워드 + data.overrides.json */

const DATA_UPDATED = '2026-12-25';
const BOXOFFICE_DATE = "20261224";

const MOVIES = [
  {
    "id": "avengers-doomsday",
    "tmdbId": 1003596,
    "title": "어벤져스: 둠스데이",
    "meta": "SF · 액션 · 모험",
    "meta2": "150분",
    "posterPath": "/mD8CgHNL2T3jRyUJcHnRqUCrW1l.jpg",
    "releaseDate": "2026-12-16",
    "audience": 3506721,
    "boRank": 1,
    "status": "yes",
    "creditsLen": null,
    "cookies": [],
    "tip": "",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/12/avengers-doomsday-2026/"
  },
  {
    "id": "tmdb-1586876",
    "tmdbId": 1586876,
    "title": "극장판 치이카와: 인어 섬의 비밀",
    "meta": "애니메이션 · 가족 · 모험",
    "meta2": "99분",
    "posterPath": "/5TMyytCI5Pfc9c1eNsljiCdiB05.jpg",
    "releaseDate": "2026-09-30",
    "audience": 3318589,
    "boRank": 10,
    "status": "yes",
    "creditsLen": null,
    "cookies": [
      {
        "pos": "위치 미확인",
        "len": "",
        "desc": "엔딩 후 쿠키 영상이 있으며 그게 진짜 결말이므로 스태프롤이 끝나기 전에 영화관을 나가지 않는 것이 좋다."
      }
    ],
    "tip": "",
    "source": "나무위키",
    "sourceUrl": "https://namu.wiki/w/%EA%B7%B9%EC%9E%A5%ED%8C%90%20%EC%B9%98%EC%9D%B4%EC%B9%B4%EC%99%80%3A%20%EC%9D%B8%EC%96%B4%20%EC%84%AC%EC%9D%98%20%EB%B9%84%EB%B0%80"
  },
  {
    "id": "tmdb-1244809",
    "tmdbId": 1244809,
    "title": "폭설",
    "meta": "스릴러 · 미스터리 · 드라마",
    "meta2": "89분",
    "posterPath": "/xiBYIFWBrLD7Z7jWrt0e7YLLmfC.jpg",
    "releaseDate": "2026-11-18",
    "audience": 1391438,
    "boRank": 6,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "ggilbo.com (자동 조사)",
    "sourceUrl": "https://www.ggilbo.com/news/articleView.html?idxno=1193922"
  },
  {
    "id": "dune-part-three",
    "tmdbId": 1170608,
    "title": "듄: 파트 3",
    "meta": "SF · 드라마 · 액션",
    "meta2": "151분",
    "posterPath": "/9gbBQGNb9q5HEEbU69uyxcwR1r.jpg",
    "releaseDate": "2026-12-16",
    "audience": 787523,
    "boRank": 2,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/12/dune-part-three-2026/"
  },
  {
    "id": "tmdb-1598766",
    "tmdbId": 1598766,
    "title": "극장판 짱구는 못말려: 기기괴괴! 나의 요괴 바캉스",
    "meta": "모험 · 애니메이션 · 코미디",
    "meta2": "101분",
    "posterPath": "/dwckQ3MRINSYzP9BAGLqy67rB2Q.jpg",
    "releaseDate": "2026-12-03",
    "audience": 444797,
    "boRank": 3,
    "status": "yes",
    "creditsLen": null,
    "cookies": [
      {
        "pos": "위치 미확인",
        "len": "",
        "desc": "쿠키 영상이 있습니다. 자세한 내용은 출처를 확인하세요."
      }
    ],
    "tip": "",
    "source": "나무위키",
    "sourceUrl": "https://namu.wiki/w/%EA%B7%B9%EC%9E%A5%ED%8C%90%20%EC%A7%B1%EA%B5%AC%EB%8A%94%20%EB%AA%BB%EB%A7%90%EB%A0%A4%3A%20%EA%B8%B0%EA%B8%B0%EA%B4%B4%EA%B4%B4%21%20%EB%82%98%EC%9D%98%20%EC%9A%94%EA%B4%B4%20%EB%B2%A0%EC%BC%80%EC%9D%B4%EC%85%98"
  },
  {
    "id": "hexed",
    "tmdbId": 1538497,
    "title": "헥스: 마녀왕국",
    "meta": "애니메이션 · 모험 · 판타지",
    "meta2": "110분",
    "posterPath": "/rgnSY4Yz3tm8gutVedML3d8UYWy.jpg",
    "releaseDate": "2026-11-25",
    "audience": 382349,
    "boRank": 9,
    "status": "yes",
    "creditsLen": null,
    "cookies": [
      {
        "pos": "크레딧 중간",
        "len": "",
        "desc": "빌리와 앨리스가 기다리는 동안, 어리둥절한 계산원이 고양이 피규어 여러 개를 스캔하는 장면이 나옵니다. 계산원은 마지막 피규어를 든 채 봉투가 필요한지 묻습니다. 비프 로저 크럼척이 피규어를 낚아채며 괜찮다고, 자기가 직접 가져왔다고 말합니다. 빌리가 계산원에게 현금을 건네는 사이, 크럼척은 물건이 가득 찬 주전자 안으로 뛰어듭니다. 주전자는 유리문을 부수며 가게 밖으로 미끄러지듯 나갑니다. 빌리는 마법을 써서 계산원의 손에 있는 돈을 불려 파손된 문의 값을 치릅니다."
      }
    ],
    "tip": "",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/11/hexed-2026/"
  },
  {
    "id": "love-actually",
    "tmdbId": 508,
    "title": "러브 액츄얼리",
    "meta": "코미디 · 로맨스 · 드라마",
    "meta2": "135분",
    "posterPath": "/tvaPe5kPoJCLn0xycctkHUaph7w.jpg",
    "releaseDate": "2003-12-05",
    "audience": 337395,
    "boRank": 5,
    "status": "unknown",
    "creditsLen": null,
    "cookies": [],
    "tip": "아직 확인된 제보가 없습니다. 관람하셨다면 알려주세요.",
    "source": ""
  },
  {
    "id": "you-can-see-everything",
    "tmdbId": 1765072,
    "title": "유 캔 씨 에브리씽",
    "meta": "다큐멘터리",
    "meta2": "175분",
    "posterPath": "/9Qd6XmchupY6LCnxACo539JOTip.jpg",
    "releaseDate": "2026-12-09",
    "audience": 84001,
    "boRank": 7,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/10/you-can-see-everything-2026/"
  },
  {
    "id": "the-angry-birds-movie-3",
    "tmdbId": 1300926,
    "title": "앵그리버드 3: 버드 아일랜드를 지켜라!",
    "meta": "모험 · 애니메이션 · 코미디",
    "meta2": "98분",
    "posterPath": "/oXZy3zaifDN9x8Tl0qXNTTN7Uc5.jpg",
    "releaseDate": "2026-12-24",
    "audience": 10371,
    "boRank": 4,
    "status": "yes",
    "creditsLen": null,
    "cookies": [
      {
        "pos": "크레딧 중간",
        "len": "",
        "desc": "레드의 가족이 밤, 척과 함께 몸으로 말해요 게임을 하던 중, 근처에 거대한 우주선이 착륙하면서 게임이 중단됩니다. 이들은 우주선을 맞이하러 갔다가 어떤 존재를 만나는데, 그는 자신이 외계에서 왔으며 자기네 차원이 붕괴 직전이라고 말합니다. 그는 도움을 청하며 레드에게 가면을 건넵니다. 레드가 가면을 쓰자 눈 부분이 빛나기 시작합니다. 레드가 \"자, 너희도 나랑 같은 생각이야?\"라고 말합니다. 그러자 아기 Olly가 끼어들며 \"해보자!\"라고 외칩니다."
      },
      {
        "pos": "크레딧 종료 후",
        "len": "",
        "desc": "척이 나타나 이렇게 말합니다. \"잠깐! 아직도 여기서 뭐 해? 비밀 장면 같은 게 또 나올 줄 아는 거야? [웃음] 아니, 왜 이래! 그럴 리 없잖아! [갑자기 깨닫고 헉 하며] 어, 잠깐만… 어쩌면 내가 바로 그 장면인가 봐. 삼가 위로의 말씀을 드립니다.\" 그러고는 화면에서 나가려고 합니다."
      }
    ],
    "tip": "",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/12/angry-birds-movie-3-the-2026/"
  },
  {
    "id": "tmdb-1294380",
    "tmdbId": 1294380,
    "title": "실연당한 사람들을 위한 일곱 시 조찬모임",
    "meta": "드라마 · 로맨스",
    "meta2": "107분",
    "posterPath": "/oujBpMDvIG1sF2kvtblSd0ds96S.jpg",
    "releaseDate": "2026-12-30",
    "audience": 4581,
    "boRank": 8,
    "status": "unknown",
    "creditsLen": null,
    "cookies": [],
    "tip": "아직 확인된 제보가 없습니다. 관람하셨다면 알려주세요.",
    "source": ""
  },
  {
    "id": "fatherland",
    "tmdbId": 1437696,
    "title": "파더랜드",
    "meta": "드라마 · 역사",
    "meta2": "82분",
    "posterPath": "/rRf5c8zMvRjJpwCkvzOIC4tfRhB.jpg",
    "releaseDate": "2026-12-23",
    "audience": null,
    "boRank": null,
    "status": "unknown",
    "creditsLen": null,
    "cookies": [],
    "tip": "아직 확인된 제보가 없습니다. 관람하셨다면 알려주세요.",
    "source": ""
  },
  {
    "id": "mouse",
    "tmdbId": 1241052,
    "title": "마우스",
    "meta": "드라마 · 코미디",
    "meta2": "121분",
    "posterPath": "/iyKIgEH96Zm1OVdWiTzN3kJBNTC.jpg",
    "releaseDate": "2026-12-16",
    "audience": null,
    "boRank": null,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/11/mouse-2026/"
  },
  {
    "id": "tmdb-1552053",
    "tmdbId": 1552053,
    "title": "밤을 기다리는 사람들",
    "meta": "SF · 드라마",
    "meta2": "61분",
    "posterPath": "/dZOWZKj8HjXgVSelDXfhXYTv4U0.jpg",
    "releaseDate": "2026-12-16",
    "audience": null,
    "boRank": null,
    "status": "unknown",
    "creditsLen": null,
    "cookies": [],
    "tip": "아직 확인된 제보가 없습니다. 관람하셨다면 알려주세요.",
    "source": ""
  },
  {
    "id": "the-further-mis-adventures-of-cl",
    "tmdbId": 1457866,
    "title": "클리프 부스의 더 뻔뻔한 모험",
    "meta": "코미디 · 드라마 · 범죄",
    "meta2": "144분",
    "posterPath": "/gDtqZNmguNwbOfCq8vPt3wD5gLf.jpg",
    "releaseDate": "2026-12-09",
    "audience": null,
    "boRank": null,
    "status": "yes",
    "creditsLen": null,
    "cookies": [
      {
        "pos": "크레딧 중간",
        "len": "",
        "desc": "불타는 루시스 바 안에서 클리프가 바에 기대어 앉아 있고, 라디오에서는 \"To Know Him Is To Love Him\"이 흘러나오는 장면이 나옵니다. 클리프는 잘려 나간 손가락 끝을 바라보더니 \"이딴 건 나한테 아무 의미도 없어\"라고 말합니다."
      }
    ],
    "tip": "",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/12/further-mis-adventures-of-cliff-booth-the-2026/"
  },
  {
    "id": "mission-santa-yoyo-to-the-rescue",
    "tmdbId": 1455686,
    "title": "미션산타",
    "meta": "애니메이션 · 가족 · 모험",
    "meta2": "71분",
    "posterPath": "/yPjVZf1mlB4fGclHwFByGNlWarW.jpg",
    "releaseDate": "2026-12-09",
    "audience": null,
    "boRank": null,
    "status": "unknown",
    "creditsLen": null,
    "cookies": [],
    "tip": "아직 확인된 제보가 없습니다. 관람하셨다면 알려주세요.",
    "source": ""
  },
  {
    "id": "picnic-at-hanging-rock",
    "tmdbId": 11020,
    "title": "행잉록에서의 소풍: 디렉터스 컷",
    "meta": "드라마 · 미스터리",
    "meta2": "108분",
    "posterPath": "/s1UPktvKIqELzOdUpTAPSGfJFQT.jpg",
    "releaseDate": "2026-12-09",
    "audience": null,
    "boRank": null,
    "status": "unknown",
    "creditsLen": null,
    "cookies": [],
    "tip": "아직 확인된 제보가 없습니다. 관람하셨다면 알려주세요.",
    "source": ""
  },
  {
    "id": "klara-and-the-sun",
    "tmdbId": 858035,
    "title": "클라라와 태양",
    "meta": "SF · 드라마",
    "meta2": "117분",
    "posterPath": "/xqovj2p6HRsgHxN81qYAYF4StgM.jpg",
    "releaseDate": "2026-12-08",
    "audience": null,
    "boRank": null,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/10/klara-and-the-sun-2026/"
  },
  {
    "id": "ray-gunn",
    "tmdbId": 940009,
    "title": "레이 건",
    "meta": "애니메이션 · SF · 범죄",
    "meta2": "120분",
    "posterPath": "/cYnxwYJjtHp1wPUlQncGElz47PO.jpg",
    "releaseDate": "2026-12-02",
    "audience": null,
    "boRank": null,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "postcredits.mov · topstarnews.net (자동 조사)",
    "sourceUrl": "https://postcredits.mov/film/ray-gunn-2026/"
  },
  {
    "id": "the-invite",
    "tmdbId": 950028,
    "title": "완벽한 초대",
    "meta": "코미디 · 드라마 · 로맨스",
    "meta2": "108분",
    "posterPath": "/ijAmyoALwXsz4Rbd5YIK5hM6ROn.jpg",
    "releaseDate": "2026-12-02",
    "audience": null,
    "boRank": null,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/07/invite-the-2026/"
  },
  {
    "id": "behemoth",
    "tmdbId": 1452168,
    "title": "베헤모스!",
    "meta": "음악 · 드라마",
    "meta2": "127분",
    "posterPath": "/2PNzqkepAbSOmFYidPpkCWLvWL8.jpg",
    "releaseDate": "2026-12-02",
    "audience": null,
    "boRank": null,
    "status": "yes",
    "creditsLen": null,
    "cookies": [
      {
        "pos": "크레딧 중간",
        "len": "",
        "desc": "크레딧이 올라가는 동안 흐르는 곡은 알렉스의 할아버지가 연주하던 도중 세상을 떠났다고 알려진 바로 그 곡입니다. 곡이 끝날 무렵에는 누군가 쓰러지면서 물건들을 넘어뜨리는 소리가 들리고, 이어서 놀란 오케스트라 단원들의 반응이 들립니다."
      }
    ],
    "tip": "",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2026/12/behemoth-2026/"
  },
  {
    "id": "nuremberg",
    "tmdbId": 1214931,
    "title": "뉘른베르크",
    "meta": "역사 · 드라마",
    "meta2": "149분",
    "posterPath": "/4XrWoXmU0uiZyFugItApkHh4htD.jpg",
    "releaseDate": "2026-12-02",
    "audience": null,
    "boRank": null,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "aftercredits.com",
    "sourceUrl": "https://aftercredits.com/2025/11/nuremberg-2025/"
  },
  {
    "id": "tmdb-1559123",
    "tmdbId": 1559123,
    "title": "머지않아, 이별입니다",
    "meta": "드라마",
    "meta2": "125분",
    "posterPath": "/pTQCl0um7a9FzaJLwrfsXoGbh2j.jpg",
    "releaseDate": "2026-12-02",
    "audience": null,
    "boRank": null,
    "status": "no",
    "creditsLen": null,
    "cookies": [],
    "tip": "쿠키가 없습니다. 크레딧이 시작되면 바로 나가셔도 됩니다.",
    "source": "topstarnews.net (자동 조사)",
    "sourceUrl": "https://www.topstarnews.net/news/articleView.html?idxno=16291518"
  }
];

const INITIAL_VOTES = {
  "avengers-doomsday": {
    "up": 0,
    "down": 0
  },
  "tmdb-1586876": {
    "up": 0,
    "down": 0
  },
  "tmdb-1244809": {
    "up": 0,
    "down": 0
  },
  "dune-part-three": {
    "up": 0,
    "down": 0
  },
  "tmdb-1598766": {
    "up": 0,
    "down": 0
  },
  "hexed": {
    "up": 0,
    "down": 0
  },
  "love-actually": {
    "up": 0,
    "down": 0
  },
  "you-can-see-everything": {
    "up": 0,
    "down": 0
  },
  "the-angry-birds-movie-3": {
    "up": 0,
    "down": 0
  },
  "tmdb-1294380": {
    "up": 0,
    "down": 0
  },
  "fatherland": {
    "up": 0,
    "down": 0
  },
  "mouse": {
    "up": 0,
    "down": 0
  },
  "tmdb-1552053": {
    "up": 0,
    "down": 0
  },
  "the-further-mis-adventures-of-cl": {
    "up": 0,
    "down": 0
  },
  "mission-santa-yoyo-to-the-rescue": {
    "up": 0,
    "down": 0
  },
  "picnic-at-hanging-rock": {
    "up": 0,
    "down": 0
  },
  "klara-and-the-sun": {
    "up": 0,
    "down": 0
  },
  "ray-gunn": {
    "up": 0,
    "down": 0
  },
  "the-invite": {
    "up": 0,
    "down": 0
  },
  "behemoth": {
    "up": 0,
    "down": 0
  },
  "nuremberg": {
    "up": 0,
    "down": 0
  },
  "tmdb-1559123": {
    "up": 0,
    "down": 0
  }
};
