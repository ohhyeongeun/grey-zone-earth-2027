from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import Engine, text
from starlette.concurrency import run_in_threadpool

import tick_orchestrator
from tick_orchestrator import (
    IntelFusionResponse,
    QuarterTickSummary,
    TickRequest,
    WorldTickOrchestrator,
    get_orchestrator,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(eq=False)
class ConnectionSession:
    websocket: WebSocket
    world_id: str
    player_id: str
    account_handle: str
    role_type: str
    connected_at: str = field(default_factory=utc_now_iso)


class WorldConnectionManager:
    def __init__(self, send_timeout_sec: float = 5.0) -> None:
        self._rooms: Dict[str, Dict[str, Set[ConnectionSession]]] = {}
        self._seq: Dict[str, int] = {}
        self._lock = asyncio.Lock()
        self._send_timeout_sec = send_timeout_sec

    async def register(self, session: ConnectionSession) -> List[Dict[str, str]]:
        async with self._lock:
            room = self._rooms.setdefault(session.world_id, {})
            room.setdefault(session.player_id, set()).add(session)
            return self._snapshot_online_players_locked(session.world_id)

    async def unregister(self, session: ConnectionSession) -> List[Dict[str, str]]:
        async with self._lock:
            room = self._rooms.get(session.world_id)
            if not room:
                return []
            sessions = room.get(session.player_id)
            if sessions:
                sessions.discard(session)
                if not sessions:
                    del room[session.player_id]
            if not room:
                del self._rooms[session.world_id]
                return []
            return self._snapshot_online_players_locked(session.world_id)

    def _snapshot_online_players_locked(self, world_id: str) -> List[Dict[str, str]]:
        room = self._rooms.get(world_id, {})
        online: List[Dict[str, str]] = []
        for pid, sessions in room.items():
            if not sessions:
                continue
            sample = next(iter(sessions))
            online.append({
                "player_id": pid,
                "account_handle": sample.account_handle,
                "role_type": sample.role_type,
            })
        return online

    async def _next_seq(self, world_id: str) -> int:
        async with self._lock:
            nxt = self._seq.get(world_id, 0) + 1
            self._seq[world_id] = nxt
            return nxt

    async def _make_envelope(self, world_id: str, event_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "type": event_type,
            "world_id": world_id,
            "seq": await self._next_seq(world_id),
            "timestamp": utc_now_iso(),
            "payload": payload,
        }

    async def _safe_send(self, session: ConnectionSession, envelope: Dict[str, Any]) -> bool:
        try:
            await asyncio.wait_for(
                session.websocket.send_json(envelope),
                timeout=self._send_timeout_sec,
            )
            return True
        except Exception:
            return False

    async def broadcast_world(
        self, world_id: str, event_type: str, payload: Dict[str, Any]
    ) -> int:
        async with self._lock:
            room = self._rooms.get(world_id)
            if not room:
                return 0
            targets = [s for sessions in room.values() for s in sessions]

        envelope = await self._make_envelope(world_id, event_type, payload)
        results = await asyncio.gather(
            *(self._safe_send(s, envelope) for s in targets),
            return_exceptions=False,
        )

        delivered = 0
        for session, ok in zip(targets, results):
            if ok:
                delivered += 1
            else:
                await self.unregister(session)
        return delivered

    async def send_to_player(
        self, world_id: str, player_id: str, event_type: str, payload: Dict[str, Any]
    ) -> int:
        async with self._lock:
            sessions = list(self._rooms.get(world_id, {}).get(player_id, ()))

        if not sessions:
            return 0

        envelope = await self._make_envelope(world_id, event_type, payload)
        results = await asyncio.gather(
            *(self._safe_send(s, envelope) for s in sessions),
            return_exceptions=False,
        )

        delivered = 0
        for session, ok in zip(sessions, results):
            if ok:
                delivered += 1
            else:
                await self.unregister(session)
        return delivered

    async def broadcast_tick_outcome(
        self, engine: Engine, summary: QuarterTickSummary
    ) -> Dict[str, int]:
        wid = summary.world_id
        tick_delivered = await self.broadcast_world(wid, "TICK_COMPLETED", summary.model_dump())

        crisis_alerts_sent = 0
        crisis_headlines = [h for h in summary.headlines if h.event_type == "CRISIS"]
        if summary.contagion_alerts or crisis_headlines:
            severity = "RED" if (
                any(v >= 0.03 for v in summary.contagion_alerts.values())
                or any(h.impact.get("miscalculation") for h in crisis_headlines)
            ) else "ORANGE"

            crisis_alerts_sent = await self.broadcast_world(
                wid,
                "CRISIS_ALERT",
                {
                    "game_date": summary.current_date,
                    "severity": severity,
                    "contagion_alerts": summary.contagion_alerts,
                    "crisis_events": [h.model_dump() for h in crisis_headlines],
                },
            )

        dilemmas_delivered = 0
        if summary.dilemmas_created > 0:
            new_dilemmas = await run_in_threadpool(
                _fetch_dilemmas_for_date, engine, wid, summary.current_date
            )
            for dil in new_dilemmas:
                sent = await self.send_to_player(
                    wid,
                    dil["target_player_id"],
                    "DILEMMA_CARD",
                    {
                        "instance_id": dil["instance_id"],
                        "event_code": dil["event_code"],
                        "category": dil["category"],
                        "triggered_at_date": dil["triggered_at_date"],
                        "options": json.loads(dil["options_json"]),
                    },
                )
                dilemmas_delivered += sent

        return {
            "tick_delivered": tick_delivered,
            "crisis_alerts_sent": crisis_alerts_sent,
            "dilemmas_delivered": dilemmas_delivered,
        }


def _verify_player_in_world(
    engine: Engine, world_id: str, player_id: str
) -> Optional[Dict[str, Any]]:
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT p.player_id, p.account_handle, p.role_type, p.controlled_id
                FROM sim_players p
                JOIN sim_worlds w ON w.world_id = p.world_id
                WHERE p.world_id = :wid AND p.player_id = :pid
            """),
            {"wid": world_id, "pid": player_id},
        ).mappings().first()
        return dict(row) if row else None


def _fetch_dilemmas_for_date(
    engine: Engine, world_id: str, triggered_date: str
) -> List[Dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT instance_id, target_player_id, event_code, category,
                       options_json, triggered_at_date
                FROM sim_dilemma_instances
                WHERE world_id = :wid
                  AND status = 'PENDING'
                  AND triggered_at_date = :tdate
            """),
            {"wid": world_id, "tdate": triggered_date},
        ).mappings().all()
        return [dict(r) for r in rows]


