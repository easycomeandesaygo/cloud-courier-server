#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
《云海信使》7.0 正式上架版 — 零第三方依赖在线联机、云存档与微信/QQ登录后端服务
Single-port HTTP/1.1 REST API + RFC-6455 WebSocket Server (Python 3 stdlib: asyncio + sqlite3)
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import random
import secrets
import sqlite3
import struct
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CFG_PATH = HERE / "config.json"
CFG = {
    "host": "0.0.0.0",
    "port": 41680,
    "public_base_url": "http://127.0.0.1:41680",
    "db_path": "cloud_courier.db",
    "sandbox_oauth": True,
    "wx_appid": "",
    "wx_secret": "",
    "qq_appid": "",
    "qq_appkey": "",
    "jwt_secret": "cloud-courier-7-secret",
}
if CFG_PATH.exists():
    try:
        CFG.update(json.loads(CFG_PATH.read_text(encoding="utf-8")))
    except Exception as exc:
        print("[WARN] Failed reading config.json:", exc)

DB_FILE = Path(CFG["db_path"])
if not DB_FILE.is_absolute():
    DB_FILE = HERE / DB_FILE
DB_FILE.parent.mkdir(parents=True, exist_ok=True)

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def init_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            uid TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            openid TEXT UNIQUE NOT NULL,
            pwd_hash TEXT DEFAULT '',
            nickname TEXT NOT NULL,
            level INTEGER DEFAULT 1,
            xp INTEGER DEFAULT 0,
            rank_rp INTEGER DEFAULT 1000,
            wins INTEGER DEFAULT 0,
            matches INTEGER DEFAULT 0,
            pet_lv INTEGER DEFAULT 1,
            pet_stage INTEGER DEFAULT 0,
            bond_xp INTEGER DEFAULT 0,
            partner_uid TEXT DEFAULT '',
            save_json TEXT DEFAULT '',
            updated_at INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            uid TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS gifts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_uid TEXT NOT NULL,
            from_name TEXT NOT NULL,
            to_uid TEXT NOT NULL,
            berries INTEGER DEFAULT 2,
            xp_bonus INTEGER DEFAULT 20,
            claimed INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS clash_bases (
            uid TEXT PRIMARY KEY,
            nickname TEXT NOT NULL,
            provider TEXT DEFAULT 'guest',
            hall_lv INTEGER DEFAULT 1,
            trophies INTEGER DEFAULT 200,
            pet_stage INTEGER DEFAULT 0,
            layout_json TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS clash_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            attacker_uid TEXT NOT NULL,
            attacker_name TEXT NOT NULL,
            attacker_layout TEXT DEFAULT '',
            defender_uid TEXT NOT NULL,
            defender_name TEXT NOT NULL,
            stars INTEGER DEFAULT 0,
            pct INTEGER DEFAULT 0,
            gold INTEGER DEFAULT 0,
            elx INTEGER DEFAULT 0,
            cup_delta INTEGER DEFAULT 0,
            is_revenge INTEGER DEFAULT 0,
            revenged INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        );
    """)
    # Seed 5 Academy Benchmark Pilots so Leaderboard & 3D Clash Cloud Matchmaking have rich initial citadels
    seeds = [
        ("NPC801", "official", "npc_1", "苍穹领航·陆离", 28, 2750, 1680, 42, 50, 25, 4, 2640),
        ("NPC802", "official", "npc_2", "星柠教官", 24, 2340, 1520, 34, 41, 20, 3, 2160),
        ("NPC803", "official", "npc_3", "极光信使·苏沐", 19, 1840, 1390, 25, 33, 16, 3, 1580),
        ("NPC804", "official", "npc_4", "琥珀机长·林澈", 14, 1320, 1240, 17, 24, 12, 2, 1080),
        ("NPC805", "official", "npc_5", "晴风学伴·安可", 9, 860, 1120, 10, 16, 7, 1, 620),
    ]
    now = int(time.time())
    for uid, prov, oid, nick, lv, xp, rp, w, m, plv, pst, bxp in seeds:
        conn.execute(
            """INSERT OR IGNORE INTO users
               (uid, provider, openid, nickname, level, xp, rank_rp, wins, matches, pet_lv, pet_stage, bond_xp, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (uid, prov, oid, nick, lv, xp, rp, w, m, plv, pst, bxp, now),
        )
    npc_bases = [
        ("NPC805", "晴风学伴·安可", "official", 2, 260, 1, [
            ["hall",2,4,4],["vault",2,4,3],["mine",2,2,4],["elixir",2,6,4],["barracks",2,4,6],["lab",1,5,6],
            ["cannon",2,3,5],["archer",2,5,3],["tesla",1,5,5],["wall",2,3,3],["wall",2,6,3],["wall",2,3,6],["wall",2,6,6]
        ]),
        ("NPC804", "琥珀机长·林澈", "official", 3, 480, 2, [
            ["hall",3,4,4],["vault",3,4,2],["mine",3,2,4],["mine",2,7,4],["elixir",3,6,4],["barracks",3,4,6],["lab",2,2,6],
            ["cannon",3,3,5],["cannon",2,5,4],["archer",3,5,3],["tesla",2,5,5],["mortar",2,3,4],
            ["wall",3,3,3],["wall",3,4,3],["wall",3,5,2],["wall",3,2,5],["wall",3,6,5],["wall",3,3,6]
        ]),
        ("NPC803", "极光信使·苏沐", "official", 4, 760, 3, [
            ["hall",4,4,4],["vault",4,4,3],["mine",4,2,4],["mine",3,7,4],["elixir",4,4,6],["elixir",3,6,2],["barracks",4,6,6],["lab",3,2,6],
            ["cannon",4,3,5],["cannon",3,5,4],["archer",4,5,3],["archer",3,2,3],["tesla",3,5,5],["mortar",3,3,4],
            ["wall",3,2,2],["wall",3,3,2],["wall",3,5,2],["wall",3,6,3],["wall",3,2,5],["wall",3,3,6],["wall",3,5,6],["wall",3,6,5]
        ]),
        ("NPC802", "星柠教官", "official", 5, 1080, 3, [
            ["hall",5,4,4],["vault",5,4,3],["mine",5,2,4],["mine",4,7,4],["elixir",5,4,6],["elixir",4,6,2],["barracks",5,6,6],["lab",4,2,6],
            ["cannon",5,3,5],["cannon",4,6,4],["archer",5,5,3],["archer",4,2,3],["tesla",4,5,5],["tesla",4,3,3],["mortar",4,3,4],["mortar",3,5,4],
            ["wall",4,2,2],["wall",4,3,2],["wall",4,4,2],["wall",4,5,2],["wall",4,6,3],["wall",4,2,5],["wall",4,3,6],["wall",4,5,6],["wall",4,6,5]
        ]),
        ("NPC801", "苍穹领航·陆离", "official", 6, 1460, 4, [
            ["hall",6,4,4],["vault",6,4,3],["mine",6,1,4],["mine",5,7,4],["elixir",6,4,7],["elixir",5,4,1],["barracks",6,6,6],["lab",5,2,6],
            ["cannon",6,3,5],["cannon",5,6,4],["archer",6,5,3],["archer",5,2,3],["tesla",5,5,5],["tesla",5,3,3],["mortar",5,3,4],["mortar",5,5,4],
            ["wall",5,2,2],["wall",5,3,2],["wall",5,4,2],["wall",5,5,2],["wall",5,6,2],["wall",5,2,5],["wall",5,3,6],["wall",5,4,6],["wall",5,5,6],["wall",5,6,5]
        ]),
    ]
    for uid, nick, prov, hlv, cups, pst, lay in npc_bases:
        conn.execute(
            """INSERT OR IGNORE INTO clash_bases (uid, nickname, provider, hall_lv, trophies, pet_stage, layout_json, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (uid, nick, prov, hlv, cups, pst, json.dumps(lay, ensure_ascii=False), now),
        )
    conn.commit()
    return conn


DB = init_db()


def gen_uid() -> str:
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    for _ in range(50):
        cand = "".join(secrets.choice(alphabet) for _ in range(6))
        row = DB.execute("SELECT 1 FROM users WHERE uid=?", (cand,)).fetchone()
        if not row:
            return cand
    return secrets.token_hex(3).upper()


def hash_pwd(pwd: str, salt: str = "") -> str:
    if not salt:
        salt = secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", pwd.encode("utf-8"), salt.encode("utf-8"), 60000)
    return f"{salt}${dk.hex()}"


def verify_pwd(pwd: str, stored: str) -> bool:
    if "$" not in stored:
        return False
    salt, _ = stored.split("$", 1)
    return hmac.compare_digest(hash_pwd(pwd, salt), stored)


def issue_session(uid: str) -> str:
    tok = "cc7_" + secrets.token_urlsafe(24)
    DB.execute("INSERT INTO sessions (token, uid, created_at) VALUES (?, ?, ?)", (tok, uid, int(time.time())))
    DB.commit()
    return tok


def user_by_token(tok: str):
    if not tok:
        return None
    row = DB.execute(
        "SELECT u.* FROM sessions s JOIN users u ON s.uid = u.uid WHERE s.token = ?",
        (tok,),
    ).fetchone()
    return dict(row) if row else None


def public_profile(u: dict) -> dict:
    partner = None
    if u.get("partner_uid"):
        pr = DB.execute("SELECT uid, nickname, level, xp, pet_lv, pet_stage, bond_xp FROM users WHERE uid=?", (u["partner_uid"],)).fetchone()
        if pr:
            partner = {
                "uid": pr["uid"],
                "name": pr["nickname"],
                "lv": pr["level"],
                "xp": pr["xp"],
                "petLv": pr["pet_lv"],
                "petStage": pr["pet_stage"],
                "bondXp": pr["bond_xp"],
            }
    return {
        "uid": u["uid"],
        "provider": u["provider"],
        "nickname": u["nickname"],
        "level": u["level"],
        "xp": u["xp"],
        "rankRp": u["rank_rp"],
        "wins": u["wins"],
        "matches": u["matches"],
        "petLv": u["pet_lv"],
        "petStage": u["pet_stage"],
        "bondXp": u["bond_xp"],
        "partnerUid": u["partner_uid"],
        "partner": partner,
        "hasSave": bool(u.get("save_json")),
    }


def upsert_oauth_user(provider: str, openid: str, nickname: str, bind_token: str = "") -> tuple[dict, str]:
    now = int(time.time())
    existing = DB.execute("SELECT * FROM users WHERE openid=?", (openid,)).fetchone()
    if existing:
        u = dict(existing)
        if nickname and u["nickname"].startswith(("微信信使", "QQ信使", "游客")):
            DB.execute("UPDATE users SET nickname=?, updated_at=? WHERE uid=?", (nickname[:14], now, u["uid"]))
            DB.commit()
            u["nickname"] = nickname[:14]
        return u, issue_session(u["uid"])

    # If binding an existing logged-in guest/pass account
    bound_user = user_by_token(bind_token) if bind_token else None
    if bound_user and bound_user["provider"] in ("guest", "pass"):
        DB.execute(
            "UPDATE users SET provider=?, openid=?, nickname=?, updated_at=? WHERE uid=?",
            (provider, openid, (nickname or bound_user["nickname"])[:14], now, bound_user["uid"]),
        )
        DB.commit()
        updated = dict(DB.execute("SELECT * FROM users WHERE uid=?", (bound_user["uid"],)).fetchone())
        return updated, issue_session(updated["uid"])

    uid = gen_uid()
    clean_nick = (nickname or ("微信信使" if provider == "wechat" else "QQ信使") + uid[:3])[:14]
    DB.execute(
        """INSERT INTO users (uid, provider, openid, nickname, updated_at)
           VALUES (?, ?, ?, ?, ?)""",
        (uid, provider, openid, clean_nick, now),
    )
    DB.commit()
    created = dict(DB.execute("SELECT * FROM users WHERE uid=?", (uid,)).fetchone())
    return created, issue_session(uid)


def sanitize_clash_layout(raw_blds) -> tuple[list, int]:
    allowed = {"hall", "mine", "elixir", "vault", "barracks", "lab", "cannon", "archer", "tesla", "mortar", "wall"}
    out = []
    used = set()
    hall_lv = 1
    if not isinstance(raw_blds, list):
        return out, hall_lv
    for item in raw_blds[:48]:
        if isinstance(item, dict):
            btype = str(item.get("type", "wall"))
            lv = int(item.get("lv", 1))
            gx = int(item.get("gx", 0))
            gz = int(item.get("gz", 0))
        elif isinstance(item, (list, tuple)) and len(item) >= 4:
            btype, lv, gx, gz = str(item[0]), int(item[1]), int(item[2]), int(item[3])
        else:
            continue
        if btype not in allowed:
            btype = "wall"
        lv = max(1, min(10, lv))
        gx = max(0, min(9, gx))
        gz = max(0, min(9, gz))
        if (gx, gz) in used:
            continue
        used.add((gx, gz))
        if btype == "hall":
            hall_lv = lv
        out.append([btype, lv, gx, gz])
    return out, hall_lv


def upsert_user_clash_base(u: dict, clash_obj: dict, pet_stage: int = 0):
    if not isinstance(clash_obj, dict):
        return
    clean_lay, hall_lv = sanitize_clash_layout(clash_obj.get("buildings", []))
    if len(clean_lay) < 3:
        return
    cups = max(0, min(99999, int(clash_obj.get("trophies", 200))))
    DB.execute(
        """INSERT INTO clash_bases (uid, nickname, provider, hall_lv, trophies, pet_stage, layout_json, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(uid) DO UPDATE SET
             nickname=excluded.nickname,
             provider=excluded.provider,
             hall_lv=excluded.hall_lv,
             trophies=excluded.trophies,
             pet_stage=excluded.pet_stage,
             layout_json=excluded.layout_json,
             updated_at=excluded.updated_at""",
        (u["uid"], u["nickname"], u["provider"], hall_lv, cups, pet_stage, json.dumps(clean_lay, ensure_ascii=False), int(time.time())),
    )

def http_get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=8) as resp:
        raw = resp.read().decode("utf-8", errors="replace").strip()
        if raw.startswith("callback("):
            raw = raw[9:].rstrip("); \r\n")
        return json.loads(raw)


# ============================================================================
# Real-Time Online Matchmaking & 6-Digit Cross-Network Room State
# ============================================================================
WS_CLIENTS = set()        # Active ClientConn instances
MATCH_QUEUE = []          # Waiting ClientConn instances
ONLINE_ROOMS = {}         # code (6 digits) -> OnlineRoom
OAUTH_STATES = {}         # state -> (provider, created_at)


class OnlineRoom:
    def __init__(self, code: str, host_conn, auto_matched: bool = False, mode: int = 5):
        self.code = code
        self.host = host_conn
        self.guest = None
        self.auto_matched = auto_matched
        self.mode = mode
        self.created_at = time.time()

    def other(self, conn):
        return self.guest if conn is self.host else self.host


class ClientConn:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, user: dict):
        self.reader = reader
        self.writer = writer
        self.user = user
        self.uid = user["uid"]
        self.room: OnlineRoom | None = None
        self.queue_pref = None
        self.closed = False

    async def send_ws(self, payload: dict):
        if self.closed:
            return
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        n = len(data)
        header = bytearray([0x81])
        if n < 126:
            header.append(n)
        elif n < 65536:
            header.append(126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", n))
        try:
            self.writer.write(bytes(header) + data)
            await self.writer.drain()
        except Exception:
            await self.cleanup()

    async def send_pong(self, body: bytes = b""):
        if self.closed:
            return
        try:
            self.writer.write(bytes([0x8A, len(body) & 0x7F]) + body[:125])
            await self.writer.drain()
        except Exception:
            await self.cleanup()

    async def leave_room(self, notify_peer: bool = True):
        if self in MATCH_QUEUE:
            MATCH_QUEUE.remove(self)
        self.queue_pref = None
        r = self.room
        self.room = None
        if not r:
            return
        ONLINE_ROOMS.pop(r.code, None)
        peer = r.other(self)
        if peer and peer.room is r:
            peer.room = None
            if notify_peer:
                await peer.send_ws({"type": "closed", "reason": "对方已离开在线房间"})

    async def cleanup(self):
        if self.closed:
            return
        self.closed = True
        WS_CLIENTS.discard(self)
        await self.leave_room(notify_peer=True)
        try:
            self.writer.close()
        except Exception:
            pass


def gen_room_code() -> str:
    for _ in range(50):
        code = f"{random.randint(100000, 999999)}"
        if code not in ONLINE_ROOMS:
            return code
    return f"{int(time.time()) % 900000 + 100000}"


async def notify_user_online(uid: str, payload: dict):
    for c in list(WS_CLIENTS):
        if c.uid == uid and not c.closed:
            await c.send_ws(payload)


async def handle_ws_message(conn: ClientConn, msg: dict):
    op = msg.get("op")
    if op == "ping":
        await conn.send_ws({"type": "pong", "online": len(WS_CLIENTS)})
        return

    if op == "room_create":
        await conn.leave_room()
        mode = int(msg.get("mode", 5))
        code = gen_room_code()
        room = OnlineRoom(code, conn, auto_matched=False, mode=mode)
        ONLINE_ROOMS[code] = room
        conn.room = room
        await conn.send_ws({"type": "host", "ip": "云端跨网房", "code": code, "onlineCount": len(WS_CLIENTS)})
        return

    if op == "room_join":
        code = str(msg.get("code", "")).strip()
        room = ONLINE_ROOMS.get(code)
        if not room or room.guest is not None or room.host.closed:
            await conn.send_ws({"type": "error", "reason": "6 位在线房间码不存在或房间已满"})
            return
        if room.host.uid == conn.uid:
            await conn.send_ws({"type": "error", "reason": "不能加入自己创建的房间"})
            return
        await conn.leave_room()
        room.guest = conn
        conn.room = room
        await room.host.send_ws({"type": "connected", "code": code, "role": "host"})
        await conn.send_ws({"type": "connected", "code": code, "role": "guest"})
        return

    if op == "queue_join":
        await conn.leave_room()
        want_mode = int(msg.get("mode", -1))  # -1 = any mode
        # Look for compatible waiting player
        matched = None
        for other in list(MATCH_QUEUE):
            if other.closed or other is conn or other.uid == conn.uid:
                if other.closed and other in MATCH_QUEUE:
                    MATCH_QUEUE.remove(other)
                continue
            om = other.queue_pref
            if want_mode == -1 or om == -1 or want_mode == om:
                matched = other
                break
        if matched:
            MATCH_QUEUE.remove(matched)
            chosen_mode = matched.queue_pref if matched.queue_pref != -1 else (want_mode if want_mode != -1 else 5)
            code = gen_room_code()
            room = OnlineRoom(code, matched, auto_matched=True, mode=chosen_mode)
            room.guest = conn
            ONLINE_ROOMS[code] = room
            matched.room = room
            conn.room = room
            await matched.send_ws({"type": "matched", "role": "host", "code": code, "mode": chosen_mode})
            await conn.send_ws({"type": "matched", "role": "guest", "code": code, "mode": chosen_mode})
        else:
            conn.queue_pref = want_mode
            MATCH_QUEUE.append(conn)
            await conn.send_ws({"type": "queued", "mode": want_mode, "onlineCount": len(WS_CLIENTS)})
        return

    if op == "queue_cancel":
        if conn in MATCH_QUEUE:
            MATCH_QUEUE.remove(conn)
        conn.queue_pref = None
        await conn.send_ws({"type": "queue_cancelled"})
        return

    if op == "room_leave":
        await conn.leave_room(notify_peer=True)
        return

    if op == "relay":
        r = conn.room
        if not r:
            return
        peer = r.other(conn)
        raw_data = msg.get("data")
        if isinstance(raw_data, str) and len(raw_data) <= 16384 and peer and not peer.closed:
            await peer.send_ws({"type": "data", "data": raw_data})
        return

    if op == "match_report":
        won = bool(msg.get("won", False))
        rp_delta = 26 if won else 8
        DB.execute(
            "UPDATE users SET matches = matches + 1, wins = wins + ?, rank_rp = rank_rp + ?, updated_at = ? WHERE uid = ?",
            (1 if won else 0, rp_delta, int(time.time()), conn.uid),
        )
        DB.commit()
        row = dict(DB.execute("SELECT * FROM users WHERE uid=?", (conn.uid,)).fetchone())
        conn.user = row
        await conn.send_ws({"type": "rp_updated", "rankRp": row["rank_rp"], "delta": rp_delta, "wins": row["wins"], "matches": row["matches"]})


async def read_ws_frame(reader: asyncio.StreamReader):
    b1, b2 = await reader.readexactly(2)
    opcode = b1 & 0x0F
    masked = (b2 & 0x80) != 0
    length = b2 & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", await reader.readexactly(2))
    elif length == 127:
        (length,) = struct.unpack("!Q", await reader.readexactly(8))
    if length > 65536:
        raise ValueError("WS frame too large")
    mask_key = await reader.readexactly(4) if masked else b""
    payload = bytearray(await reader.readexactly(length))
    if masked:
        for i in range(length):
            payload[i] ^= mask_key[i & 3]
    return opcode, bytes(payload)


# ============================================================================
# HTTP REST API Handlers
# ============================================================================
def json_response(status: int, body: dict) -> bytes:
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    reason = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found", 500: "Server Error"}.get(status, "OK")
    hdr = (
        f"HTTP/1.1 {status} {reason}\r\n"
        "Content-Type: application/json; charset=utf-8\r\n"
        f"Content-Length: {len(raw)}\r\n"
        "Access-Control-Allow-Origin: *\r\n"
        "Access-Control-Allow-Headers: Content-Type, Authorization\r\n"
        "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
        "Connection: close\r\n\r\n"
    ).encode("utf-8")
    return hdr + raw


def redirect_response(location: str) -> bytes:
    hdr = (
        "HTTP/1.1 302 Found\r\n"
        f"Location: {location}\r\n"
        "Content-Length: 0\r\n"
        "Connection: close\r\n\r\n"
    )
    return hdr.encode("utf-8")


async def handle_http_api(method: str, path: str, query: dict, headers: dict, body_bytes: bytes) -> bytes:
    if method == "OPTIONS":
        return json_response(200, {"ok": True})

    auth_hdr = headers.get("authorization", "")
    bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else query.get("token", "")
    data = {}
    if body_bytes:
        try:
            data = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            return json_response(400, {"ok": False, "error": "JSON 格式错误"})

    if path in ("/", "/healthz"):
        return json_response(200, {
            "ok": True,
            "service": "CloudCourierOnline",
            "message": "《云海信使》7.0 在线联机云服运行中",
            "statusEndpoint": "/api/status",
            "wsEndpoint": "/ws",
            "onlineCount": len(WS_CLIENTS),
        })

    if path == "/api/status":
        return json_response(200, {
            "ok": True,
            "service": "CloudCourierOnline",
            "version": "7.0.0",
            "onlineCount": len(WS_CLIENTS),
            "queueCount": len(MATCH_QUEUE),
            "wxConfigured": bool(CFG.get("wx_appid") and CFG.get("wx_secret")),
            "qqConfigured": bool(CFG.get("qq_appid") and CFG.get("qq_appkey")),
            "sandboxOauth": bool(CFG.get("sandbox_oauth", True)),
            "wxAppId": CFG.get("wx_appid", ""),
            "qqAppId": CFG.get("qq_appid", ""),
        })

    # Browser/Intent OAuth2 redirect starter for real WeChat / QQ Open Platform
    if path in ("/api/oauth/start/wechat", "/api/oauth/start/qq"):
        prov = "wechat" if path.endswith("wechat") else "qq"
        state = secrets.token_urlsafe(16)
        OAUTH_STATES[state] = (prov, time.time())
        cb_url = urllib.parse.quote(CFG["public_base_url"].rstrip("/") + f"/api/oauth/callback/{prov}", safe="")
        if prov == "wechat" and CFG.get("wx_appid"):
            url = f"https://open.weixin.qq.com/connect/oauth2/authorize?appid={CFG['wx_appid']}&redirect_uri={cb_url}&response_type=code&scope=snsapi_userinfo&state={state}#wechat_redirect"
            return redirect_response(url)
        if prov == "qq" and CFG.get("qq_appid"):
            url = f"https://graph.qq.com/oauth2.0/authorize?response_type=code&client_id={CFG['qq_appid']}&redirect_uri={cb_url}&scope=get_user_info&state={state}"
            return redirect_response(url)
        return json_response(400, {"ok": False, "error": f"服务端尚未填写 {prov} AppID，请使用沙盒联调或在 config.json 配置 AppID"})

    if path in ("/api/oauth/callback/wechat", "/api/oauth/callback/qq"):
        prov = "wechat" if path.endswith("wechat") else "qq"
        code = query.get("code", "")
        state = query.get("state", "")
        if not code or state not in OAUTH_STATES:
            return redirect_response("cloudcourier://oauth?error=invalid_state")
        OAUTH_STATES.pop(state, None)
        try:
            if prov == "wechat":
                tk = http_get_json(
                    f"https://api.weixin.qq.com/sns/oauth2/access_token?appid={CFG['wx_appid']}&secret={CFG['wx_secret']}&code={code}&grant_type=authorization_code"
                )
                openid = tk.get("unionid") or tk.get("openid")
                if not openid:
                    return redirect_response("cloudcourier://oauth?error=wx_token_failed")
                info = http_get_json(f"https://api.weixin.qq.com/sns/userinfo?access_token={tk['access_token']}&openid={tk['openid']}&lang=zh_CN")
                nick = info.get("nickname", "微信信使")
                u, tok = upsert_oauth_user("wechat", f"wx:{openid}", nick)
            else:
                cb_url = urllib.parse.quote(CFG["public_base_url"].rstrip("/") + "/api/oauth/callback/qq", safe="")
                tk = http_get_json(
                    f"https://graph.qq.com/oauth2.0/token?grant_type=authorization_code&client_id={CFG['qq_appid']}&client_secret={CFG['qq_appkey']}&code={code}&redirect_uri={cb_url}&fmt=json"
                )
                me = http_get_json(f"https://graph.qq.com/oauth2.0/me?access_token={tk['access_token']}&fmt=json")
                openid = me.get("openid")
                if not openid:
                    return redirect_response("cloudcourier://oauth?error=qq_token_failed")
                info = http_get_json(
                    f"https://graph.qq.com/user/get_user_info?access_token={tk['access_token']}&oauth_consumer_key={CFG['qq_appid']}&openid={openid}"
                )
                nick = info.get("nickname", "QQ信使")
                u, tok = upsert_oauth_user("qq", f"qq:{openid}", nick)
            return redirect_response(f"cloudcourier://oauth?provider={prov}&token={urllib.parse.quote(tok)}")
        except Exception:
            return redirect_response("cloudcourier://oauth?error=upstream_oauth_error")

    # Native SDK Code Exchange OR Sandbox OAuth Login for WeChat & QQ
    if path in ("/api/auth/wechat", "/api/auth/qq") and method == "POST":
        prov = "wechat" if path.endswith("wechat") else "qq"
        code = str(data.get("code", "")).strip()
        bind_token = str(data.get("bindToken", "")).strip()
        # 1. Production OAuth code exchange when AppID/Secret configured
        if code and ((prov == "wechat" and CFG.get("wx_appid") and CFG.get("wx_secret")) or (prov == "qq" and CFG.get("qq_appid") and CFG.get("qq_appkey"))):
            try:
                if prov == "wechat":
                    tk = http_get_json(
                        f"https://api.weixin.qq.com/sns/oauth2/access_token?appid={CFG['wx_appid']}&secret={CFG['wx_secret']}&code={code}&grant_type=authorization_code"
                    )
                    openid = tk.get("unionid") or tk.get("openid")
                    if not openid:
                        return json_response(401, {"ok": False, "error": "微信授权码校验未通过"})
                    info = http_get_json(f"https://api.weixin.qq.com/sns/userinfo?access_token={tk['access_token']}&openid={tk['openid']}&lang=zh_CN")
                    u, tok = upsert_oauth_user("wechat", f"wx:{openid}", info.get("nickname", "微信信使"), bind_token)
                else:
                    access_token = str(data.get("accessToken", "")).strip()
                    me = http_get_json(f"https://graph.qq.com/oauth2.0/me?access_token={access_token}&fmt=json")
                    openid = me.get("openid")
                    if not openid:
                        return json_response(401, {"ok": False, "error": "QQ 授权令牌校验未通过"})
                    info = http_get_json(
                        f"https://graph.qq.com/user/get_user_info?access_token={access_token}&oauth_consumer_key={CFG['qq_appid']}&openid={openid}"
                    )
                    u, tok = upsert_oauth_user("qq", f"qq:{openid}", info.get("nickname", "QQ信使"), bind_token)
                return json_response(200, {"ok": True, "token": tok, "profile": public_profile(u), "mode": "production"})
            except Exception as exc:
                return json_response(500, {"ok": False, "error": f"开放平台接口通信失败: {exc}"})

        # 2. Sandbox OAuth Login (active when sandbox_oauth=True before filling Tencent AppID)
        if not CFG.get("sandbox_oauth", True):
            return json_response(400, {"ok": False, "error": "服务端已关闭沙盒授权，请传入真实微信/QQ SDK 授权码"})
        sbx_key = str(data.get("sandboxKey", "")).strip() or secrets.token_hex(6)
        clean_key = "".join(ch for ch in sbx_key if ch.isalnum() or ch in "_-")[:32]
        nick = str(data.get("nickname", "")).strip()[:14] or ("微信信使" if prov == "wechat" else "QQ信使")
        u, tok = upsert_oauth_user(prov, f"{prov}_sbx:{clean_key}", nick, bind_token)
        return json_response(200, {"ok": True, "token": tok, "profile": public_profile(u), "mode": "sandbox"})

    # Cloud Pass Account Register / Login
    if path == "/api/auth/pass" and method == "POST":
        username = "".join(ch for ch in str(data.get("username", "")).strip().lower() if ch.isalnum() or ch in "_-")
        password = str(data.get("password", ""))
        nickname = str(data.get("nickname", "")).strip()[:14]
        bind_token = str(data.get("bindToken", "")).strip()
        if len(username) < 3 or len(password) < 6:
            return json_response(400, {"ok": False, "error": "通行证账号至少 3 位（字母/数字），密码至少 6 位"})
        openid = f"pass:{username}"
        row = DB.execute("SELECT * FROM users WHERE openid=?", (openid,)).fetchone()
        if row:
            if not verify_pwd(password, row["pwd_hash"]):
                return json_response(401, {"ok": False, "error": "账号或密码不正确"})
            u = dict(row)
            return json_response(200, {"ok": True, "token": issue_session(u["uid"]), "profile": public_profile(u), "isNew": False})
        # Register new Cloud Pass (or upgrade bound guest)
        ph = hash_pwd(password)
        now = int(time.time())
        bound = user_by_token(bind_token) if bind_token else None
        if bound and bound["provider"] == "guest":
            DB.execute(
                "UPDATE users SET provider='pass', openid=?, pwd_hash=?, nickname=?, updated_at=? WHERE uid=?",
                (openid, ph, nickname or bound["nickname"], now, bound["uid"]),
            )
            DB.commit()
            u = dict(DB.execute("SELECT * FROM users WHERE uid=?", (bound["uid"],)).fetchone())
        else:
            uid = gen_uid()
            DB.execute(
                "INSERT INTO users (uid, provider, openid, pwd_hash, nickname, updated_at) VALUES (?, 'pass', ?, ?, ?, ?)",
                (uid, openid, ph, nickname or f"信使{username[:8]}", now),
            )
            DB.commit()
            u = dict(DB.execute("SELECT * FROM users WHERE uid=?", (uid,)).fetchone())
        return json_response(200, {"ok": True, "token": issue_session(u["uid"]), "profile": public_profile(u), "isNew": True})

    if path == "/api/me":
        u = user_by_token(bearer)
        if not u:
            return json_response(401, {"ok": False, "error": "登录状态已过期，请重新登录"})
        return json_response(200, {"ok": True, "profile": public_profile(u)})

    # Cloud Save Upload & Download + Automatic Online Partner Co-op Sync & Gift Inbox!
    if path == "/api/save/sync" and method == "POST":
        u = user_by_token(bearer)
        if not u:
            return json_response(401, {"ok": False, "error": "请先登录账号"})
        mode = data.get("action", "sync")  # "upload", "download", or "sync"
        now = int(time.time())
        if mode == "download":
            saved = {}
            if u.get("save_json"):
                try:
                    saved = json.loads(u["save_json"])
                except Exception:
                    saved = {}
            return json_response(200, {"ok": True, "profile": public_profile(u), "save": saved})

        # Update cloud stats & cloud save when local progress >= cloud or explicit upload
        in_xp = max(int(data.get("xp", 0)), u["xp"] if mode != "upload" else 0)
        in_lv = max(1, in_xp // 100 + 1)
        in_nick = str(data.get("nickname", u["nickname"])).strip()[:14] or u["nickname"]
        in_pet_lv = max(1, min(30, int(data.get("petLv", u["pet_lv"]))))
        in_pet_st = max(0, min(4, int(data.get("petStage", u["pet_stage"]))))
        in_bond_xp = max(int(data.get("bondXp", 0)), u["bond_xp"])
        save_obj = data.get("save")
        save_str = u.get("save_json", "")
        if isinstance(save_obj, dict) and len(json.dumps(save_obj, ensure_ascii=False)) <= 350000:
            if mode == "upload" or int(save_obj.get("xp", 0)) >= u["xp"] or not save_str:
                save_str = json.dumps(save_obj, ensure_ascii=False)

        # Reconcile online co-op partner bond_xp if paired!
        partner_delta_bond = 0
        if u["partner_uid"]:
            pr = DB.execute("SELECT * FROM users WHERE uid=?", (u["partner_uid"],)).fetchone()
            if pr and pr["bond_xp"] > in_bond_xp:
                partner_delta_bond = pr["bond_xp"] - in_bond_xp
                in_bond_xp = pr["bond_xp"]
            elif pr and in_bond_xp > pr["bond_xp"]:
                DB.execute("UPDATE users SET bond_xp=? WHERE uid=?", (in_bond_xp, pr["uid"]))

        # Claim any pending online friend gifts!
        gift_rows = DB.execute("SELECT * FROM gifts WHERE to_uid=? AND claimed=0", (u["uid"],)).fetchall()
        gifts_claimed = []
        if gift_rows:
            DB.execute("UPDATE gifts SET claimed=1 WHERE to_uid=? AND claimed=0", (u["uid"],))
            for g in gift_rows:
                gifts_claimed.append({"from": g["from_name"], "berries": g["berries"], "xp": g["xp_bonus"]})

        DB.execute(
            """UPDATE users SET nickname=?, level=?, xp=?, pet_lv=?, pet_stage=?, bond_xp=?, save_json=?, updated_at=?
               WHERE uid=?""",
            (in_nick, in_lv, in_xp, in_pet_lv, in_pet_st, in_bond_xp, save_str, now, u["uid"]),
        )
        if isinstance(save_obj, dict) and isinstance(save_obj.get("clash"), dict):
            upsert_user_clash_base({**u, "nickname": in_nick}, save_obj["clash"], in_pet_st)
        DB.commit()
        fresh = dict(DB.execute("SELECT * FROM users WHERE uid=?", (u["uid"],)).fetchone())
        cloud_save = None
        if u["xp"] > int(data.get("xp", 0)) and u.get("save_json"):
            try:
                cloud_save = json.loads(u["save_json"])
            except Exception:
                cloud_save = None
        return json_response(200, {
            "ok": True,
            "profile": public_profile(fresh),
            "gifts": gifts_claimed,
            "partnerBondSynced": partner_delta_bond,
            "newerCloudSave": cloud_save,
        })

    # Bind Online Co-op Partner by 6-char Cloud ID (#UID)
    if path == "/api/friend/bind" and method == "POST":
        u = user_by_token(bearer)
        if not u:
            return json_response(401, {"ok": False, "error": "请先登录账号再绑定在线好友"})
        target_uid = str(data.get("friendUid", "")).strip().upper().lstrip("#")
        if not target_uid or target_uid == u["uid"]:
            return json_response(400, {"ok": False, "error": "请输入好友的 6 位云海 ID（不能填写自己）"})
        fr = DB.execute("SELECT * FROM users WHERE uid=?", (target_uid,)).fetchone()
        if not fr or fr["provider"] == "official":
            return json_response(404, {"ok": False, "error": "未找到该云海 ID，请确认好友已登录云服"})
        merged_bond = max(u["bond_xp"], fr["bond_xp"]) + 80
        now = int(time.time())
        DB.execute("UPDATE users SET partner_uid=?, bond_xp=?, updated_at=? WHERE uid=?", (fr["uid"], merged_bond, now, u["uid"]))
        DB.execute("UPDATE users SET partner_uid=?, bond_xp=?, updated_at=? WHERE uid=?", (u["uid"], merged_bond, now, fr["uid"]))
        DB.commit()
        await notify_user_online(fr["uid"], {
            "type": "friend_bound",
            "fromUid": u["uid"],
            "fromName": u["nickname"],
            "bondXp": merged_bond,
        })
        fresh = dict(DB.execute("SELECT * FROM users WHERE uid=?", (u["uid"],)).fetchone())
        return json_response(200, {"ok": True, "profile": public_profile(fresh), "mergedBondXp": merged_bond})

    # Send Online Cloud Berry Gift to Partner
    if path == "/api/friend/gift" and method == "POST":
        u = user_by_token(bearer)
        if not u or not u.get("partner_uid"):
            return json_response(400, {"ok": False, "error": "请先绑定在线共修好友"})
        now = int(time.time())
        DB.execute(
            "INSERT INTO gifts (from_uid, from_name, to_uid, berries, xp_bonus, created_at) VALUES (?, ?, ?, 2, 25, ?)",
            (u["uid"], u["nickname"], u["partner_uid"], now),
        )
        DB.execute("UPDATE users SET bond_xp = bond_xp + 25 WHERE uid IN (?, ?)", (u["uid"], u["partner_uid"]))
        DB.commit()
        await notify_user_online(u["partner_uid"], {
            "type": "online_gift",
            "fromName": u["nickname"],
            "berries": 2,
            "xp": 25,
        })
        fresh = dict(DB.execute("SELECT * FROM users WHERE uid=?", (u["uid"],)).fetchone())
        return json_response(200, {"ok": True, "profile": public_profile(fresh)})

    # 3D Clash Base Sync, Live Player Base Matchmaking, Battle Logs & Revenge Raid!
    if path == "/api/clash/sync" and method == "POST":
        u = user_by_token(bearer)
        if not u:
            return json_response(401, {"ok": False, "error": "请先登录账号"})
        upsert_user_clash_base(u, data, int(data.get("petStage", u.get("pet_stage", 0))))
        DB.commit()
        return json_response(200, {"ok": True})

    if path == "/api/clash/match":
        u = user_by_token(bearer)
        my_uid = u["uid"] if u else ""
        want_cups = max(0, int(query.get("trophies", "240") or 240))
        excl = {x.strip() for x in str(query.get("exclude", "")).split(",") if x.strip()}
        if my_uid:
            excl.add(my_uid)
        rows = DB.execute("SELECT * FROM clash_bases").fetchall()
        cands = [dict(r) for r in rows if r["uid"] not in excl]
        if not cands:
            cands = [dict(r) for r in rows if r["uid"] != my_uid] or [dict(r) for r in rows]
        if not cands:
            return json_response(404, {"ok": False, "error": "暂无可匹配的云端城池"})
        # Prefer real player bases & close trophy range with slight randomness
        cands.sort(key=lambda r: abs(r["trophies"] - want_cups) + (80 if r["provider"] == "official" else 0) + random.randint(0, 140))
        pick = cands[0]
        try:
            blds = json.loads(pick["layout_json"])
        except Exception:
            blds = []
        hlv = max(1, int(pick["hall_lv"]))
        return json_response(200, {
            "ok": True,
            "rival": {
                "isCloud": True,
                "uid": pick["uid"],
                "name": pick["nickname"],
                "provider": pick["provider"],
                "hallLv": hlv,
                "trophies": pick["trophies"],
                "petStage": pick["pet_stage"],
                "lootGold": 320 + hlv * 125,
                "lootElx": 300 + hlv * 120,
                "winCups": 24 + min(16, hlv * 2),
                "buildings": blds,
            },
        })

    if path == "/api/clash/report" and method == "POST":
        u = user_by_token(bearer)
        if not u:
            return json_response(401, {"ok": False, "error": "请先登录账号"})
        def_uid = str(data.get("defenderUid", "")).strip()
        def_row = DB.execute("SELECT * FROM clash_bases WHERE uid=?", (def_uid,)).fetchone()
        def_name = def_row["nickname"] if def_row else str(data.get("defenderName", "云海城主"))[:16]
        stars = max(0, min(3, int(data.get("stars", 0))))
        pct = max(0, min(100, int(data.get("pct", 0))))
        gold = max(0, min(5000, int(data.get("gold", 0))))
        elx = max(0, min(5000, int(data.get("elx", 0))))
        cup_delta = max(-30, min(60, int(data.get("cupDelta", 0))))
        rev_id = int(data.get("revengeLogId", 0) or 0)
        att_lay, att_hlv = sanitize_clash_layout(data.get("attackerBuildings", []))
        now = int(time.time())
        if att_lay:
            my_cups = max(0, int(data.get("attackerTrophies", 200)))
            upsert_user_clash_base(u, {"buildings": att_lay, "trophies": my_cups}, u.get("pet_stage", 0))
        if rev_id > 0:
            DB.execute("UPDATE clash_logs SET revenged=1 WHERE id=? AND defender_uid=?", (rev_id, u["uid"]))
        if def_row and def_row["provider"] != "official" and cup_delta > 0:
            new_def_cups = max(100, def_row["trophies"] - min(10, max(2, cup_delta // 3)))
            DB.execute("UPDATE clash_bases SET trophies=? WHERE uid=?", (new_def_cups, def_uid))
        DB.execute(
            """INSERT INTO clash_logs
               (attacker_uid, attacker_name, attacker_layout, defender_uid, defender_name, stars, pct, gold, elx, cup_delta, is_revenge, revenged, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
            (
                u["uid"],
                u["nickname"],
                json.dumps(att_lay, ensure_ascii=False) if att_lay else "",
                def_uid or "AI",
                def_name,
                stars,
                pct,
                gold,
                elx,
                cup_delta,
                1 if rev_id > 0 else 0,
                now,
            ),
        )
        DB.commit()
        if def_uid:
            await notify_user_online(def_uid, {
                "type": "clash_attacked",
                "attackerName": u["nickname"],
                "stars": stars,
                "pct": pct,
            })
        return json_response(200, {"ok": True})

    if path == "/api/clash/logs":
        u = user_by_token(bearer)
        if not u:
            return json_response(401, {"ok": False, "error": "请先登录账号"})
        defs = []
        for r in DB.execute("SELECT * FROM clash_logs WHERE defender_uid=? ORDER BY id DESC LIMIT 15", (u["uid"],)).fetchall():
            lay = []
            if r["attacker_layout"]:
                try:
                    lay = json.loads(r["attacker_layout"])
                except Exception:
                    lay = []
            defs.append({
                "id": r["id"],
                "attackerUid": r["attacker_uid"],
                "attackerName": r["attacker_name"],
                "stars": r["stars"],
                "pct": r["pct"],
                "gold": r["gold"],
                "elx": r["elx"],
                "isRevenge": bool(r["is_revenge"]),
                "revenged": bool(r["revenged"]),
                "canRevenge": (not r["revenged"]) and (not r["is_revenge"]) and len(lay) >= 3,
                "attackerBuildings": lay,
                "ts": r["created_at"],
            })
        atks = [
            {
                "id": r["id"],
                "defenderUid": r["defender_uid"],
                "defenderName": r["defender_name"],
                "stars": r["stars"],
                "pct": r["pct"],
                "gold": r["gold"],
                "elx": r["elx"],
                "cupDelta": r["cup_delta"],
                "isRevenge": bool(r["is_revenge"]),
                "ts": r["created_at"],
            }
            for r in DB.execute("SELECT * FROM clash_logs WHERE attacker_uid=? ORDER BY id DESC LIMIT 15", (u["uid"],)).fetchall()
        ]
        return json_response(200, {"ok": True, "defenses": defs, "attacks": atks})

    # Global Sky Ladder, Co-op Bond & 3D Clash Citadels Leaderboard
    if path == "/api/leaderboard":
        ladder = [
            {
                "uid": r["uid"],
                "nickname": r["nickname"],
                "provider": r["provider"],
                "level": r["level"],
                "rankRp": r["rank_rp"],
                "wins": r["wins"],
                "petStage": r["pet_stage"],
                "bondLv": r["bond_xp"] // 120 + 1,
            }
            for r in DB.execute(
                "SELECT uid, nickname, provider, level, rank_rp, wins, pet_stage, bond_xp FROM users ORDER BY rank_rp DESC, xp DESC LIMIT 20"
            ).fetchall()
        ]
        bonds = [
            {
                "uid": r["uid"],
                "nickname": r["nickname"],
                "level": r["level"],
                "bondXp": r["bond_xp"],
                "bondLv": r["bond_xp"] // 120 + 1,
                "petStage": r["pet_stage"],
            }
            for r in DB.execute(
                "SELECT uid, nickname, level, bond_xp, pet_stage FROM users ORDER BY bond_xp DESC, xp DESC LIMIT 20"
            ).fetchall()
        ]
        clash_top = []
        for r in DB.execute(
            "SELECT uid, nickname, provider, hall_lv, trophies, pet_stage, layout_json FROM clash_bases ORDER BY trophies DESC, hall_lv DESC LIMIT 20"
        ).fetchall():
            try:
                lay = json.loads(r["layout_json"])
            except Exception:
                lay = []
            clash_top.append({
                "uid": r["uid"],
                "nickname": r["nickname"],
                "provider": r["provider"],
                "hallLv": r["hall_lv"],
                "trophies": r["trophies"],
                "petStage": r["pet_stage"],
                "buildings": lay,
            })
        return json_response(200, {"ok": True, "onlineCount": len(WS_CLIENTS), "ladder": ladder, "bonds": bonds, "clash": clash_top})

    # App Store Mandatory Account Deletion Endpoint
    if path == "/api/account/delete" and method == "POST":
        u = user_by_token(bearer)
        if not u:
            return json_response(401, {"ok": False, "error": "账号未登录或已注销"})
        uid = u["uid"]
        DB.execute("UPDATE users SET partner_uid='' WHERE partner_uid=?", (uid,))
        DB.execute("DELETE FROM gifts WHERE from_uid=? OR to_uid=?", (uid, uid))
        DB.execute("DELETE FROM clash_bases WHERE uid=?", (uid,))
        DB.execute("DELETE FROM clash_logs WHERE attacker_uid=? OR defender_uid=?", (uid, uid))
        DB.execute("DELETE FROM sessions WHERE uid=?", (uid,))
        DB.execute("DELETE FROM users WHERE uid=?", (uid,))
        DB.commit()
        for c in list(WS_CLIENTS):
            if c.uid == uid:
                await c.cleanup()
        return json_response(200, {"ok": True, "deletedUid": uid})

    return json_response(404, {"ok": False, "error": "未知接口: " + path})


# ============================================================================
# Unified Async TCP Connection Handler (HTTP/1.1 + WebSocket Upgrade)
# ============================================================================
async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    conn_ws: ClientConn | None = None
    try:
        raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=12)
        head_text = raw_head.decode("latin-1")
        lines = head_text.split("\r\n")
        req_parts = lines[0].split(" ")
        if len(req_parts) < 2:
            writer.close()
            return
        method, full_path = req_parts[0].upper(), req_parts[1]
        parsed = urllib.parse.urlsplit(full_path)
        path = parsed.path
        query = dict(urllib.parse.parse_qsl(parsed.query))
        headers = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        # Check WebSocket Upgrade (/ws)
        if headers.get("upgrade", "").lower() == "websocket":
            ws_key = headers.get("sec-websocket-key", "")
            tok = query.get("token", "")
            u = user_by_token(tok)
            if not ws_key or not u:
                writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                writer.close()
                return
            accept = base64.b64encode(hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()).decode("ascii")
            handshake = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii")
            writer.write(handshake)
            await writer.drain()

            conn_ws = ClientConn(reader, writer, u)
            WS_CLIENTS.add(conn_ws)
            await conn_ws.send_ws({"type": "welcome", "uid": u["uid"], "onlineCount": len(WS_CLIENTS)})
            while not conn_ws.closed:
                opcode, payload = await asyncio.wait_for(read_ws_frame(reader), timeout=90)
                if opcode == 0x8:  # Close
                    break
                if opcode == 0x9:  # Ping
                    await conn_ws.send_pong(payload)
                    continue
                if opcode == 0x1:  # Text JSON
                    try:
                        msg = json.loads(payload.decode("utf-8"))
                    except Exception:
                        continue
                    if isinstance(msg, dict):
                        await handle_ws_message(conn_ws, msg)
            return

        # Standard HTTP Request
        content_len = int(headers.get("content-length", "0"))
        if content_len > 512000:
            writer.write(json_response(400, {"ok": False, "error": "请求体过大"}))
            await writer.drain()
            writer.close()
            return
        body = await asyncio.wait_for(reader.readexactly(content_len), timeout=12) if content_len > 0 else b""
        resp = await handle_http_api("GET" if method == "HEAD" else method, path, query, headers, body)
        if method == "HEAD" and b"\r\n\r\n" in resp:
            resp = resp.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
        writer.write(resp)
        await writer.drain()
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError):
        pass
    except Exception as exc:
        print("[ERR] Client error:", exc)
    finally:
        if conn_ws is not None:
            await conn_ws.cleanup()
        else:
            try:
                writer.close()
            except Exception:
                pass


async def main():
    host = os.environ.get("HOST", CFG["host"])
    port = int(os.environ.get("PORT", CFG["port"]))
    srv = await asyncio.start_server(handle_client, host, port)
    print(f"[CloudCourier 7.0 Server] Listening on http://{host}:{port} (REST + WebSocket /ws)", flush=True)
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[CloudCourier 7.0 Server] Shut down cleanly.")
