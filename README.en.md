[한국어](README.md) | [English](README.en.md) | [简体中文](README.zh.md)

# GREY ZONE · EARTH 2027

![Entrepreneur, head of state, public official, analyst, diplomat](frontend/careers.webp)

A Korean-language 3D strategy simulation starting from 202 countries and regions. Manage policies and crises quarterly and grow a personal career, a company, and a family clan. Public statistics are the starting point, and the outcomes are fictional.

## Running

Python 3.11 or 3.12 and a WebGL 2-capable browser are recommended.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python seed_world_entities.py
uvicorn main:app --reload --reload-exclude ".venv" --port 8000
```

On macOS and Linux, activate the virtual environment with `source .venv/bin/activate`. Open the [game](http://127.0.0.1:8000) and the [API documentation](http://127.0.0.1:8000/docs) at the same address. Initialization also runs when the server starts. To preserve a DB from an existing version, set a new SQLite URL in GREY_ZONE_DATABASE. Comparison views and past worlds in an existing DB are not converted automatically.

## First Game

1. In NEW GAME, select a country and a role card and confirm 1–3 goals. Entrepreneurs are good for testing AI and succession; individuals are good for testing a public-service career.
2. For multiplayer, check Allow friends to join. Check the world ID in World · Public Office · Elections and pass it only to trusted participants. Join in an individual role with that ID from another browser on the same server.
3. As an individual, after being appointed to OO-dong, carry out your duties. Open OO-gu, OO-si, and Republic of Korea elections, enter pledges, and run for office. Other participants refresh the list and vote. One online player's vote converts to 250 AI citizen votes. Vote counting and quarterly progression are handled by the world creator.
4. For territorial occupation and cession, use the provinces API in /docs. A country role and crisis level 4 or higher are required. 17 of the 20 si·do are Korea, and the example lower-level administrative districts are Daedeok-gu and Sintanjin-dong.

## Data and Limitations

- World Bank, World Development Indicators, [nominal GDP](https://api.worldbank.org/v2/country/all/indicator/NY.GDP.MKTP.CD?date=2023&format=json&per_page=400), [population](https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL?date=2023&format=json&per_page=400), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). 2023 statistics were collected on 2026-12-18, converted to billions of dollars and millions of people, and rounded. The reference for inclusion is the API update date of 2026-12-16. GDP has 9 missing values and population has 3. Model default values are used for earlier time points and missing indicators. Follow-up observation lines in comparison charts are displayed when additional data is loaded.
- Checkpoint names, company names, and geographic coordinates are in-game references. Debt, politics, finance, crises, population cohorts, and routes are models. Borders do not imply a legal judgment.
- [Three.js r169](https://github.com/mrdoob/three.js/tree/r169), OrbitControls, [topojson-client](https://github.com/topojson/topojson-client), [world-atlas](https://github.com/topojson/world-atlas), and the Three.js example Earth surface image are loaded from a CDN. A network connection is required. The server-disconnected demo runs only in the browser and does not support server saving or elections.
- This is a SQLite single-process local prototype. For PostgreSQL, only porting-reference SQL is provided. Sessions are distinguished by HttpOnly cookies. If GREY_ZONE_SESSION_KEY is not set, the key changes on restart. For HTTPS deployment, use GREY_ZONE_HTTPS=1. There are no signup restrictions, account recovery, or rate limits, so do not expose it as a public internet game server.
- The original code license is [Apache-2.0](LICENSE). The role images are AI-generated fictional people. External data and libraries are subject to each provider's terms.

## Tests

```bash
python -m compileall -q .
python -m pip install ruff
ruff check .
python -m pytest -v tests/test_grey_zone_e2e.py
```
