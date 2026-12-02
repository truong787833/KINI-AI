import sqlite3
import os
import json
import re
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kini_ai.db")


def get_database_url() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


def is_postgres() -> bool:
    url = get_database_url().lower()
    return url.startswith("postgres://") or url.startswith("postgresql://")


class _PgRow(dict):
    """Hỗ trợ truy cập cả row['col'] lẫn row[0] và dict(row) giống sqlite3.Row."""
    def __init__(self, cols: List[str], vals: tuple):
        super().__init__(zip(cols, vals))
        self._vals = vals

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return super().__getitem__(key)


class _PgCursor:
    _SERIAL_TABLES = {"messages", "gallery", "memories", "api_usage", "rag_documents", "rag_chunks"}

    def __init__(self, raw_cur):
        self._cur = raw_cur
        self.lastrowid = None

    @staticmethod
    def _translate_sql(sql: str) -> tuple[str, bool]:
        s = sql.strip()
        if s.upper().startswith("PRAGMA"):
            return "", False

        s = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "SERIAL PRIMARY KEY", s, flags=re.IGNORECASE)

        if re.search(r"INSERT\s+OR\s+IGNORE\s+INTO\s+conversations", s, flags=re.IGNORECASE):
            s = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", s, flags=re.IGNORECASE)
            s = s.rstrip(";") + " ON CONFLICT (id) DO NOTHING"
        elif re.search(r"INSERT\s+OR\s+REPLACE\s+INTO\s+settings", s, flags=re.IGNORECASE):
            s = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO", "INSERT INTO", s, flags=re.IGNORECASE)
            s = s.rstrip(";") + " ON CONFLICT (key, client_id) DO UPDATE SET value = EXCLUDED.value"
        elif re.search(r"INSERT\s+OR\s+REPLACE\s+INTO\s+conversations", s, flags=re.IGNORECASE):
            s = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO", "INSERT INTO", s, flags=re.IGNORECASE)
            s = s.rstrip(";") + (
                " ON CONFLICT (id) DO UPDATE SET "
                "title = EXCLUDED.title, updated_at = EXCLUDED.updated_at, "
                "is_pinned = EXCLUDED.is_pinned, category = EXCLUDED.category, client_id = EXCLUDED.client_id"
            )

        wants_id = False
        m_ins = re.match(r"^\s*INSERT\s+INTO\s+([a-zA-Z0-9_]+)", s, flags=re.IGNORECASE)
        if m_ins and m_ins.group(1).lower() in _PgCursor._SERIAL_TABLES and "RETURNING" not in s.upper() and "ON CONFLICT" not in s.upper():
            s = s.rstrip(";") + " RETURNING id"
            wants_id = True

        s = s.replace("?", "%s")
        return s, wants_id

    def execute(self, sql: str, params: Any = None):
        pg_sql, wants_id = self._translate_sql(sql)
        if not pg_sql:
            self.lastrowid = None
            return self
        if params is None:
            self._cur.execute(pg_sql)
        else:
            self._cur.execute(pg_sql, tuple(params))
        if wants_id:
            row = self._cur.fetchone()
            self.lastrowid = row[0] if row else None
        return self

    def executemany(self, sql: str, seq_of_params: Any):
        pg_sql, _ = self._translate_sql(sql)
        if not pg_sql:
            return self
        # Bỏ RETURNING id cho executemany
        pg_sql = re.sub(r"\s+RETURNING\s+id\s*$", "", pg_sql, flags=re.IGNORECASE)
        self._cur.executemany(pg_sql, [tuple(p) for p in seq_of_params])
        return self

    def fetchone(self):
        if not self._cur.description:
            return None
        row = self._cur.fetchone()
        if row is None:
            return None
        cols = [d.name for d in self._cur.description]
        return _PgRow(cols, row)

    def fetchall(self):
        if not self._cur.description:
            return []
        rows = self._cur.fetchall()
        cols = [d.name for d in self._cur.description]
        return [_PgRow(cols, r) for r in rows]


