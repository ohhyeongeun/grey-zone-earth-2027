from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, text
from starlette.concurrency import run_in_threadpool

import tick_orchestrator
from snapshot_initializer import new_id
from ws_broadcaster import WorldConnectionManager, get_ws_manager

# =============================================================================
# 1. 카탈로그 로더 (dilemma_catalog.json)
# =============================================================================

CATALOG_PATH = Path(__file__).parent / "dilemma_catalog.json"
_CATALOG_CACHE: dict[str, dict[str, Any]] | None = None


def load_dilemma_catalog(path: Path = CATALOG_PATH) -> dict[str, dict[str, Any]]:
    """event_code -> 딜레마 카드 정의 딕셔너리 로드."""
    global _CATALOG_CACHE
    if _CATALOG_CACHE is None:
        raw = json.loads(path.read_text(encoding="utf-8"))
        _CATALOG_CACHE = {d["event_code"]: d for d in raw["dilemmas"]}
    return _CATALOG_CACHE


def reset_catalog_cache() -> None:
    global _CATALOG_CACHE
    _CATALOG_CACHE = None


# =============================================================================
# 2. 요청 / 응답 스키마 (Pydantic v2)
# =============================================================================

class SpawnDilemmaRequest(BaseModel):
    target_player_id: str = Field(..., description="카드를 수신할 sim_players.player_id")
    event_code: str = Field(..., description="dilemma_catalog.json의 event_code")
    context_refs: dict[str, str] = Field(
        default_factory=dict,
        description="명시적 대상 ID 오버라이드 (예: country_id, corp_id, dynasty_id, model_id)",
    )


class ResolveDilemmaRequest(BaseModel):
    player_id: str = Field(..., description="요청 플레이어 ID (target_player_id 소유권 검증용)")
    chosen_option_key: str = Field(..., description="선택한 option.key")


class DilemmaResolutionResponse(BaseModel):
    instance_id: str
    world_id: str
    event_code: str
    category: str
    chosen_option_key: str
    chosen_option_label: str
    resolved_at_date: str
    applied_changes: dict[str, Any]
    trait_granted: dict[str, Any] | None = None
    chronicle_headline: str
    public_broadcast_sent: bool


# =============================================================================
# 3. 딜레마 스폰 · 해결 트랜잭션 서비스
# =============================================================================

