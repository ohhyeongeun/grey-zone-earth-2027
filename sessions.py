"""Same-origin, per-player session cookies for a single trusted game server."""
import hashlib
import hmac
import os
import secrets

from fastapi import HTTPException, Response
from sqlalchemy import Engine, event, text
from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection, Request

import tick_orchestrator

_KEY = os.environ.get("GREY_ZONE_SESSION_KEY",secrets.token_hex(32)).encode()

@event.listens_for(Engine,"connect")
def enforce_sqlite_fk(connection,record):
    import sqlite3
    if isinstance(connection,sqlite3.Connection):
        connection.execute("PRAGMA foreign_keys=ON")

def signature(world,player):
    return hmac.new(_KEY,f"{world}/{player}".encode(),hashlib.sha256).hexdigest()

def issue(response:Response, briefing):
    pid=briefing.player_id
    response.set_cookie("gz_"+pid,signature(briefing.world_id,pid),httponly=True,samesite="strict",
                        secure=os.getenv("GREY_ZONE_HTTPS")=="1")
    return briefing

def identities(world):
    with tick_orchestrator.db_engine.connect() as conn:
        return conn.execute(text("""SELECT player_id,controlled_id,role_type FROM sim_players
        WHERE world_id=:w ORDER BY rowid"""),{"w":world}).all()

async def authorize(conn:HTTPConnection):
    world=conn.path_params.get("world_id")
    if not world or conn.scope["endpoint"].__name__=="join_world":
        return
    players=await run_in_threadpool(identities,world)
    owned=[p for p in players if hmac.compare_digest(conn.cookies.get("gz_"+p.player_id,"").encode(),signature(world,p.player_id).encode())]
    if not owned:
        raise HTTPException(403,"SESSION_REQUIRED")
    body={}
    if isinstance(conn,Request) and conn.method=="POST" and await conn.body():
        try:
            body=await conn.json()
        except (ValueError,UnicodeError):
            raise HTTPException(422,"Invalid JSON") from None
        if not isinstance(body,dict):
            raise HTTPException(422,"Expected object")
    for source in (conn.path_params,conn.query_params,body):
        for key in ("player_id","target_player_id","voter_player_id"):
            if key in source and not any(p.player_id==source[key] for p in owned):
                raise HTTPException(403,"PLAYER_MISMATCH")
        if "character_id" in source and not any(p.controlled_id==source["character_id"] for p in owned):
            raise HTTPException(403,"CHARACTER_MISMATCH")
    if (conn.scope["endpoint"].__name__ in {"finalize_election_api","annex_province_endpoint","occupy_province_endpoint"} or "/tick/" in conn.url.path) and players[0] not in owned:
        raise HTTPException(403,"HOST_ONLY")
    if "attacker_country_id" in body and not any(p.role_type=="NATION" and p.controlled_id==body["attacker_country_id"] for p in owned):
        raise HTTPException(403,"NATION_REQUIRED")