class _PgConnection:
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def cursor(self):
        return _PgCursor(self._conn.cursor())

    def execute(self, sql: str, params: Any = None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


def get_connection():
    if is_postgres():
        import psycopg
        db_url = get_database_url()
        if db_url.startswith("postgres://"):
            db_url = "postgresql://" + db_url[len("postgres://"):]
        raw_conn = psycopg.connect(db_url, prepare_threshold=None)
        return _PgConnection(raw_conn)

    conn = sqlite3.connect(DB_PATH, timeout=60.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 60000;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    return conn

def init_db():
    conn = get_connection()
    cur = conn.cursor()

    # Bảng cuộc hội thoại
    cur.execute("""
    CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        is_pinned INTEGER DEFAULT 0,
        category TEXT DEFAULT 'Chung',
        client_id TEXT DEFAULT 'master'
    )
    """)

    # Bảng tin nhắn chat
    cur.execute("""
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conv_id TEXT NOT NULL,
        role TEXT NOT NULL, -- 'user' hoặc 'assistant'
        content TEXT NOT NULL,
        image_url TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        FOREIGN KEY (conv_id) REFERENCES conversations(id) ON DELETE CASCADE
    )
    """)

    # Bảng thư viện ảnh AI (KINI Studio)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS gallery (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        prompt TEXT NOT NULL,
        style TEXT DEFAULT 'realistic',
        image_url TEXT NOT NULL,
        image_path TEXT NOT NULL,
        width INTEGER DEFAULT 1024,
        height INTEGER DEFAULT 1024,
        created_at TEXT NOT NULL,
        client_id TEXT DEFAULT 'master'
    )
    """)

    # Bảng cài đặt ứng dụng
    cur.execute("""
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT NOT NULL,
        value TEXT NOT NULL,
        client_id TEXT NOT NULL DEFAULT 'master',
        PRIMARY KEY (key, client_id)
    )
    """)

    # Bảng siêu bộ nhớ dài hạn (Long-term Memory)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS memories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key TEXT DEFAULT '',
        value TEXT DEFAULT '',
        fact TEXT NOT NULL,
        category TEXT DEFAULT 'general',
        created_at TEXT NOT NULL,
        client_id TEXT DEFAULT 'master'
    )
    """)

    if not is_postgres():
        cur.execute("PRAGMA table_info(conversations)")
        existing_conv_cols = [row[1] for row in cur.fetchall()]
        if "is_pinned" not in existing_conv_cols:
            cur.execute("ALTER TABLE conversations ADD COLUMN is_pinned INTEGER DEFAULT 0")
        if "category" not in existing_conv_cols:
            cur.execute("ALTER TABLE conversations ADD COLUMN category TEXT DEFAULT 'Chung'")
        if "client_id" not in existing_conv_cols:
            cur.execute("ALTER TABLE conversations ADD COLUMN client_id TEXT DEFAULT 'master'")

        cur.execute("PRAGMA table_info(memories)")
        existing_mem_cols = [row[1] for row in cur.fetchall()]
        if "key" not in existing_mem_cols:
            cur.execute("ALTER TABLE memories ADD COLUMN key TEXT DEFAULT ''")
        if "value" not in existing_mem_cols:
            cur.execute("ALTER TABLE memories ADD COLUMN value TEXT DEFAULT ''")
        if "client_id" not in existing_mem_cols:
            cur.execute("ALTER TABLE memories ADD COLUMN client_id TEXT DEFAULT 'master'")

    # Bảng giám sát Quota & Token chi tiết theo thời gian thực (Chuẩn Antigravity)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS api_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        timestamp REAL NOT NULL,
        model_name TEXT NOT NULL,
        prompt_tokens INTEGER DEFAULT 0,
        candidates_tokens INTEGER DEFAULT 0,
        total_tokens INTEGER DEFAULT 0,
        client_id TEXT DEFAULT 'master'
    )
    """)

    if not is_postgres():
        cur.execute("PRAGMA table_info(gallery)")
        existing_gal_cols = [row[1] for row in cur.fetchall()]
        if "client_id" not in existing_gal_cols:
            cur.execute("ALTER TABLE gallery ADD COLUMN client_id TEXT DEFAULT 'master'")

        cur.execute("PRAGMA table_info(api_usage)")
        existing_usage_cols = [row[1] for row in cur.fetchall()]
        if "client_id" not in existing_usage_cols:
            cur.execute("ALTER TABLE api_usage ADD COLUMN client_id TEXT DEFAULT 'master'")

    # Tự động đồng bộ các đoạn chat cũ từ tin nhắn nếu chưa có trong bảng conversations
    cur.execute("""
    INSERT OR IGNORE INTO conversations (id, title, created_at, updated_at)
    SELECT conv_id, 
           CASE WHEN conv_id = 'default' THEN 'Cuộc trò chuyện chính' ELSE 'Đoạn chat ' || substr(conv_id, 1, 8) END,
           min(created_at), 
           max(created_at)
    FROM messages
    WHERE conv_id NOT IN (SELECT id FROM conversations)
    GROUP BY conv_id
    """)

    conn.commit()
    conn.close()

# --- QUẢN LÝ HỘI THOẠI & TIN NHẮN ---
def list_conversations(client_id: str = "master") -> List[Dict[str, Any]]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT c.*, COUNT(m.id) as msg_count 
    FROM conversations c
    LEFT JOIN messages m ON c.id = m.conv_id
    WHERE c.client_id = ?
    GROUP BY c.id
    ORDER BY c.is_pinned DESC, c.updated_at DESC
    """, (client_id,))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_conversation_messages(conv_id: str, client_id: str = "master") -> List[Dict[str, Any]]:
    conn = get_connection()
    cur = conn.cursor()
    if client_id == "master":
        cur.execute("SELECT * FROM messages WHERE conv_id = ? ORDER BY id ASC", (conv_id,))
    else:
        cur.execute("""
            SELECT m.* FROM messages m 
            JOIN conversations c ON m.conv_id = c.id 
            WHERE m.conv_id = ? AND c.client_id = ?
            ORDER BY m.id ASC
        """, (conv_id, client_id))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def create_conversation(conv_id: str, title: str, category: str = "Chung", client_id: str = "master"):
    now = datetime.now().isoformat()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO conversations (id, title, created_at, updated_at, is_pinned, category, client_id) VALUES (?, ?, ?, ?, 0, ?, ?)",
                (conv_id, title, now, now, category, client_id))
    conn.commit()
    conn.close()