def _build_reconnect_sync_payload(
    engine: Engine, world_id: str, player_id: str
) -> Dict[str, Any]:
    with engine.connect() as conn:
        world = conn.execute(
            text("""
                SELECT world_id, world_name, current_date, tick_count,
                       global_order_type, arctic_nsr_months, difficulty
                FROM sim_worlds
                WHERE world_id = :wid
            """),
            {"wid": world_id},
        ).mappings().one()

        pending_dilemmas = conn.execute(
            text("""
                SELECT instance_id, event_code, category, options_json, triggered_at_date
                FROM sim_dilemma_instances
                WHERE world_id = :wid AND target_player_id = :pid AND status = 'PENDING'
                ORDER BY triggered_at_date DESC
            """),
            {"wid": world_id, "pid": player_id},
        ).mappings().all()

        chronicles = conn.execute(
            text("""
                SELECT chronicle_id, game_date, event_type, headline, impact_summary_json
                FROM sim_chronicle_events
                WHERE world_id = :wid
                ORDER BY game_date DESC, rowid DESC
                LIMIT 10
            """),
            {"wid": world_id},
        ).mappings().all()

    return {
        "world": dict(world),
        "pending_dilemmas": [
            {
                "instance_id": d["instance_id"],
                "event_code": d["event_code"],
                "category": d["category"],
                "triggered_at_date": d["triggered_at_date"],
                "options": json.loads(d["options_json"]),
            }
            for d in pending_dilemmas
        ],
        "recent_chronicles": [
            {
                "chronicle_id": c["chronicle_id"],
                "game_date": c["game_date"],
                "event_type": c["event_type"],
                "headline": c["headline"],
                "impact": json.loads(c["impact_summary_json"]),
            }
            for c in chronicles
        ],
    }


