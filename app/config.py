import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.environ.get("PANCAKE_AI_DB_PATH", str(DATA_DIR / "pancake_ai.db")))
STATIC_DIR = Path(__file__).resolve().parent / "static"

DEFAULT_HOST = os.environ.get("PANCAKE_AI_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("PANCAKE_AI_PORT", "8787"))

PANCAKE_USER_API_BASE = "https://pages.fm/api/v1"
PANCAKE_PUBLIC_API_V1 = "https://pages.fm/api/public_api/v1"
PANCAKE_PUBLIC_API_V2 = "https://pages.fm/api/public_api/v2"
PANCAKE_POS_API_V1 = "https://pos.pages.fm/api/v1"

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

DEFAULT_SETTINGS = {
    "shop_name": "",
    "shop_industry": "",
    "pancake_user_token": "",
    "pancake_page_id": "",
    "pancake_page_name": "",
    "pancake_page_token": "",
    "pancake_pos_shop_id": "",
    "pancake_pos_api_key": "",
    "gemini_api_key": os.environ.get("GEMINI_API_KEY", ""),
    "gemini_model": DEFAULT_GEMINI_MODEL,
    "bot_mode": "sandbox",  # sandbox | copilot | auto
    "handover_minutes": "60",
    "webhook_verify_token": "",
    "negotiation_style": "linh_hoat_giu_gia",  # giu_gia_chat | linh_hoat_giu_gia | chot_nhanh
    "auto_reply_greeting": "1",
    "handover_on_phone_captured": "1",
}
