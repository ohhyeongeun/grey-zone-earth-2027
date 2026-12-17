# GREY ZONE: EARTH 2027

**ONE WORLD. MANY FUTURES.**

현실 공개 데이터 기반 3계층 초기화(`REAL_WORLD` / `INITIAL_SNAPSHOT` / `SIMULATION_WORLD`), 거시경제·래퍼 곡선·구축효과·인구 재정 절벽·파운데이션 AI·가문 승계·시도(ADM1) 점령·최하위(ADM3) 행정직 승진 및 온라인 선거·실시간 WebSocket·Three.js WebGL 2.0(Natural Earth 110m) 3D 지구본 통합 저장소입니다.

## 디렉터리 구조

- `main.py` — FastAPI 통합 앱 진입점 및 `frontend/index.html` 서빙
- `schema.sql` — 3계층(`rw_*`, `snap_*`, `sim_*`) 통합 SQLite/PostgreSQL DDL + `v_world_comparison`
- `schema_provinces.sql` — 시·도(ADM1) 점령·할양 확장 DDL
- `schema_admin_hierarchy.sql` — 국가~읍·면·동(ADM0~3) 행정계층·공직·온라인 선거 DDL
- `v21_engines.py` — 래퍼 곡선, 구축효과·신용등급·금융 전염, 인구·연금 재정 절벽, 위기 고조 사다리, NATO A~F/1~6 첩보 융합
- `corporate_engine.py`, `foundation_ai_engine.py`, `dynasty_engine.py` — v2.3 기업 재무·파운데이션 AI·가문 상속/승계 엔진
- `snapshot_initializer.py`, `world_onboarding_api.py` — 미래 정보 차단 스냅샷 초기화 및 역할별 브리핑·목표 등록 API
- `tick_orchestrator.py`, `ws_broadcaster.py` — 분기 통합 틱 오케스트레이터 및 실시간 멀티플레이어 WebSocket 브로드캐스터
- `dilemma_catalog.json`, `dilemma_resolver.py` — 20종 딜레마 이벤트 카드 카탈로그 및 실시간 해결 API
- `progression_engine.py` — Tier 1~5 승급·권한 해금·미해금 기능 403 차단 데코레이터
- `province_engine.py`, `admin_election_engine.py` — 프로빈스 점령/할양 및 최하위 행정직 승진·온라인 선거 엔진
- `frontend/index.html` — Three.js WebGL 2.0 + Natural Earth 110m + 202개국 검색·필터 프런트엔드
- `tests/test_grey_zone_e2e.py` — FastAPI + 인메모리 SQLite E2E 통합 테스트 스위트
- `.github/workflows/test.yml` — GitHub Actions 자동 컴파일·린트·E2E 테스트 워크플로

## 로컬 실행

```bash
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

브라우저에서 `http://localhost:8000`으로 접속하면 3D 지구본과 온보딩 UI를 바로 실행할 수 있습니다.

## 테스트 실행

```bash
PYTHONPATH=. pytest -v tests/test_grey_zone_e2e.py
```

## 안내

- 가상 시뮬레이션 계산 결과는 실제 정책 효과나 시장 예측을 증명하지 않습니다.
- 백엔드 서버가 미연결된 상태에서도 `frontend/index.html`은 오프라인 데모 폴백 모드로 동작합니다.