def update_conversation_title(conv_id: str, title: str):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (title.strip(), datetime.now().isoformat(), conv_id))
    conn.commit()
    conn.close()

def update_conversation_category(conv_id: str, category: str):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE conversations SET category = ?, updated_at = ? WHERE id = ?",
                (category.strip(), datetime.now().isoformat(), conv_id))
    conn.commit()
    conn.close()

def toggle_conversation_pin(conv_id: str) -> bool:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT is_pinned FROM conversations WHERE id = ?", (conv_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return False
    new_pinned = 0 if row["is_pinned"] else 1
    cur.execute("UPDATE conversations SET is_pinned = ?, updated_at = ? WHERE id = ?", 
                (new_pinned, datetime.now().isoformat(), conv_id))
    conn.commit()
    conn.close()
    return bool(new_pinned)

def add_message(conv_id: str, role: str, content: str, image_url: str = "", client_id: str = "master") -> int:
    now = datetime.now().isoformat()
    conn = get_connection()
    cur = conn.cursor()
    
    # Đảm bảo cuộc hội thoại luôn tồn tại trong bảng conversations
    cur.execute("SELECT id, title FROM conversations WHERE id = ?", (conv_id,))
    conv = cur.fetchone()
    if not conv:
        # Tự động đặt tiêu đề theo nội dung câu hỏi đầu tiên
        first_line = content.strip().split("\n")[0]
        clean_title = first_line[:40] if role == "user" else "Đoạn chat mới"
        if not clean_title or len(clean_title) < 2:
            clean_title = "Đoạn chat mới"
        cur.execute("INSERT INTO conversations (id, title, created_at, updated_at, client_id) VALUES (?, ?, ?, ?, ?)",
                    (conv_id, clean_title, now, now, client_id))
    else:
        # Nếu tiêu đề vẫn là mặc định mà người dùng gửi tin nhắn đầu tiên, cập nhật tiêu đề thông minh
        if role == "user" and conv["title"] in ["Đoạn chat mới", "Cuộc trò chuyện mới"]:
            first_line = content.strip().split("\n")[0]
            clean_title = first_line[:40]
            if clean_title and len(clean_title) >= 3:
                cur.execute("UPDATE conversations SET title = ? WHERE id = ?", (clean_title, conv_id))
        cur.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conv_id))

    cur.execute("INSERT INTO messages (conv_id, role, content, image_url, created_at) VALUES (?, ?, ?, ?, ?)",
                (conv_id, role, content, image_url, now))
    msg_id = cur.lastrowid
    conn.commit()
    conn.close()
    return msg_id

