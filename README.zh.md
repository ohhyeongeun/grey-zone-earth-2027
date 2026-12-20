[한국어](README.md) | [English](README.en.md) | [简体中文](README.zh.md)

# GREY ZONE · EARTH 2027

![企业家、国家元首、公务员、分析师、外交官](frontend/careers.webp)

一款从 202 个国家·地区开始的韩语 3D 策略模拟游戏。按季度管理政策与危机，发展个人职业、企业和家族。公开统计数据是出发点，结果是虚构的。

## 运行

建议使用 Python 3.11 或 3.12 以及支持 WebGL 2 的浏览器。

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python seed_world_entities.py
uvicorn main:app --reload --reload-exclude ".venv" --port 8000
```

在 macOS 和 Linux 上，用 `source .venv/bin/activate` 激活虚拟环境。在同一地址打开[游戏](http://127.0.0.1:8000)和 [API 文档](http://127.0.0.1:8000/docs)。初始化在服务器启动时也会运行。如要保留现有版本的 DB，请在 GREY_ZONE_DATABASE 中设置新的 SQLite URL。现有 DB 的比较视图和过往世界不会自动转换。

## 第一局游戏

1. 在 NEW GAME 中选择国家和角色卡，确定 1~3 个目标。企业家适合测试 AI 与继承，个人适合测试公职职业。
2. 多人游戏时勾选允许朋友加入。在世界·公职·选举中确认世界 ID，只传给可信的参与者。在同一服务器的另一浏览器中用该 ID 以个人角色加入。
3. 作为个人，被任命到 OO洞后履行职责。开设 OO区、OO市、大韩民国选举，输入竞选承诺并参选。其他参与者刷新列表后投票。一名在线玩家的一票换算为 AI 市民 250 票。计票和季度推进由世界创建者负责。
4. 领土占领与割让使用 /docs 的 provinces API。需要国家角色和 4 级以上危机。20 个市·道中有 17 个是韩国，下级行政区示例为大德区和新滩津洞。

## 数据与局限

- World Bank、World Development Indicators、[名义 GDP](https://api.worldbank.org/v2/country/all/indicator/NY.GDP.MKTP.CD?date=2023&format=json&per_page=400)、[人口](https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL?date=2023&format=json&per_page=400)、[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。2023 年统计数据于 2026-12-18 收集，换算为十亿美元和百万人并四舍五入。纳入依据为 API 更新日期 2026-12-16。GDP 缺失 9 项，人口缺失 3 项。更早的时间点和缺失指标使用模型默认值。比较图表的后续观测线在载入额外数据时显示。
- 关口、企业名称和地理坐标是游戏用参考。债务、政治、财务、危机、人口队列和航线是模型。边境不意味着法律判断。
- [Three.js r169](https://github.com/mrdoob/three.js/tree/r169)、OrbitControls、[topojson-client](https://github.com/topojson/topojson-client)、[world-atlas](https://github.com/topojson/world-atlas) 以及 Three.js 示例地球表面图像从 CDN 加载。需要网络。未连接服务器的演示仅在浏览器中运行，不支持服务器保存和选举。
- 这是 SQLite 单进程本地原型。PostgreSQL 仅提供移植参考 SQL。会话以 HttpOnly cookie 区分。未设置 GREY_ZONE_SESSION_KEY 时，重启后密钥会变更。HTTPS 部署时请使用 GREY_ZONE_HTTPS=1。没有注册限制、账户恢复和请求量限制，因此不要将其暴露为公共互联网游戏服务器。
- 原始代码许可证为 [Apache-2.0](LICENSE)。角色图片是 AI 生成的虚构人物。外部数据和库适用各提供方的条款。

## 检查

```bash
python -m compileall -q .
python -m pip install ruff
ruff check .
python -m pytest -v tests/test_grey_zone_e2e.py
```