class DilemmaResolverService:
    def __init__(self, engine: Engine, catalog: dict[str, dict[str, Any]] | None = None) -> None:
        self.engine = engine
        self.catalog = catalog if catalog is not None else load_dilemma_catalog()

    def list_pending_dilemmas(self, world_id: str, player_id: str) -> list[dict[str, Any]]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT instance_id, event_code, category, status, options_json, triggered_at_date
                    FROM sim_dilemma_instances
                    WHERE world_id = :wid AND target_player_id = :pid AND status = 'PENDING'
                    ORDER BY triggered_at_date DESC
                """),
                {"wid": world_id, "pid": player_id},
            ).mappings().all()
            return [
                {
                    "instance_id": r["instance_id"],
                    "event_code": r["event_code"],
                    "category": r["category"],
                    "status": r["status"],
                    "triggered_at_date": r["triggered_at_date"],
                    "card": json.loads(r["options_json"]),
                }
                for r in rows
            ]

    def spawn_dilemma(self, world_id: str, req: SpawnDilemmaRequest) -> dict[str, Any]:
        """카탈로그의 딜레마를 sim_dilemma_instances에 PENDING 상태로 적재."""
        card = self.catalog.get(req.event_code)
        if not card:
            raise HTTPException(status_code=404, detail=f"알 수 없는 딜레마 코드: {req.event_code}")

        with self.engine.begin() as conn:
            world = conn.execute(
                text("SELECT current_date FROM sim_worlds WHERE world_id = :wid"),
                {"wid": world_id},
            ).mappings().first()
            if not world:
                raise HTTPException(status_code=404, detail=f"월드를 찾을 수 없습니다: {world_id}")

            player = conn.execute(
                text("SELECT player_id FROM sim_players WHERE world_id = :wid AND player_id = :pid"),
                {"wid": world_id, "pid": req.target_player_id},
            ).scalar()
            if not player:
                raise HTTPException(status_code=404, detail=f"플레이어를 찾을 수 없습니다: {req.target_player_id}")

            instance_id = new_id("dil")
            payload = {
                "title": card["title"],
                "summary": card["summary"],
                "public_impact": card["public_impact"],
                "context_refs": req.context_refs,
                "options": card["options"],
            }
            conn.execute(
                text("""
                    INSERT INTO sim_dilemma_instances
                    (instance_id, world_id, target_player_id, event_code, category,
                     status, options_json, triggered_at_date)
                    VALUES (:iid, :wid, :pid, :ecode, :cat, 'PENDING', :opts, :tdate)
                """),
                {
                    "iid": instance_id,
                    "wid": world_id,
                    "pid": req.target_player_id,
                    "ecode": card["event_code"],
                    "cat": card["category"],
                    "opts": json.dumps(payload, ensure_ascii=False),
                    "tdate": world["current_date"],
                },
            )
            return {
                "instance_id": instance_id,
                "world_id": world_id,
                "target_player_id": req.target_player_id,
                "event_code": card["event_code"],
                "category": card["category"],
                "triggered_at_date": world["current_date"],
                "card": payload,
            }

    def resolve_dilemma(
        self, world_id: str, instance_id: str, req: ResolveDilemmaRequest
    ) -> tuple[DilemmaResolutionResponse, bool, bool]:
        """
        원자적 DB 트랜잭션으로 딜레마 선택지 검증 및 실제 상태 반영.
        반환값: (응답 객체, public_impact 여부, 위기 경보 승격 여부)
        """
        with self.engine.begin() as conn:
            inst = conn.execute(
                text("""
                    SELECT d.*, w.current_date
                    FROM sim_dilemma_instances d
                    JOIN sim_worlds w ON w.world_id = d.world_id
                    WHERE d.world_id = :wid AND d.instance_id = :iid
                """),
                {"wid": world_id, "iid": instance_id},
            ).mappings().first()

            if not inst:
                raise HTTPException(status_code=404, detail=f"딜레마 인스턴스를 찾을 수 없습니다: {instance_id}")
            if inst["target_player_id"] != req.player_id:
                raise HTTPException(status_code=403, detail="해당 딜레마를 해결할 권한이 없습니다.")
            if inst["status"] != "PENDING":
                raise HTTPException(status_code=409, detail=f"이미 처리된 딜레마입니다: {inst['status']}")

            stored = json.loads(inst["options_json"])
            # tick_orchestrator에서 간략 포맷으로 생성한 경우 카탈로그 정의로 보완
            raw_options = stored.get("options", [])
            option = next((o for o in raw_options if o.get("key") == req.chosen_option_key), None)
            if option is None and inst["event_code"] in self.catalog:
                option = next(
                    (o for o in self.catalog[inst["event_code"]]["options"] if o["key"] == req.chosen_option_key),
                    None,
                )
            if option is None:
                raise HTTPException(status_code=400, detail=f"유효하지 않은 선택지입니다: {req.chosen_option_key}")

            effects: dict[str, Any] = option.get("effects", {})
            ctx = self._resolve_player_entities(conn, world_id, req.player_id, stored.get("context_refs", {}))
            applied: dict[str, Any] = {}

            # 1) 국가 거시 지표 반영
            if "country" in effects and ctx.get("country_id"):
                applied["country"] = self._apply_country_effects(conn, world_id, ctx["country_id"], effects["country"])

            # 2) 국내 정치·이익집단·법치 반영
            if "politics" in effects and ctx.get("country_id"):
                applied["politics"] = self._apply_politics_effects(conn, world_id, ctx["country_id"], effects["politics"])

            # 3) 기업 재무·시총·독과점 반영
            if "corp" in effects and ctx.get("corp_id"):
                applied["corp"] = self._apply_corp_effects(conn, ctx["corp_id"], effects["corp"])

            # 4) 파운데이션 AI 모델 상태·전력·정렬·보안 반영
            if "ai_model" in effects and ctx.get("model_id"):
                applied["ai_model"] = self._apply_ai_effects(conn, ctx["model_id"], effects["ai_model"])

            # 5) 가문 패밀리오피스·지배구조·구성원 갈등 반영
            if "dynasty" in effects and ctx.get("dynasty_id"):
                applied["dynasty"] = self._apply_dynasty_effects(conn, ctx["dynasty_id"], effects["dynasty"])

            # 6) 지분율·의결권 변동 반영
            if "equity" in effects and ctx.get("corp_id") and (ctx.get("dynasty_id") or ctx.get("character_id")):
                h_type = "DYNASTY" if ctx.get("dynasty_id") else "CHARACTER"
                h_id = ctx.get("dynasty_id") or ctx["character_id"]
                applied["equity"] = self._apply_equity_effects(conn, world_id, h_type, h_id, ctx["corp_id"], effects["equity"])

            # 7) 양국 외교 긴장도·정보 안개·막후 협상 반영
            is_crisis_escalated = False
            if "bilateral" in effects and ctx.get("country_id"):
                applied["bilateral"] = self._apply_bilateral_effects(conn, world_id, ctx["country_id"], effects["bilateral"])
                if float(effects["bilateral"].get("tension_delta", 0.0)) >= 10.0:
                    is_crisis_escalated = True

            # 8) 역할 XP · 명성(Renown) 반영
            if "progression" in effects:
                applied["progression"] = self._apply_progression_effects(
                    conn, world_id, ctx["prog_subject_type"], ctx["prog_subject_id"], effects["progression"]
                )

            # 9) 영구 트레잇(Trait) 부여
            trait_granted = None
            if "grant_trait" in option:
                gt = option["grant_trait"]
                subj_map = {
                    "NATION": ctx.get("country_id"),
                    "CORPORATION": ctx.get("corp_id"),
                    "DYNASTY": ctx.get("dynasty_id"),
                    "CHARACTER": ctx.get("character_id"),
                }
                subj_id = subj_map.get(gt["subject"]) or ctx["prog_subject_id"]
                trait_id = new_id("trt")
                conn.execute(
                    text("""
                        INSERT INTO sim_traits
                        (trait_instance_id, world_id, subject_type, subject_id, trait_code, modifiers_json, acquired_at_date)
                        VALUES (:tid, :wid, :stype, :sid, :tcode, :mods, :adate)
                    """),
                    {
                        "tid": trait_id, "wid": world_id, "stype": gt["subject"], "sid": subj_id,
                        "tcode": gt["code"], "mods": json.dumps(gt.get("modifiers", {})),
                        "adate": inst["current_date"],
                    },
                )
                trait_granted = {"trait_instance_id": trait_id, "subject_type": gt["subject"], "trait_code": gt["code"]}

            # 10) 딜레마 상태 RESOLVED 확정 및 연대기 기록
            headline = option.get("chronicle_headline") or f"[{inst['event_code']}] 선택지 '{option.get('label', req.chosen_option_key)}' 집행"
            conn.execute(
                text("""
                    UPDATE sim_dilemma_instances
                    SET status = 'RESOLVED',
                        chosen_option_key = :ckey,
                        consequences_json = :cons,
                        resolved_at_date = :rdate
                    WHERE instance_id = :iid
                """),
                {
                    "ckey": req.chosen_option_key,
                    "cons": json.dumps({"applied": applied, "trait": trait_granted}, ensure_ascii=False),
                    "rdate": inst["current_date"],
                    "iid": instance_id,
                },
            )
            conn.execute(
                text("""
                    INSERT INTO sim_chronicle_events
                    (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                    VALUES (:cid, :wid, :gdate, :etype, :hl, :actors, :imp)
                """),
                {
                    "cid": new_id("chr"), "wid": world_id, "gdate": inst["current_date"],
                    "etype": "CRISIS" if is_crisis_escalated else inst["category"],
                    "hl": headline,
                    "actors": json.dumps([a for a in [req.player_id, ctx.get("country_id"), ctx.get("corp_id")] if a]),
                    "imp": json.dumps(applied, ensure_ascii=False),
                },
            )

            public_impact = bool(stored.get("public_impact", True))
            resp = DilemmaResolutionResponse(
                instance_id=instance_id,
                world_id=world_id,
                event_code=inst["event_code"],
                category=inst["category"],
                chosen_option_key=req.chosen_option_key,
                chosen_option_label=option.get("label", req.chosen_option_key),
                resolved_at_date=inst["current_date"],
                applied_changes=applied,
                trait_granted=trait_granted,
                chronicle_headline=headline,
                public_broadcast_sent=public_impact,
            )
            return resp, public_impact, is_crisis_escalated

    # -------------------------------------------------------------------------
    # 내부 헬퍼: 플레이어 소속 엔티티 역추적 & 영역별 효과 적용
    # -------------------------------------------------------------------------
    def _resolve_player_entities(
        self, conn: Connection, world_id: str, player_id: str, overrides: dict[str, str]
    ) -> dict[str, str | None]:
        p = conn.execute(
            text("SELECT role_type, controlled_id FROM sim_players WHERE world_id = :wid AND player_id = :pid"),
            {"wid": world_id, "pid": player_id},
        ).mappings().one()

        role, ctrl = p["role_type"], p["controlled_id"]
        ctx: dict[str, str | None] = {
            "country_id": overrides.get("country_id"),
            "character_id": overrides.get("character_id"),
            "corp_id": overrides.get("corp_id"),
            "dynasty_id": overrides.get("dynasty_id"),
            "model_id": overrides.get("model_id"),
            "prog_subject_type": "NATION" if role == "NATION" else ("CORPORATION" if role == "CORPORATION" else "PLAYER"),
            "prog_subject_id": ctrl if role in ("NATION", "CORPORATION") else player_id,
        }

        if role == "NATION" and not ctx["country_id"]:
            ctx["country_id"] = ctrl
        elif role == "CORPORATION":
            ctx["corp_id"] = ctx["corp_id"] or ctrl
        else:
            ctx["character_id"] = ctx["character_id"] or ctrl

        if ctx["corp_id"] and not ctx["country_id"]:
            ctx["country_id"] = conn.execute(
                text("SELECT hq_country_id FROM sim_corporations WHERE corp_id = :cid"),
                {"cid": ctx["corp_id"]},
            ).scalar()

        if ctx["character_id"] and not ctx["country_id"]:
            ctx["country_id"] = conn.execute(
                text("SELECT residence_country_id FROM sim_characters WHERE character_id = :cid"),
                {"cid": ctx["character_id"]},
            ).scalar()

        if not ctx["dynasty_id"] and ctx["character_id"]:
            ctx["dynasty_id"] = conn.execute(
                text("SELECT dynasty_id FROM sim_dynasties WHERE world_id = :wid AND head_character_id = :hid"),
                {"wid": world_id, "hid": ctx["character_id"]},
            ).scalar()

        if not ctx["dynasty_id"] and ctx["corp_id"]:
            ctx["dynasty_id"] = conn.execute(
                text("""
                    SELECT holder_id FROM sim_equity_holdings
                    WHERE world_id = :wid AND holder_type = 'DYNASTY' AND target_corp_id = :tcid LIMIT 1
                """),
                {"wid": world_id, "tcid": ctx["corp_id"]},
            ).scalar()

        if not ctx["corp_id"] and (ctx["dynasty_id"] or ctx["character_id"]):
            hid = ctx["dynasty_id"] or ctx["character_id"]
            ctx["corp_id"] = conn.execute(
                text("SELECT target_corp_id FROM sim_equity_holdings WHERE world_id = :wid AND holder_id = :hid LIMIT 1"),
                {"wid": world_id, "hid": hid},
            ).scalar()

        if not ctx["model_id"] and ctx["corp_id"]:
            ctx["model_id"] = conn.execute(
                text("SELECT model_id FROM sim_foundation_models WHERE world_id = :wid AND owner_corp_id = :cid LIMIT 1"),
                {"wid": world_id, "cid": ctx["corp_id"]},
            ).scalar()

        return ctx

    def _apply_country_effects(self, conn: Connection, world_id: str, country_id: str, eff: dict[str, Any]) -> dict[str, Any]:
        row = dict(conn.execute(
            text("SELECT * FROM sim_countries WHERE world_id = :wid AND country_id = :cid"),
            {"wid": world_id, "cid": country_id},
        ).mappings().one())

        clamp_rules = {
            "public_trust_delta": ("public_trust", 0.0, 100.0),
            "political_power_delta": ("political_power", 0.0, 200.0),
            "strategic_deterrence_delta": ("strategic_deterrence", 0.0, 100.0),
            "strategic_stability_delta": ("strategic_stability", 0.0, 100.0),
            "debt_to_gdp_delta": ("debt_to_gdp", 0.0, 4.0),
            "policy_interest_rate_delta": ("policy_interest_rate", 0.0, 0.40),
            "inflation_rate_delta": ("inflation_rate", -0.05, 0.80),
            "energy_self_sufficiency_delta": ("energy_self_sufficiency", 0.0, 1.0),
            "power_grid_spare_gw_delta": ("power_grid_spare_gw", 0.0, 500.0),
            "automation_growth_delta": ("automation_growth", 0.0, 0.12),
            "carbon_intensity_delta": ("carbon_intensity", 0.05, 1.50),
            "food_reserve_days_delta": ("food_reserve_days", 0.0, 365.0),
            "fx_reserves_delta": ("fx_reserves_usd_bn", 0.0, 5000.0),
            "capital_openness_delta": ("capital_openness", 0.05, 1.0),
        }
        updates: dict[str, Any] = {}
        for k, (col, lo, hi) in clamp_rules.items():
            if k in eff:
                updates[col] = round(max(lo, min(hi, float(row[col]) + float(eff[k]))), 4)
        if "cbam_tariff_active" in eff:
            updates["cbam_tariff_active"] = int(eff["cbam_tariff_active"])

        if updates:
            set_sql = ", ".join(f"{col} = :{col}" for col in updates)
            conn.execute(
                text(f"UPDATE sim_countries SET {set_sql} WHERE world_id = :wid AND country_id = :cid"),
                {**updates, "wid": world_id, "cid": country_id},
            )
        return updates

    def _apply_politics_effects(self, conn: Connection, world_id: str, country_id: str, eff: dict[str, Any]) -> dict[str, Any]:
        row = conn.execute(
            text("SELECT unrest_level, rule_of_law, interest_groups_json FROM sim_politics WHERE world_id = :wid AND country_id = :cid"),
            {"wid": world_id, "cid": country_id},
        ).mappings().one()

        unrest = round(max(0.0, min(100.0, float(row["unrest_level"]) + float(eff.get("unrest_delta", 0.0)))), 2)
        rol = round(max(0.05, min(1.0, float(row["rule_of_law"]) + float(eff.get("rule_of_law_delta", 0.0)))), 4)
        groups = json.loads(row["interest_groups_json"])
        for g_name, delta in eff.get("group_deltas", {}).items():
            groups[g_name] = round(max(0.0, min(100.0, float(groups.get(g_name, 50.0)) + float(delta))), 2)

        conn.execute(
            text("""
                UPDATE sim_politics
                SET unrest_level = :u, rule_of_law = :r, interest_groups_json = :ig
                WHERE world_id = :wid AND country_id = :cid
            """),
            {"u": unrest, "r": rol, "ig": json.dumps(groups, ensure_ascii=False), "wid": world_id, "cid": country_id},
        )
        return {"unrest_level": unrest, "rule_of_law": rol, "interest_groups": groups}

    def _apply_corp_effects(self, conn: Connection, corp_id: str, eff: dict[str, Any]) -> dict[str, Any]:
        row = dict(conn.execute(
            text("SELECT * FROM sim_corporations WHERE corp_id = :cid"),
            {"cid": corp_id},
        ).mappings().one())

        updates: dict[str, Any] = {}
        if "cash_balance_delta" in eff:
            updates["cash_balance"] = round(float(row["cash_balance"]) + float(eff["cash_balance_delta"]), 4)
        if "total_debt_delta" in eff:
            updates["total_debt"] = round(max(0.0, float(row["total_debt"]) + float(eff["total_debt_delta"])), 4)
        if "quarterly_rd_capex_delta" in eff:
            updates["quarterly_rd_capex"] = round(max(0.0, float(row["quarterly_rd_capex"]) + float(eff["quarterly_rd_capex_delta"])), 4)
        if "backlog_value_delta" in eff:
            updates["backlog_value"] = round(max(0.0, float(row["backlog_value"]) + float(eff["backlog_value_delta"])), 4)
        if "market_cap_mult" in eff:
            updates["market_cap"] = round(max(0.01, float(row["market_cap"]) * float(eff["market_cap_mult"])), 4)
        if "antitrust_pressure_delta" in eff:
            updates["antitrust_pressure"] = round(max(0.0, min(100.0, float(row["antitrust_pressure"]) + float(eff["antitrust_pressure_delta"]))), 2)
        if "is_systemically_important" in eff:
            updates["is_systemically_important"] = int(eff["is_systemically_important"])

        if updates:
            set_sql = ", ".join(f"{col} = :{col}" for col in updates)
            conn.execute(text(f"UPDATE sim_corporations SET {set_sql} WHERE corp_id = :cid"), {**updates, "cid": corp_id})
        return updates

    def _apply_ai_effects(self, conn: Connection, model_id: str, eff: dict[str, Any]) -> dict[str, Any]:
        row = dict(conn.execute(
            text("SELECT * FROM sim_foundation_models WHERE model_id = :mid"),
            {"mid": model_id},
        ).mappings().one())

        updates: dict[str, Any] = {}
        if "status" in eff:
            updates["status"] = eff["status"]
        if "deployment_strategy" in eff:
            updates["deployment_strategy"] = eff["deployment_strategy"]
        if "power_gw_secured_delta" in eff:
            updates["power_gw_secured"] = round(max(0.0, float(row["power_gw_secured"]) + float(eff["power_gw_secured_delta"])), 3)
        if "cyber_weight_security_delta" in eff:
            updates["cyber_weight_security"] = round(max(0.0, min(100.0, float(row["cyber_weight_security"]) + float(eff["cyber_weight_security_delta"]))), 2)
        if "alignment_safety_score_delta" in eff:
            updates["alignment_safety_score"] = round(max(0.0, min(100.0, float(row["alignment_safety_score"]) + float(eff["alignment_safety_score_delta"]))), 2)
        if "global_adoption_pct_delta" in eff:
            updates["global_adoption_pct"] = round(max(0.0, min(100.0, float(row["global_adoption_pct"]) + float(eff["global_adoption_pct_delta"]))), 2)

        if updates:
            set_sql = ", ".join(f"{col} = :{col}" for col in updates)
            conn.execute(text(f"UPDATE sim_foundation_models SET {set_sql} WHERE model_id = :mid"), {**updates, "mid": model_id})
        return updates

    def _apply_dynasty_effects(self, conn: Connection, dynasty_id: str, eff: dict[str, Any]) -> dict[str, Any]:
        row = dict(conn.execute(
            text("SELECT * FROM sim_dynasties WHERE dynasty_id = :did"),
            {"did": dynasty_id},
        ).mappings().one())

        updates: dict[str, Any] = {}
        if "family_office_aum_delta" in eff:
            updates["family_office_aum"] = round(max(0.0, float(row["family_office_aum"]) + float(eff["family_office_aum_delta"])), 4)
        if "succession_crisis_risk_delta" in eff:
            updates["succession_crisis_risk"] = round(max(0.0, min(100.0, float(row["succession_crisis_risk"]) + float(eff["succession_crisis_risk_delta"]))), 2)
        if "governance_vehicle" in eff:
            updates["governance_vehicle"] = eff["governance_vehicle"]

        pat = json.loads(row["patronage_network_json"] or "{}")
        pat_changed = False
        for key, field_name in [("patronage_business_delta", "business"), ("patronage_politics_delta", "politics")]:
            if key in eff:
                pat[field_name] = round(max(0.0, min(100.0, float(pat.get(field_name, 20.0)) + float(eff[key]))), 2)
                pat_changed = True
        if pat_changed:
            updates["patronage_network_json"] = json.dumps(pat, ensure_ascii=False)

        if updates:
            set_sql = ", ".join(f"{col} = :{col}" for col in updates)
            conn.execute(text(f"UPDATE sim_dynasties SET {set_sql} WHERE dynasty_id = :did"), {**updates, "did": dynasty_id})

        if "member_rivalry_delta" in eff:
            conn.execute(
                text("""
                    UPDATE sim_dynasty_members
                    SET rivalry_score = MAX(0.0, MIN(100.0, rivalry_score + :d))
                    WHERE dynasty_id = :did
                """),
                {"d": float(eff["member_rivalry_delta"]), "did": dynasty_id},
            )
        if "member_loyalty_delta" in eff:
            conn.execute(
                text("""
                    UPDATE sim_dynasty_members
                    SET loyalty = MAX(0.0, MIN(100.0, loyalty + :d))
                    WHERE dynasty_id = :did
                """),
                {"d": float(eff["member_loyalty_delta"]), "did": dynasty_id},
            )
        return updates

    def _apply_equity_effects(
        self, conn: Connection, world_id: str, holder_type: str, holder_id: str, corp_id: str, eff: dict[str, Any]
    ) -> dict[str, Any]:
        row = conn.execute(
            text("""
                SELECT equity_pct, voting_pct FROM sim_equity_holdings
                WHERE world_id = :wid AND holder_type = :ht AND holder_id = :hid AND target_corp_id = :tcid
            """),
            {"wid": world_id, "ht": holder_type, "hid": holder_id, "tcid": corp_id},
        ).mappings().first()
        if not row:
            return {}

        eq = round(max(0.0, min(100.0, float(row["equity_pct"]) + float(eff.get("equity_pct_delta", 0.0)))), 2)
        vt = round(max(0.0, min(100.0, float(row["voting_pct"]) + float(eff.get("voting_pct_delta", 0.0)))), 2)
        conn.execute(
            text("""
                UPDATE sim_equity_holdings SET equity_pct = :eq, voting_pct = :vt
                WHERE world_id = :wid AND holder_type = :ht AND holder_id = :hid AND target_corp_id = :tcid
            """),
            {"eq": eq, "vt": vt, "wid": world_id, "ht": holder_type, "hid": holder_id, "tcid": corp_id},
        )
        return {"equity_pct": eq, "voting_pct": vt}

    def _apply_bilateral_effects(
        self, conn: Connection, world_id: str, country_id: str, eff: dict[str, Any]
    ) -> dict[str, Any]:
        rel = conn.execute(
            text("""
                SELECT country_a, country_b, tension, intel_fog, backchannel_active
                FROM sim_bilateral_relations
                WHERE world_id = :wid AND (country_a = :cid OR country_b = :cid)
                ORDER BY tension DESC LIMIT 1
            """),
            {"wid": world_id, "cid": country_id},
        ).mappings().first()
        if not rel:
            return {}

        ten = round(max(0.0, min(100.0, float(rel["tension"]) + float(eff.get("tension_delta", 0.0)))), 2)
        fog = round(max(0.0, min(1.0, float(rel["intel_fog"]) + float(eff.get("intel_fog_delta", 0.0)))), 3)
        bc = int(eff.get("backchannel_active", rel["backchannel_active"]))
        conn.execute(
            text("""
                UPDATE sim_bilateral_relations
                SET tension = :ten, intel_fog = :fog, backchannel_active = :bc
                WHERE world_id = :wid AND country_a = :ca AND country_b = :cb
            """),
            {"ten": ten, "fog": fog, "bc": bc, "wid": world_id, "ca": rel["country_a"], "cb": rel["country_b"]},
        )
        return {"pair": f"{rel['country_a']}-{rel['country_b']}", "tension": ten, "intel_fog": fog, "backchannel_active": bc}

    def _apply_progression_effects(
        self, conn: Connection, world_id: str, subject_type: str, subject_id: str, eff: dict[str, Any]
    ) -> dict[str, Any]:
        row = conn.execute(
            text("""
                SELECT xp, renown, tier FROM sim_progression
                WHERE world_id = :wid AND subject_type = :st AND subject_id = :sid
            """),
            {"wid": world_id, "st": subject_type, "sid": subject_id},
        ).mappings().first()
        if not row:
            return {}

        new_xp = round(max(0.0, float(row["xp"]) + float(eff.get("xp", 0.0))), 1)
        new_renown = round(max(0.0, float(row["renown"]) + float(eff.get("renown", 0.0))), 1)
        conn.execute(
            text("""
                UPDATE sim_progression SET xp = :xp, renown = :rn
                WHERE world_id = :wid AND subject_type = :st AND subject_id = :sid
            """),
            {"xp": new_xp, "rn": new_renown, "wid": world_id, "st": subject_type, "sid": subject_id},
        )
        return {"xp": new_xp, "renown": new_renown, "tier": int(row["tier"])}


# =============================================================================
# 4. FastAPI 라우터 & WebSocket 브로드캐스트 연동
# =============================================================================

def get_dilemma_service() -> DilemmaResolverService:
    return DilemmaResolverService(tick_orchestrator.db_engine)


dilemma_router = APIRouter(prefix="/api/worlds/{world_id}/dilemmas", tags=["Dilemma Events & Resolution"])


@dilemma_router.get("/catalog")
def get_dilemma_catalog(
    category: str | None = Query(None, description="DYNASTY | CORPORATE | AI_SAFETY | MACRO | INTEL"),
    svc: DilemmaResolverService = Depends(get_dilemma_service),
) -> dict[str, Any]:
    items = list(svc.catalog.values())
    if category:
        items = [d for d in items if d["category"] == category]
    return {"count": len(items), "dilemmas": items}


@dilemma_router.get("/pending")
def get_pending_dilemmas(
    world_id: str,
    player_id: str = Query(..., description="조회할 플레이어 ID"),
    svc: DilemmaResolverService = Depends(get_dilemma_service),
) -> dict[str, Any]:
    items = svc.list_pending_dilemmas(world_id, player_id)
    return {"world_id": world_id, "player_id": player_id, "pending": items}


@dilemma_router.post("/spawn", status_code=201)
async def spawn_dilemma_and_push(
    world_id: str,
    req: SpawnDilemmaRequest,
    svc: DilemmaResolverService = Depends(get_dilemma_service),
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> dict[str, Any]:
    """딜레마 카드를 DB에 적재하고 대상 플레이어 WebSocket에만 비공개 푸시(DILEMMA_CARD)."""
    spawned = await run_in_threadpool(svc.spawn_dilemma, world_id, req)
    await manager.send_to_player(
        world_id,
        req.target_player_id,
        "DILEMMA_CARD",
        {
            "instance_id": spawned["instance_id"],
            "event_code": spawned["event_code"],
            "category": spawned["category"],
            "triggered_at_date": spawned["triggered_at_date"],
            "options": spawned["card"],
        },
    )
    return spawned


@dilemma_router.post("/{instance_id}/resolve", response_model=DilemmaResolutionResponse)
async def resolve_dilemma_and_broadcast(
    world_id: str,
    instance_id: str,
    req: ResolveDilemmaRequest,
    svc: DilemmaResolverService = Depends(get_dilemma_service),
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> DilemmaResolutionResponse:
    """
    딜레마 선택지 실행 후:
    1) 요청 플레이어에게 비공개 DILEMMA_RESOLVED 전송
    2) public_impact 카드면 월드 전체에 WORLD_UPDATE 브로드캐스트
    3) 외교 긴장이 급등한 선택이면 CRISIS_ALERT 추가 발령
    """
    result, public_impact, crisis_escalated = await run_in_threadpool(
        svc.resolve_dilemma, world_id, instance_id, req
    )

    # 1) 플레이어 본인에게 상세 반영 결과 전송
    await manager.send_to_player(
        world_id,
        req.player_id,
        "DILEMMA_RESOLVED",
        result.model_dump(),
    )

    # 2) 거시·외교·시장 파급이 있는 이벤트는 월드 전체에 연대기 헤드라인 브로드캐스트
    if public_impact:
        await manager.broadcast_world(
            world_id,
            "WORLD_UPDATE",
            {
                "source": "DILEMMA_RESOLUTION",
                "game_date": result.resolved_at_date,
                "category": result.category,
                "headline": result.chronicle_headline,
                "trait_granted": result.trait_granted,
            },
        )

    # 3) 보복 사이버전·관세 보복 등 긴장 급등 선택 시 위기 경보 발령
    if crisis_escalated:
        await manager.broadcast_world(
            world_id,
            "CRISIS_ALERT",
            {
                "game_date": result.resolved_at_date,
                "severity": "ORANGE",
                "headline": result.chronicle_headline,
                "bilateral": result.applied_changes.get("bilateral"),
            },
        )

    return result
