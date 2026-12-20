[한국어](README.md) | [English](README.en.md) | [简体中文](README.zh.md)

# GREY ZONE · EARTH 2027

![기업가, 국가원수, 공무원, 분석관, 외교관](frontend/careers.webp)

국가·지역 202곳에서 시작하는 한국어 3D 전략 시뮬레이션입니다. 분기별로 정책과 위기를 관리하고 개인 경력과 기업, 가문을 성장시킵니다. 공개 통계는 출발점이며 결과는 가상입니다.

## 실행

Python 3.11 또는 3.12와 WebGL 2 지원 브라우저를 권장합니다.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python seed_world_entities.py
uvicorn main:app --reload --reload-exclude ".venv" --port 8000
```

macOS와 Linux에서는 가상환경을 `source .venv/bin/activate`로 활성화합니다. [게임](http://127.0.0.1:8000)과 [API 문서](http://127.0.0.1:8000/docs)를 같은 주소에서 여세요. 초기화는 서버 시작 때도 실행됩니다. 기존 버전의 DB를 보존하려면 새 SQLite URL을 GREY_ZONE_DATABASE에 설정하세요. 기존 DB의 비교 뷰와 과거 월드는 자동 변환하지 않습니다.

## 첫 게임

1. NEW GAME에서 국가와 역할 카드를 선택하고 목표 1~3개를 확정합니다. 기업가는 AI와 승계, 개인은 공직 경력을 시험하기 좋습니다.
2. 멀티플레이는 친구 참가 허용을 체크합니다. 월드 · 공직 · 선거에서 월드 ID를 확인하고 신뢰하는 참가자에게만 전달합니다. 같은 서버의 다른 브라우저에서 해당 ID로 개인 역할에 참가합니다.
3. 개인으로 OO동 임용 후 업무를 수행합니다. OO구, OO시, 대한민국 선거를 개설하고 공약을 입력해 출마합니다. 다른 참가자는 목록 갱신 후 투표합니다. 온라인 플레이어 한 표는 AI 시민 250표로 환산합니다. 개표와 분기 진행은 월드 개설자가 담당합니다.
4. 영토 점령과 할양은 /docs의 provinces API를 이용합니다. 국가 역할과 위기 4단계 이상이 필요합니다. 20개 시·도 중 17개가 한국이며 하위 행정구역은 대덕구와 신탄진동이 예시입니다.

## 자료와 한계

- World Bank, World Development Indicators, [명목 GDP](https://api.worldbank.org/v2/country/all/indicator/NY.GDP.MKTP.CD?date=2023&format=json&per_page=400), [인구](https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL?date=2023&format=json&per_page=400), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). 2023년 통계를 2026-12-18에 수집하고 십억 달러와 백만 명으로 환산해 반올림했습니다. 반영 기준은 API 갱신일 2026-12-16입니다. GDP 9건, 인구 3건은 결측입니다. 이전 시점과 결측 지표에는 모델 기본값을 사용합니다. 비교 차트의 후속 관측선은 추가 자료를 적재하면 표시됩니다.
- 관문, 기업 명칭과 지리 좌표는 게임용 참조입니다. 부채, 정치, 재무, 위기, 인구 코호트와 항로는 모형입니다. 국경은 법적 판단을 뜻하지 않습니다.
- [Three.js r169](https://github.com/mrdoob/three.js/tree/r169), OrbitControls, [topojson-client](https://github.com/topojson/topojson-client), [world-atlas](https://github.com/topojson/world-atlas) 및 Three.js 예제 지구 표면 이미지는 CDN에서 로드합니다. 네트워크가 필요합니다. 서버 미연결 데모는 브라우저에서만 동작하며 서버 저장과 선거를 지원하지 않습니다.
- SQLite 단일 프로세스 로컬 프로토타입입니다. PostgreSQL은 이식 참고 SQL만 제공합니다. 세션은 HttpOnly 쿠키로 구분합니다. GREY_ZONE_SESSION_KEY 미설정 시 재시작하면 키가 변경됩니다. HTTPS 배포 시 GREY_ZONE_HTTPS=1을 사용하세요. 가입 제한과 계정 복구, 요청량 제한이 없으므로 공용 인터넷 게임 서버로 노출하지 마세요.
- 원본 코드의 라이선스는 [Apache-2.0](LICENSE)입니다. 역할 그림은 AI로 생성한 가상 인물입니다. 외부 데이터와 라이브러리는 각 제공자의 조건이 적용됩니다.

## 검사

```bash
python -m compileall -q .
python -m pip install ruff
ruff check .
python -m pytest -v tests/test_grey_zone_e2e.py
```
