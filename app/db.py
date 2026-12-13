"""SQLite persistence layer for Pancake AI Chatbot."""

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .config import DB_PATH, DEFAULT_SETTINGS


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Database:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    page_id TEXT NOT NULL,
                    customer_id TEXT,
                    customer_name TEXT,
                    type TEXT DEFAULT 'INBOX',
                    has_phone INTEGER DEFAULT 0,
                    phones_json TEXT DEFAULT '[]',
                    tags_json TEXT DEFAULT '[]',
                    snippet TEXT DEFAULT '',
                    last_message_at TEXT,
                    last_message_ts INTEGER DEFAULT 0,
                    message_count INTEGER DEFAULT 0,
                    bot_paused_until INTEGER DEFAULT 0,
                    manual_override INTEGER DEFAULT 0,
                    raw_json TEXT DEFAULT '{}',
                    synced_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_conv_phone_ts
                    ON conversations (has_phone, last_message_ts DESC);

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    sender_role TEXT NOT NULL, -- customer | shop | bot
                    sender_id TEXT,
                    sender_name TEXT,
                    text TEXT DEFAULT '',
                    attachments_json TEXT DEFAULT '[]',
                    inserted_at TEXT,
                    inserted_ts INTEGER DEFAULT 0,
                    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_msg_conv_ts
                    ON messages (conversation_id, inserted_ts ASC);

                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    aliases_json TEXT DEFAULT '[]',
                    category TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    source TEXT DEFAULT 'chat_extracted', -- chat_extracted | pancake_pos | manual
                    status TEXT DEFAULT 'pending_review', -- pending_review | active | inactive | out_of_stock
                    observed_prices_json TEXT DEFAULT '[]',
                    min_observed_price INTEGER,
                    median_observed_price INTEGER,
                    max_observed_price INTEGER,
                    mention_count INTEGER DEFAULT 0,
                    ask_price INTEGER,
                    soft_discount_price INTEGER,
                    floor_price INTEGER,
                    pricing_question TEXT DEFAULT '',
                    negotiation_notes TEXT DEFAULT '',
                    owner_confirmed INTEGER DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS knowledge_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    analyzed_conv_count INTEGER DEFAULT 0,
                    date_from TEXT DEFAULT '',
                    date_to TEXT DEFAULT '',
                    industry_summary TEXT DEFAULT '',
                    tone_and_voice TEXT DEFAULT '',
                    sales_playbook TEXT DEFAULT '',
                    negotiation_patterns_json TEXT DEFAULT '[]',
                    faq_json TEXT DEFAULT '[]',
                    objection_handling_json TEXT DEFAULT '[]',
                    system_prompt TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT,
                    source TEXT NOT NULL, -- sandbox | webhook_auto | webhook_copilot | handover | system
                    customer_message TEXT DEFAULT '',
                    bot_reply TEXT DEFAULT '',
                    meta_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS processed_webhook_events (
                    message_id TEXT PRIMARY KEY,
                    conversation_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_sent_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    message_id TEXT,
                    text_fingerprint TEXT NOT NULL,
                    sent_ts INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reply_templates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    shortcut TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    trigger_condition TEXT DEFAULT '',
                    gender_target TEXT DEFAULT 'any', -- any | male | female
                    price_segment TEXT DEFAULT 'general', -- under_3m | under_5m | over_5m | general
                    content TEXT NOT NULL,
                    video_labels_json TEXT DEFAULT '[]',
                    active INTEGER DEFAULT 1,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_sent_videos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    video_key TEXT NOT NULL,
                    sent_ts INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_bot_sent_videos_conv
                    ON bot_sent_videos (conversation_id, video_key);

                CREATE TABLE IF NOT EXISTS ai_questions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE NOT NULL,
                    category TEXT DEFAULT 'Kịch bản tư vấn',
                    question TEXT NOT NULL,
                    evidence TEXT DEFAULT '',
                    answer TEXT DEFAULT '',
                    status TEXT DEFAULT 'open', -- open | answered
                    updated_at TEXT NOT NULL
                );
                """
            )
            now = utc_now_iso()
            # Safe schema migration for existing DBs
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(products)").fetchall()}
            if "videos_json" not in cols:
                conn.execute("ALTER TABLE products ADD COLUMN videos_json TEXT DEFAULT '[]'")
            for k, v in DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                    (k, str(v), now),
                )

    # ---------- Settings ----------
    def get_settings(self) -> Dict[str, str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
            data = dict(DEFAULT_SETTINGS)
            for row in rows:
                data[row["key"]] = row["value"]
            return data

    def update_settings(self, updates: Dict[str, Any]) -> Dict[str, str]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            for k, v in updates.items():
                if v is None:
                    continue
                conn.execute(
                    """
                    INSERT INTO settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                    """,
                    (str(k), str(v), now),
                )
        return self.get_settings()

    # ---------- Conversations & Messages ----------
    def upsert_conversation(self, conv: Dict[str, Any]) -> None:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversations (
                    id, page_id, customer_id, customer_name, type,
                    has_phone, phones_json, tags_json, snippet,
                    last_message_at, last_message_ts, message_count,
                    raw_json, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    page_id=excluded.page_id,
                    customer_id=COALESCE(NULLIF(excluded.customer_id, ''), conversations.customer_id),
                    customer_name=COALESCE(NULLIF(excluded.customer_name, ''), conversations.customer_name),
                    type=excluded.type,
                    has_phone=CASE WHEN excluded.has_phone=1 THEN 1 ELSE conversations.has_phone END,
                    phones_json=CASE WHEN excluded.phones_json != '[]' THEN excluded.phones_json ELSE conversations.phones_json END,
                    tags_json=excluded.tags_json,
                    snippet=CASE WHEN excluded.snippet != '' THEN excluded.snippet ELSE conversations.snippet END,
                    last_message_at=COALESCE(NULLIF(excluded.last_message_at, ''), conversations.last_message_at),
                    last_message_ts=MAX(excluded.last_message_ts, conversations.last_message_ts),
                    message_count=MAX(excluded.message_count, conversations.message_count),
                    raw_json=excluded.raw_json,
                    synced_at=excluded.synced_at
                """,
                (
                    conv["id"],
                    conv.get("page_id", ""),
                    conv.get("customer_id", ""),
                    conv.get("customer_name", "Khách hàng"),
                    conv.get("type", "INBOX"),
                    1 if conv.get("has_phone") else 0,
                    json.dumps(conv.get("phones", []), ensure_ascii=False),
                    json.dumps(conv.get("tags", []), ensure_ascii=False),
                    conv.get("snippet", ""),
                    conv.get("last_message_at", ""),
                    int(conv.get("last_message_ts", 0) or 0),
                    int(conv.get("message_count", 0) or 0),
                    json.dumps(conv.get("raw", {}), ensure_ascii=False),
                    now,
                ),
            )

    def upsert_messages(self, conversation_id: str, messages: List[Dict[str, Any]]) -> None:
        if not messages:
            return
        with self._lock, self._connect() as conn:
            for m in messages:
                conn.execute(
                    """
                    INSERT INTO messages (
                        id, conversation_id, sender_role, sender_id, sender_name,
                        text, attachments_json, inserted_at, inserted_ts
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        sender_role=excluded.sender_role,
                        sender_name=excluded.sender_name,
                        text=excluded.text,
                        attachments_json=excluded.attachments_json,
                        inserted_at=excluded.inserted_at,
                        inserted_ts=excluded.inserted_ts
                    """,
                    (
                        m["id"],
                        conversation_id,
                        m.get("sender_role", "customer"),
                        m.get("sender_id", ""),
                        m.get("sender_name", ""),
                        m.get("text", ""),
                        json.dumps(m.get("attachments", []), ensure_ascii=False),
                        m.get("inserted_at", ""),
                        int(m.get("inserted_ts", 0) or 0),
                    ),
                )
            count = conn.execute(
                "SELECT COUNT(*) AS c FROM messages WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()["c"]
            conn.execute(
                "UPDATE conversations SET message_count = ? WHERE id = ?",
                (count, conversation_id),
            )

    def update_conversation_phones(self, conversation_id: str, phones: List[str]) -> None:
        unique_phones = sorted(set(phones))
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE conversations SET has_phone = ?, phones_json = ? WHERE id = ?",
                (1 if unique_phones else 0, json.dumps(unique_phones, ensure_ascii=False), conversation_id),
            )

    def list_conversations(
        self,
        only_with_phone: bool = False,
        since_ts: Optional[int] = None,
        until_ts: Optional[int] = None,
        search: str = "",
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: List[Any] = []
        if only_with_phone:
            clauses.append("has_phone = 1")
        if since_ts is not None:
            clauses.append("last_message_ts >= ?")
            params.append(int(since_ts))
        if until_ts is not None:
            clauses.append("last_message_ts <= ?")
            params.append(int(until_ts))
        if search:
            clauses.append("(customer_name LIKE ? OR phones_json LIKE ? OR snippet LIKE ?)")
            like = f"%{search}%"
            params.extend([like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM conversations
            {where_sql}
            ORDER BY last_message_ts DESC
            LIMIT ?
        """
        params.append(limit)
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_conv(r) for r in rows]

    def get_conversation(self, conversation_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if not row:
                return None
            conv = self._row_to_conv(row)
            msg_rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY inserted_ts ASC, id ASC",
                (conversation_id,),
            ).fetchall()
            conv["messages"] = [
                {
                    "id": m["id"],
                    "conversation_id": m["conversation_id"],
                    "sender_role": m["sender_role"],
                    "sender_id": m["sender_id"],
                    "sender_name": m["sender_name"],
                    "text": m["text"],
                    "attachments": json.loads(m["attachments_json"] or "[]"),
                    "inserted_at": m["inserted_at"],
                    "inserted_ts": m["inserted_ts"],
                }
                for m in msg_rows
            ]
            return conv

    def set_bot_pause(self, conversation_id: str, minutes: int, manual_override: bool = True) -> None:
        until_ts = int(time.time()) + max(0, minutes) * 60 if minutes > 0 else 0
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE conversations SET bot_paused_until = ?, manual_override = ? WHERE id = ?",
                (until_ts, 1 if manual_override and minutes > 0 else 0, conversation_id),
            )

    def is_bot_paused(self, conversation_id: str) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT bot_paused_until, manual_override FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if not row:
                return False
            return int(row["bot_paused_until"] or 0) > int(time.time())

    def _row_to_conv(self, row: sqlite3.Row) -> Dict[str, Any]:
        now_ts = int(time.time())
        paused_until = int(row["bot_paused_until"] or 0)
        return {
            "id": row["id"],
            "page_id": row["page_id"],
            "customer_id": row["customer_id"],
            "customer_name": row["customer_name"],
            "type": row["type"],
            "has_phone": bool(row["has_phone"]),
            "phones": json.loads(row["phones_json"] or "[]"),
            "tags": json.loads(row["tags_json"] or "[]"),
            "snippet": row["snippet"],
            "last_message_at": row["last_message_at"],
            "last_message_ts": row["last_message_ts"],
            "message_count": row["message_count"],
            "bot_paused_until": paused_until,
            "is_bot_paused": paused_until > now_ts,
            "manual_override": bool(row["manual_override"]),
            "synced_at": row["synced_at"],
        }

    # ---------- Products ----------
    def upsert_product(self, prod: Dict[str, Any]) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM products WHERE slug = ?", (prod["slug"],)
            ).fetchone()
            if existing:
                # Preserve owner decisions if already confirmed
                owner_confirmed = int(existing["owner_confirmed"] or 0)
                status = existing["status"] if owner_confirmed else prod.get("status", existing["status"])
                ask_price = existing["ask_price"] if existing["ask_price"] is not None else prod.get("ask_price")
                soft_price = (
                    existing["soft_discount_price"]
                    if existing["soft_discount_price"] is not None
                    else prod.get("soft_discount_price")
                )
                floor_price = existing["floor_price"] if existing["floor_price"] is not None else prod.get("floor_price")
                notes = existing["negotiation_notes"] or prod.get("negotiation_notes", "")

                conn.execute(
                    """
                    UPDATE products SET
                        name=?, aliases_json=?, category=?, description=?,
                        observed_prices_json=?, min_observed_price=?, median_observed_price=?,
                        max_observed_price=?, mention_count=?, pricing_question=?,
                        status=?, ask_price=?, soft_discount_price=?, floor_price=?,
                        negotiation_notes=?, updated_at=?
                    WHERE slug=?
                    """,
                    (
                        prod["name"],
                        json.dumps(prod.get("aliases", []), ensure_ascii=False),
                        prod.get("category", existing["category"]),
                        prod.get("description", existing["description"]),
                        json.dumps(prod.get("observed_prices", []), ensure_ascii=False),
                        prod.get("min_observed_price"),
                        prod.get("median_observed_price"),
                        prod.get("max_observed_price"),
                        int(prod.get("mention_count", 0) or 0),
                        prod.get("pricing_question", existing["pricing_question"]),
                        status,
                        ask_price,
                        soft_price,
                        floor_price,
                        notes,
                        now,
                        prod["slug"],
                    ),
                )
                row = conn.execute("SELECT * FROM products WHERE slug = ?", (prod["slug"],)).fetchone()
            else:
                conn.execute(
                    """
                    INSERT INTO products (
                        slug, name, aliases_json, category, description, source, status,
                        observed_prices_json, min_observed_price, median_observed_price,
                        max_observed_price, mention_count, ask_price, soft_discount_price,
                        floor_price, pricing_question, negotiation_notes, owner_confirmed, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        prod["slug"],
                        prod["name"],
                        json.dumps(prod.get("aliases", []), ensure_ascii=False),
                        prod.get("category", ""),
                        prod.get("description", ""),
                        prod.get("source", "chat_extracted"),
                        prod.get("status", "pending_review"),
                        json.dumps(prod.get("observed_prices", []), ensure_ascii=False),
                        prod.get("min_observed_price"),
                        prod.get("median_observed_price"),
                        prod.get("max_observed_price"),
                        int(prod.get("mention_count", 0) or 0),
                        prod.get("ask_price"),
                        prod.get("soft_discount_price"),
                        prod.get("floor_price"),
                        prod.get("pricing_question", ""),
                        prod.get("negotiation_notes", ""),
                        1 if prod.get("owner_confirmed") else 0,
                        now,
                    ),
                )
                row = conn.execute("SELECT * FROM products WHERE slug = ?", (prod["slug"],)).fetchone()
            return self._row_to_product(row)

    def update_product_decision(self, product_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if not row:
                return None

            def parse_int_or_none(val: Any, fallback: Any) -> Optional[int]:
                if val is None or val == "":
                    return None
                try:
                    return int(float(str(val).replace(".", "").replace(",", "").strip()))
                except ValueError:
                    return fallback

            name = data.get("name", row["name"])
            category = data.get("category", row["category"])
            description = data.get("description", row["description"])
            status = data.get("status", row["status"])
            ask_price = parse_int_or_none(data.get("ask_price", row["ask_price"]), row["ask_price"])
            soft_price = parse_int_or_none(
                data.get("soft_discount_price", row["soft_discount_price"]),
                row["soft_discount_price"],
            )
            floor_price = parse_int_or_none(data.get("floor_price", row["floor_price"]), row["floor_price"])
            notes = data.get("negotiation_notes", row["negotiation_notes"])
            owner_confirmed = 1 if data.get("owner_confirmed", True) else 0

            conn.execute(
                """
                UPDATE products SET
                    name=?, category=?, description=?, status=?,
                    ask_price=?, soft_discount_price=?, floor_price=?,
                    negotiation_notes=?, owner_confirmed=?, updated_at=?
                WHERE id=?
                """,
                (
                    name,
                    category,
                    description,
                    status,
                    ask_price,
                    soft_price,
                    floor_price,
                    notes,
                    owner_confirmed,
                    now,
                    product_id,
                ),
            )
            updated = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            return self._row_to_product(updated)

    def delete_product(self, product_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
            return cur.rowcount > 0

    def update_product_videos(self, product_id: int, videos: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE products SET videos_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(videos or [], ensure_ascii=False), now, product_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            return self._row_to_product(row)

    def cache_video_pancake_id(self, product_id: int, file_path: str, content_id: str) -> None:
        if not content_id:
            return
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT videos_json FROM products WHERE id = ?", (product_id,)).fetchone()
            if not row:
                return
            vids = json.loads(row["videos_json"] or "[]")
            changed = False
            for v in vids:
                if v.get("file_path") == file_path:
                    v["pancake_content_id"] = content_id
                    changed = True
            if changed:
                conn.execute(
                    "UPDATE products SET videos_json = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(vids, ensure_ascii=False), utc_now_iso(), product_id),
                )

    def get_sent_video_keys(self, conversation_id: str) -> List[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT video_key FROM bot_sent_videos WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchall()
            return [r["video_key"] for r in rows]

    def record_bot_sent_video(self, conversation_id: str, video_key: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO bot_sent_videos (conversation_id, video_key, sent_ts) VALUES (?, ?, ?)",
                (conversation_id, video_key, int(time.time())),
            )

    def merge_products(self, source_id: int, target_id: int) -> Optional[Dict[str, Any]]:
        """Merge source product (aliases, observed_prices, mention_count) into target product and delete source."""
        if source_id == target_id:
            return None
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            src = conn.execute("SELECT * FROM products WHERE id = ?", (source_id,)).fetchone()
            tgt = conn.execute("SELECT * FROM products WHERE id = ?", (target_id,)).fetchone()
            if not src or not tgt:
                return None
            src_aliases = json.loads(src["aliases_json"] or "[]")
            tgt_aliases = json.loads(tgt["aliases_json"] or "[]")
            merged_aliases = sorted(set(tgt_aliases + src_aliases + [src["name"]]))

            src_obs = json.loads(src["observed_prices_json"] or "[]")
            tgt_obs = json.loads(tgt["observed_prices_json"] or "[]")
            merged_obs = tgt_obs + src_obs
            nums = sorted(int(o["price"]) for o in merged_obs if isinstance(o.get("price"), (int, float)) and int(o["price"]) >= 10_000)
            min_p = nums[0] if nums else tgt["min_observed_price"]
            max_p = nums[-1] if nums else tgt["max_observed_price"]
            med_p = nums[len(nums) // 2] if nums else tgt["median_observed_price"]

            conn.execute(
                """
                UPDATE products SET
                    aliases_json=?, observed_prices_json=?,
                    min_observed_price=?, median_observed_price=?, max_observed_price=?,
                    mention_count=?, updated_at=?
                WHERE id=?
                """,
                (
                    json.dumps(merged_aliases, ensure_ascii=False),
                    json.dumps(merged_obs, ensure_ascii=False),
                    min_p,
                    med_p,
                    max_p,
                    int(tgt["mention_count"] or 0) + int(src["mention_count"] or 0),
                    now,
                    target_id,
                ),
            )
            conn.execute("DELETE FROM products WHERE id = ?", (source_id,))
            updated = conn.execute("SELECT * FROM products WHERE id = ?", (target_id,)).fetchone()
            return self._row_to_product(updated)

    def list_products(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM products WHERE status = ? ORDER BY owner_confirmed ASC, mention_count DESC, id ASC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM products ORDER BY owner_confirmed ASC, mention_count DESC, id ASC"
                ).fetchall()
            return [self._row_to_product(r) for r in rows]

    def _row_to_product(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "slug": row["slug"],
            "name": row["name"],
            "aliases": json.loads(row["aliases_json"] or "[]"),
            "category": row["category"],
            "description": row["description"],
            "source": row["source"],
            "status": row["status"],
            "observed_prices": json.loads(row["observed_prices_json"] or "[]"),
            "min_observed_price": row["min_observed_price"],
            "median_observed_price": row["median_observed_price"],
            "max_observed_price": row["max_observed_price"],
            "mention_count": row["mention_count"],
            "ask_price": row["ask_price"],
            "soft_discount_price": row["soft_discount_price"],
            "floor_price": row["floor_price"],
            "pricing_question": row["pricing_question"],
            "negotiation_notes": row["negotiation_notes"],
            "videos": json.loads(row["videos_json"] or "[]") if "videos_json" in row.keys() else [],
            "owner_confirmed": bool(row["owner_confirmed"]),
            "updated_at": row["updated_at"],
        }

    # ---------- Knowledge Profile ----------
    def save_knowledge_profile(self, profile: Dict[str, Any]) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO knowledge_profile (
                    id, analyzed_conv_count, date_from, date_to, industry_summary,
                    tone_and_voice, sales_playbook, negotiation_patterns_json,
                    faq_json, objection_handling_json, system_prompt, updated_at
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    analyzed_conv_count=excluded.analyzed_conv_count,
                    date_from=excluded.date_from,
                    date_to=excluded.date_to,
                    industry_summary=excluded.industry_summary,
                    tone_and_voice=excluded.tone_and_voice,
                    sales_playbook=excluded.sales_playbook,
                    negotiation_patterns_json=excluded.negotiation_patterns_json,
                    faq_json=excluded.faq_json,
                    objection_handling_json=excluded.objection_handling_json,
                    system_prompt=excluded.system_prompt,
                    updated_at=excluded.updated_at
                """,
                (
                    int(profile.get("analyzed_conv_count", 0) or 0),
                    profile.get("date_from", ""),
                    profile.get("date_to", ""),
                    profile.get("industry_summary", ""),
                    profile.get("tone_and_voice", ""),
                    profile.get("sales_playbook", ""),
                    json.dumps(profile.get("negotiation_patterns", []), ensure_ascii=False),
                    json.dumps(profile.get("faq", []), ensure_ascii=False),
                    json.dumps(profile.get("objection_handling", []), ensure_ascii=False),
                    profile.get("system_prompt", ""),
                    now,
                ),
            )
        return self.get_knowledge_profile()

    def get_knowledge_profile(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM knowledge_profile WHERE id = 1").fetchone()
            if not row:
                return {
                    "analyzed_conv_count": 0,
                    "date_from": "",
                    "date_to": "",
                    "industry_summary": "",
                    "tone_and_voice": "",
                    "sales_playbook": "",
                    "negotiation_patterns": [],
                    "faq": [],
                    "objection_handling": [],
                    "system_prompt": "",
                    "updated_at": "",
                }
            return {
                "analyzed_conv_count": row["analyzed_conv_count"],
                "date_from": row["date_from"],
                "date_to": row["date_to"],
                "industry_summary": row["industry_summary"],
                "tone_and_voice": row["tone_and_voice"],
                "sales_playbook": row["sales_playbook"],
                "negotiation_patterns": json.loads(row["negotiation_patterns_json"] or "[]"),
                "faq": json.loads(row["faq_json"] or "[]"),
                "objection_handling": json.loads(row["objection_handling_json"] or "[]"),
                "system_prompt": row["system_prompt"],
                "updated_at": row["updated_at"],
            }

    # ---------- Reply Templates (/aa, /ac, /qa, ...) ----------
    def list_reply_templates(self, only_active: bool = False) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            sql = "SELECT * FROM reply_templates"
            if only_active:
                sql += " WHERE active = 1"
            sql += " ORDER BY id ASC"
            rows = conn.execute(sql).fetchall()
            return [self._row_to_template(r) for r in rows]

    def upsert_reply_template(self, tpl: Dict[str, Any]) -> Dict[str, Any]:
        now = utc_now_iso()
        shortcut = str(tpl.get("shortcut") or "").strip()
        if not shortcut.startswith("/"):
            shortcut = "/" + shortcut
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reply_templates (
                    shortcut, name, trigger_condition, gender_target,
                    price_segment, content, video_labels_json, active, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(shortcut) DO UPDATE SET
                    name=excluded.name,
                    trigger_condition=excluded.trigger_condition,
                    gender_target=excluded.gender_target,
                    price_segment=excluded.price_segment,
                    content=excluded.content,
                    video_labels_json=excluded.video_labels_json,
                    active=excluded.active,
                    updated_at=excluded.updated_at
                """,
                (
                    shortcut,
                    str(tpl.get("name") or shortcut),
                    str(tpl.get("trigger_condition") or ""),
                    str(tpl.get("gender_target") or "any"),
                    str(tpl.get("price_segment") or "general"),
                    str(tpl.get("content") or ""),
                    json.dumps(tpl.get("video_labels") or [], ensure_ascii=False),
                    1 if tpl.get("active", True) else 0,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM reply_templates WHERE shortcut = ?", (shortcut,)).fetchone()
            return self._row_to_template(row)

    def update_reply_template(self, tpl_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM reply_templates WHERE id = ?", (tpl_id,)).fetchone()
            if not row:
                return None
            shortcut = str(data.get("shortcut", row["shortcut"])).strip()
            if not shortcut.startswith("/"):
                shortcut = "/" + shortcut
            video_labels = data.get("video_labels")
            if video_labels is None:
                vjson = row["video_labels_json"]
            else:
                vjson = json.dumps(video_labels, ensure_ascii=False)
            conn.execute(
                """
                UPDATE reply_templates SET
                    shortcut=?, name=?, trigger_condition=?, gender_target=?,
                    price_segment=?, content=?, video_labels_json=?, active=?, updated_at=?
                WHERE id=?
                """,
                (
                    shortcut,
                    str(data.get("name", row["name"])),
                    str(data.get("trigger_condition", row["trigger_condition"])),
                    str(data.get("gender_target", row["gender_target"])),
                    str(data.get("price_segment", row["price_segment"])),
                    str(data.get("content", row["content"])),
                    vjson,
                    1 if data.get("active", bool(row["active"])) else 0,
                    now,
                    tpl_id,
                ),
            )
            updated = conn.execute("SELECT * FROM reply_templates WHERE id = ?", (tpl_id,)).fetchone()
            return self._row_to_template(updated)

    def delete_reply_template(self, tpl_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM reply_templates WHERE id = ?", (tpl_id,))
            return cur.rowcount > 0

    def _row_to_template(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "shortcut": row["shortcut"],
            "name": row["name"],
            "trigger_condition": row["trigger_condition"],
            "gender_target": row["gender_target"],
            "price_segment": row["price_segment"],
            "content": row["content"],
            "video_labels": json.loads(row["video_labels_json"] or "[]"),
            "active": bool(row["active"]),
            "updated_at": row["updated_at"],
        }

    # ---------- AI Questions & Owner Refinements ----------
    def list_ai_questions(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM ai_questions ORDER BY CASE WHEN status='open' THEN 0 ELSE 1 END, id ASC"
            ).fetchall()
            return [self._row_to_question(r) for r in rows]

    def upsert_ai_question(self, q: Dict[str, Any]) -> Dict[str, Any]:
        now = utc_now_iso()
        slug = str(q["slug"]).strip()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT * FROM ai_questions WHERE slug = ?", (slug,)).fetchone()
            if existing:
                # Preserve owner's existing answer if already answered
                ans = q.get("answer") if q.get("answer") is not None else existing["answer"]
                st = q.get("status") or ("answered" if (ans or "").strip() else existing["status"])
                conn.execute(
                    """
                    UPDATE ai_questions SET
                        category=?, question=?, evidence=?, answer=?, status=?, updated_at=?
                    WHERE slug=?
                    """,
                    (
                        str(q.get("category") or existing["category"]),
                        str(q.get("question") or existing["question"]),
                        str(q.get("evidence") or existing["evidence"]),
                        str(ans or ""),
                        str(st),
                        now,
                        slug,
                    ),
                )
            else:
                ans = str(q.get("answer") or "")
                st = str(q.get("status") or ("answered" if ans.strip() else "open"))
                conn.execute(
                    """
                    INSERT INTO ai_questions (slug, category, question, evidence, answer, status, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        slug,
                        str(q.get("category") or "Kịch bản tư vấn"),
                        str(q["question"]),
                        str(q.get("evidence") or ""),
                        ans,
                        st,
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM ai_questions WHERE slug = ?", (slug,)).fetchone()
            return self._row_to_question(row)

    def answer_ai_question(self, q_id: int, answer: str) -> Optional[Dict[str, Any]]:
        now = utc_now_iso()
        clean_ans = (answer or "").strip()
        st = "answered" if clean_ans else "open"
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE ai_questions SET answer = ?, status = ?, updated_at = ? WHERE id = ?",
                (clean_ans, st, now, q_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM ai_questions WHERE id = ?", (q_id,)).fetchone()
            return self._row_to_question(row)

    def delete_ai_question(self, q_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM ai_questions WHERE id = ?", (q_id,))
            return cur.rowcount > 0

    def _row_to_question(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "slug": row["slug"],
            "category": row["category"],
            "question": row["question"],
            "evidence": row["evidence"],
            "answer": row["answer"],
            "status": row["status"],
            "updated_at": row["updated_at"],
        }

    # ---------- Logs & Webhook Dedup ----------
    def add_bot_log(
        self,
        source: str,
        conversation_id: str = "",
        customer_message: str = "",
        bot_reply: str = "",
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO bot_logs (conversation_id, source, customer_message, bot_reply, meta_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    source,
                    customer_message,
                    bot_reply,
                    json.dumps(meta or {}, ensure_ascii=False),
                    utc_now_iso(),
                ),
            )

    def list_bot_logs(self, limit: int = 80) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM bot_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "conversation_id": r["conversation_id"],
                    "source": r["source"],
                    "customer_message": r["customer_message"],
                    "bot_reply": r["bot_reply"],
                    "meta": json.loads(r["meta_json"] or "{}"),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def mark_webhook_processed(self, message_id: str, conversation_id: str) -> bool:
        """Return True if newly marked, False if already processed."""
        if not message_id:
            return True
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO processed_webhook_events (message_id, conversation_id, created_at) VALUES (?, ?, ?)",
                (message_id, conversation_id, utc_now_iso()),
            )
            return cur.rowcount > 0

    def record_bot_sent_message(self, conversation_id: str, text: str, message_id: str = "") -> None:
        fp = " ".join((text or "").strip().split())[:180]
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO bot_sent_messages (conversation_id, message_id, text_fingerprint, sent_ts) VALUES (?, ?, ?, ?)",
                (conversation_id, message_id, fp, int(time.time())),
            )

    def is_recent_bot_sent_message(self, conversation_id: str, text: str, message_id: str = "") -> bool:
        fp = " ".join((text or "").strip().split())[:180]
        cutoff = int(time.time()) - 180
        with self._lock, self._connect() as conn:
            if message_id:
                row = conn.execute(
                    "SELECT 1 FROM bot_sent_messages WHERE conversation_id = ? AND message_id = ? LIMIT 1",
                    (conversation_id, message_id),
                ).fetchone()
                if row:
                    return True
            row = conn.execute(
                "SELECT 1 FROM bot_sent_messages WHERE conversation_id = ? AND text_fingerprint = ? AND sent_ts >= ? LIMIT 1",
                (conversation_id, fp, cutoff),
            ).fetchone()
            return row is not None

    # ---------- Stats & Reset ----------
    def get_dashboard_stats(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            total_convs = conn.execute("SELECT COUNT(*) c FROM conversations").fetchone()["c"]
            phone_convs = conn.execute("SELECT COUNT(*) c FROM conversations WHERE has_phone = 1").fetchone()["c"]
            total_msgs = conn.execute("SELECT COUNT(*) c FROM messages").fetchone()["c"]
            total_prods = conn.execute("SELECT COUNT(*) c FROM products").fetchone()["c"]
            active_prods = conn.execute("SELECT COUNT(*) c FROM products WHERE status = 'active'").fetchone()["c"]
            pending_prods = conn.execute(
                "SELECT COUNT(*) c FROM products WHERE owner_confirmed = 0 OR (status = 'active' AND floor_price IS NULL)"
            ).fetchone()["c"]
            paused_convs = conn.execute(
                "SELECT COUNT(*) c FROM conversations WHERE bot_paused_until > ?",
                (int(time.time()),),
            ).fetchone()["c"]
            open_qs = conn.execute("SELECT COUNT(*) c FROM ai_questions WHERE status = 'open'").fetchone()["c"]
            tpl_count = conn.execute("SELECT COUNT(*) c FROM reply_templates WHERE active = 1").fetchone()["c"]
            kp = conn.execute("SELECT analyzed_conv_count, updated_at FROM knowledge_profile WHERE id = 1").fetchone()
            return {
                "total_conversations": total_convs,
                "phone_conversations": phone_convs,
                "total_messages": total_msgs,
                "total_products": total_prods,
                "active_products": active_prods,
                "pending_price_decisions": pending_prods,
                "paused_conversations": paused_convs,
                "open_ai_questions": open_qs,
                "active_templates": tpl_count,
                "analyzed_conversations": kp["analyzed_conv_count"] if kp else 0,
                "last_analyzed_at": kp["updated_at"] if kp else "",
            }

    def clear_synced_data(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                DELETE FROM messages;
                DELETE FROM conversations;
                DELETE FROM products;
                DELETE FROM knowledge_profile;
                DELETE FROM bot_logs;
                DELETE FROM processed_webhook_events;
                DELETE FROM bot_sent_messages;
                """
            )
