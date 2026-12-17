# GREY ZONE · EARTH 2027

한국어 3D 지구본에서 출발 국가와 역할을 선택하고 분기별 위기를 관리하는 로컬 전략 시뮬레이션 프로토타입입니다. 국가·지역 202곳을 검색할 수 있고, 개인·기업·국가·기관 등 다섯 역할로 시작할 수 있습니다. 지도와 국경 표시는 게임 연출용이며 수치는 가상 시나리오 데이터입니다.

## 빠른 시작

Python 3.11 이상을 준비하고 저장소 루트에서 실행합니다.

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS 또는 Linux에서는 source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

브라우저에서 [게임](http://127.0.0.1:8000)을 열고 **QUICK LAUNCH**를 선택합니다. 목표 카드를 선택하고 **목표 확정 및 작전 개시**를 누릅니다. 상단 **딜레마**에서 선택의 비용을 비교한 뒤 **+1분기**로 시간을 전진시키세요. **NEW GAME**에서 다른 국가와 역할을 고를 수 있습니다. API 목록은 [로컬 문서](http://127.0.0.1:8000/docs)에서 확인합니다.

- 첫 실행 때 SQLite 파일 `grey_zone_earth2027.db`에 스키마와 시나리오 수치를 생성합니다. 다른 파일이 필요하면 환경 변수 `GREY_ZONE_DATABASE`에 별도 SQLite URL을 지정합니다.
- 지구본은 외부 CDN의 Three.js, OrbitControls, topojson-client 및 world-atlas 경계 데이터를 사용합니다. WebGL 2와 인터넷 연결이 필요합니다. 경계 데이터 로드에 실패하면 좌표 핀으로 표시합니다.
- 이 버전은 로컬 시연용입니다. 인증과 사용자별 권한 검증이 완비되어 있지 않으므로 공용 서버에 노출하지 마세요. 계정과 인물에는 가명을 사용하세요. WebSocket 동기화는 단일 프로세스를 전제로 합니다.

## 구성

| 경로 | 역할 |
| --- | --- |
| `frontend/index.html` | 지구본, 국가 선택, 시작 브리핑, 딜레마, 분기 진행, 채팅 |
| `main.py`, `demo_database.py`, `countries.json` | FastAPI 통합 진입점, 초기 DB 및 게임 데이터 |
| `schema*.sql`, `snapshot_initializer.py` | 원천 데이터, 시작 시점 스냅샷, 시뮬레이션 상태 분리 |
| `world_onboarding_api.py`, `tick_orchestrator.py`, `ws_broadcaster.py` | 시작 설정, 분기 처리, 실시간 동기화 |
| `v21_engines.py`, `corporate_engine.py`, `dynasty_engine.py`, `foundation_ai_engine.py` | 재정·인구·위기·첩보, 기업과 가문, AI 산업 계산 |
| `dilemma_catalog.json`, `dilemma_resolver.py` | 위기 카드 20종, 선택지 41개, 결과 반영 |
| `progression_engine.py`, `province_engine.py`, `admin_election_engine.py` | 승급, 지역 통제, 행정직 및 선거 API |

제공된 설계와 코드에서 최신 지구본과 서버 모듈을 구성했습니다. 원문에서 접혀 있던 카드 선택지와 보상은 새로 설계했습니다. 행정구역과 선거 등은 서버 모듈 단계로, 국가별 하위 행정구역 자료와 전체 조작 화면은 포함하지 않습니다. `docs/postgres-notes.sql`은 이식 참고 자료입니다. 기본 실행 환경은 SQLite입니다.

## 검사

```bash
python -m pip install ruff
python -m compileall -q .
ruff check .
python -m pytest -v tests/test_grey_zone_e2e.py
```

`main` 푸시 및 PR에서 GitHub Actions가 Python 3.11로 실행됩니다. 테스트는 별도의 메모리 DB와 임시 DB를 사용하며, 기준일 이후 정보 차단, 스냅샷 불변성, 초기화 재현성, 역할별 목표, 분기 진행, 승계, 첩보 판정, 정책 시차, 서버 초기화와 위기 카드 처리를 검사합니다.