def delete_conversation(conv_id: str):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM messages WHERE conv_id = ?", (conv_id,))
    cur.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
    conn.commit()
    conn.close()

# --- QUẢN LÝ THƯ VIỆN ẢNH KINI STUDIO ---
def add_gallery_item(prompt: str, style: str, image_url: str, image_path: str, width: int = 1024, height: int = 1024, client_id: str = "master") -> int:
    now = datetime.now().isoformat()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
    INSERT INTO gallery (prompt, style, image_url, image_path, width, height, created_at, client_id)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (prompt, style, image_url, image_path, width, height, now, client_id))
    item_id = cur.lastrowid
    conn.commit()
    conn.close()
    return item_id

def get_gallery_items(limit: int = 50, client_id: str = "master") -> List[Dict[str, Any]]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM gallery WHERE client_id = ? ORDER BY id DESC LIMIT ?", (client_id, limit))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# --- QUẢN LÝ CÀI ĐẶT ---
def get_setting(key: str, default: str = "", client_id: str = "master") -> str:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT value FROM settings WHERE key = ? AND client_id = ?", (key, client_id))
    row = cur.fetchone()
    conn.close()
    return row["value"] if row else default

def set_setting(key: str, value: str, client_id: str = "master"):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO settings (key, value, client_id) VALUES (?, ?, ?)", (key, value, client_id))
    conn.commit()
    conn.close()

# --- QUẢN LÝ SIÊU BỘ NHỚ DÀI HẠN (LONG-TERM MEMORY) ---
def add_memory(fact: str = "", category: str = "general", key: str = "", value: str = "", client_id: str = "master") -> int:
    clean_fact = fact.strip()
    clean_key = key.strip()
    clean_value = value.strip()
    clean_cat = category.strip() if category else "general"

    if not clean_fact:
        if clean_key and clean_value:
            clean_fact = f"{clean_key}: {clean_value}"
        elif clean_value:
            clean_fact = clean_value
        elif clean_key:
            clean_fact = clean_key

    if not clean_key and not clean_value and clean_fact:
        if ":" in clean_fact:
            parts = clean_fact.split(":", 1)
            clean_key = parts[0].strip()
            clean_value = parts[1].strip()
        else:
            clean_key = clean_fact[:30]
            clean_value = clean_fact

    if not clean_fact and not clean_value:
        return 0

    now = datetime.now().isoformat()
    conn = get_connection()
    cur = conn.cursor()
    # Kiểm tra trùng lặp
    cur.execute("SELECT id FROM memories WHERE (fact = ? OR (key != '' AND key = ? AND value = ?)) AND client_id = ?", (clean_fact, clean_key, clean_value, client_id))
    existing = cur.fetchone()
    if existing:
        conn.close()
        return existing["id"]
        
    cur.execute("INSERT INTO memories (key, value, fact, category, created_at, client_id) VALUES (?, ?, ?, ?, ?, ?)",
                (clean_key, clean_value, clean_fact, clean_cat, now, client_id))
    mem_id = cur.lastrowid
    conn.commit()
    conn.close()
    return mem_id

def update_memory(memory_id: int, key: str = "", value: str = "", category: str = "", fact: str = "") -> bool:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM memories WHERE id = ?", (memory_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return False
    
    r_dict = dict(row)
    new_key = key.strip() if key != "" else r_dict.get("key", "")
    new_value = value.strip() if value != "" else r_dict.get("value", "")
    new_cat = category.strip() if category != "" else (r_dict.get("category") or "general")
    
    if fact:
        new_fact = fact.strip()
    else:
        if new_key and new_value:
            new_fact = f"{new_key}: {new_value}"
        elif new_value:
            new_fact = new_value
        else:
            new_fact = r_dict.get("fact", "")

    cur.execute("""
    UPDATE memories
    SET key = ?, value = ?, fact = ?, category = ?
    WHERE id = ?
    """, (new_key, new_value, new_fact, new_cat, memory_id))
    conn.commit()
    conn.close()
    return True