ws_manager = WorldConnectionManager()


def get_ws_manager() -> WorldConnectionManager:
    return ws_manager


ws_router = APIRouter(tags=["Realtime WebSocket Sync"])


@ws_router.websocket("/ws/worlds/{world_id}")
async def world_websocket_endpoint(
    websocket: WebSocket,
    world_id: str,
    player_id: str = Query(...),
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> None:
    engine = tick_orchestrator.db_engine
    player = await run_in_threadpool(_verify_player_in_world, engine, world_id, player_id)
    if not player:
        await websocket.close(code=4404, reason="World or player not found")
        return

    await websocket.accept()
    session = ConnectionSession(
        websocket=websocket,
        world_id=world_id,
        player_id=player["player_id"],
        account_handle=player["account_handle"],
        role_type=player["role_type"],
    )
    online_players = await manager.register(session)

    try:
        sync_payload = await run_in_threadpool(
            _build_reconnect_sync_payload, engine, world_id, player_id
        )
        sync_payload["online_players"] = online_players
        await manager.send_to_player(world_id, player_id, "WORLD_SYNC", sync_payload)

        await manager.broadcast_world(
            world_id,
            "PRESENCE",
            {
                "action": "PLAYER_JOINED",
                "player_id": session.player_id,
                "account_handle": session.account_handle,
                "online_players": online_players,
            },
        )

        while True:
            raw_text = await websocket.receive_text()
            if len(raw_text) > 4096:
                await manager.send_to_player(world_id, player_id, "ERROR", {"detail": "Payload too large"})
                continue

            try:
                msg = json.loads(raw_text)
            except json.JSONDecodeError:
                await manager.send_to_player(world_id, player_id, "ERROR", {"detail": "Invalid JSON"})
                continue

            msg_type = msg.get("type")
            if msg_type == "PING":
                await manager.send_to_player(world_id, player_id, "PONG", {"client_ts": msg.get("ts")})
            elif msg_type == "REQUEST_SYNC":
                refreshed = await run_in_threadpool(_build_reconnect_sync_payload, engine, world_id, player_id)
                await manager.send_to_player(world_id, player_id, "WORLD_SYNC", refreshed)
            elif msg_type == "WORLD_CHAT":
                body = str(msg.get("message", "")).strip()[:500]
                if body:
                    await manager.broadcast_world(
                        world_id,
                        "WORLD_CHAT",
                        {
                            "sender_player_id": session.player_id,
                            "sender_handle": session.account_handle,
                            "role_type": session.role_type,
                            "message": body,
                        },
                    )
            else:
                await manager.send_to_player(
                    world_id, player_id, "ERROR", {"detail": f"Unsupported message type: {msg_type}"}
                )

    except WebSocketDisconnect:
        pass
    finally:
        remaining = await manager.unregister(session)
        if remaining:
            await manager.broadcast_world(
                world_id,
                "PRESENCE",
                {
                    "action": "PLAYER_LEFT",
                    "player_id": session.player_id,
                    "account_handle": session.account_handle,
                    "online_players": remaining,
                },
            )


@ws_router.post("/api/worlds/{world_id}/tick/quarter-sync", response_model=List[QuarterTickSummary])
async def run_quarterly_tick_and_broadcast(
    world_id: str,
    req: TickRequest,
    orch: WorldTickOrchestrator = Depends(get_orchestrator),
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> List[QuarterTickSummary]:
    summaries: List[QuarterTickSummary] = []
    for _ in range(req.quarters):
        summary = await run_in_threadpool(orch.advance_quarter, world_id)
        await manager.broadcast_tick_outcome(orch.engine, summary)
        summaries.append(summary)
    return summaries


@ws_router.post("/api/worlds/{world_id}/intel/{case_id}/fuse-sync", response_model=IntelFusionResponse)
async def fuse_intel_and_notify(
    world_id: str,
    case_id: str,
    player_id: str = Query(...),
    orch: WorldTickOrchestrator = Depends(get_orchestrator),
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> IntelFusionResponse:
    result = await run_in_threadpool(orch.fuse_case_intelligence, world_id, case_id)
    await manager.send_to_player(world_id, player_id, "INTEL_FUSED", result.model_dump())
    return result