def get_all_memories(limit: int = 100, client_id: str = "master") -> List[Dict[str, Any]]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM memories WHERE client_id = ? ORDER BY id DESC LIMIT ?", (client_id, limit))
    rows = cur.fetchall()
    conn.close()
    results = []
    for r in rows:
        item = dict(r)
        f = item.get("fact", "")
        k = item.get("key", "") or ""
        v = item.get("value", "") or ""
        if not k and not v and f:
            if ":" in f:
                parts = f.split(":", 1)
                k = parts[0].strip()
                v = parts[1].strip()
            else:
                k = f[:30]
                v = f
        item["key"] = k
        item["value"] = v
        item["fact"] = f or (f"{k}: {v}" if k and v else v or k)
        results.append(item)
    return results

def delete_memory(memory_id: int):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
    conn.commit()
    conn.close()

def clear_memories():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM memories")
    conn.commit()
    conn.close()


# ============================================================
# QUẢN LÝ & GIÁM SÁT HẠN MỨC QUOTA VÀ TOKEN (CHUẨN ANTIGRAVITY)
# ============================================================
def record_api_usage(model_name: str, prompt_tokens: int, candidates_tokens: int, total_tokens: int, client_id: str = "master"):
    """Ghi nhận chi tiết từng lượt gọi và lượng token chính xác từng đơn vị theo client_id"""
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    ts = now.timestamp()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
    INSERT INTO api_usage (date, timestamp, model_name, prompt_tokens, candidates_tokens, total_tokens, client_id)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (today_str, ts, model_name, prompt_tokens, candidates_tokens, total_tokens, client_id))
    conn.commit()
    conn.close()

def get_usage_statistics(client_id: str = "master") -> Dict[str, Any]:
    """Tính toán chính xác % hạn mức quota và lượng token đã sử dụng riêng của client_id"""
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    one_minute_ago = now.timestamp() - 60
    
    conn = get_connection()
    cur = conn.cursor()
    
    # 1. Thống kê hôm nay
    cur.execute("""
    SELECT count(*), 
           coalesce(sum(prompt_tokens), 0), 
           coalesce(sum(candidates_tokens), 0), 
           coalesce(sum(total_tokens), 0)
    FROM api_usage
    WHERE date = ? AND client_id = ?
    """, (today_str, client_id))
    today_stats = cur.fetchone()
    requests_today = today_stats[0]
    prompt_tokens_today = today_stats[1]
    candidates_tokens_today = today_stats[2]
    total_tokens_today = today_stats[3]
    
    # 2. Số lượt gửi trong 1 phút gần nhất (RPM)
    cur.execute("""
    SELECT count(*) FROM api_usage WHERE timestamp >= ? AND client_id = ?
    """, (one_minute_ago, client_id))
    requests_last_minute = cur.fetchone()[0]
    
    conn.close()
    
    # Định mức chuẩn Google Gemini Free Tier
    DAILY_REQUEST_LIMIT = 1500 # 1.500 lượt / ngày
    RPM_LIMIT = 15             # 15 lượt / phút
    
    # Phần trăm còn lại
    daily_requests_left = max(0, DAILY_REQUEST_LIMIT - requests_today)
    daily_requests_percent = round((daily_requests_left / DAILY_REQUEST_LIMIT) * 100, 1)
    
    rpm_left = max(0, RPM_LIMIT - requests_last_minute)
    rpm_percent = round((rpm_left / RPM_LIMIT) * 100, 1)
    
    # Thời gian reset tự động (đến 00:00 đêm)
    tomorrow = datetime(now.year, now.month, now.day) + timedelta(days=1)
    seconds_until_reset = int((tomorrow - now).total_seconds())
    hours_until_reset = seconds_until_reset // 3600
    minutes_until_reset = (seconds_until_reset % 3600) // 60
    
    return {
        "requests_today": requests_today,
        "daily_limit": DAILY_REQUEST_LIMIT,
        "daily_left": daily_requests_left,
        "daily_percent": daily_requests_percent,
        
        "rpm_current": requests_last_minute,
        "rpm_limit": RPM_LIMIT,
        "rpm_left": rpm_left,
        "rpm_percent": rpm_percent,
        
        "prompt_tokens_today": prompt_tokens_today,
        "candidates_tokens_today": candidates_tokens_today,
        "total_tokens_today": total_tokens_today,
        
        "resets_in": f"{hours_until_reset}h {minutes_until_reset}m"
    }
