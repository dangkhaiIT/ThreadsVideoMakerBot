from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

LICENSING_DB_PATH = Path("video_creation") / "data" / "licensing.db"
_DB_LOCK = threading.Lock()
_DB_INITIALIZED = False

PLANS: Dict[str, Dict[str, Any]] = {
    "trial_3d": {
        "id": "trial_3d",
        "name": "Dùng thử 3 ngày",
        "price_vnd": 0,
        "duration_days": 3,
        "is_lifetime": False,
        "prefix": "TVM3D",
        "description": "Trải nghiệm đầy đủ tính năng tạo video Threads trong 3 ngày miễn phí (mỗi thiết bị 1 lần).",
    },
    "gift_7d": {
        "id": "gift_7d",
        "name": "Key Tặng 7 ngày (Test)",
        "price_vnd": 0,
        "duration_days": 7,
        "is_lifetime": False,
        "prefix": "TVM7D",
        "description": "Key trải nghiệm 7 ngày dành tặng bạn bè / tester.",
    },
    "rent_30d": {
        "id": "rent_30d",
        "name": "Thuê App 30 ngày",
        "price_vnd": 49000,
        "duration_days": 30,
        "is_lifetime": False,
        "prefix": "TVM30",
        "description": "Sử dụng toàn bộ tính năng tạo video, giọng đọc AI và tải video không giới hạn trong 30 ngày.",
    },
    "lifetime": {
        "id": "lifetime",
        "name": "Key Vĩnh viễn",
        "price_vnd": 499000,
        "duration_days": None,
        "is_lifetime": True,
        "prefix": "TVMLT",
        "description": "Kích hoạt 1 lần dùng trọn đời, không lo gia hạn hàng tháng.",
    },
}


def _now_ts() -> int:
    return int(time.time())


def _iso_from_ts(ts: Optional[int]) -> Optional[str]:
    if not ts:
        return None
    return datetime.fromtimestamp(int(ts), tz=timezone(timedelta(hours=7))).strftime(
        "%d/%m/%Y %H:%M"
    )


def _mysql_params() -> Optional[Dict[str, Any]]:
    cfg_path = Path("threads_auto.json")
    cfg = {}
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}

    mysql_url = str(os.environ.get("MYSQL_URL") or cfg.get("mysql_url") or "").strip()
    if mysql_url:
        u = urllib.parse.urlparse(mysql_url)
        qs = urllib.parse.parse_qs(u.query or "")
        use_ssl = "ssl-mode" in qs or "ssl" in qs or "aivencloud.com" in (u.hostname or "")
        return {
            "host": u.hostname or "127.0.0.1",
            "port": int(u.port or 3306),
            "user": urllib.parse.unquote(u.username or "root"),
            "password": urllib.parse.unquote(u.password or ""),
            "database": (u.path or "/threads_licensing").lstrip("/") or "threads_licensing",
            "ssl": use_ssl,
        }

    host = str(os.environ.get("MYSQL_HOST") or cfg.get("mysql_host") or "").strip()
    if not host:
        return None
    return {
        "host": host,
        "port": int(os.environ.get("MYSQL_PORT") or cfg.get("mysql_port") or 3306),
        "user": str(os.environ.get("MYSQL_USER") or cfg.get("mysql_user") or "root").strip(),
        "password": str(os.environ.get("MYSQL_PASSWORD") or cfg.get("mysql_password") or "").strip(),
        "database": str(
            os.environ.get("MYSQL_DATABASE") or cfg.get("mysql_database") or "threads_licensing"
        ).strip(),
    }


def get_db_backend_name() -> str:
    return "mysql" if _mysql_params() else "sqlite"


class _CompatConn:
    """Unified DB wrapper supporting both SQLite and MySQL (pymysql)."""

    def __init__(self, conn: Any, is_mysql: bool) -> None:
        self._conn = conn
        self.is_mysql = is_mysql

    def execute(self, sql: str, params: tuple = ()) -> Any:
        if self.is_mysql:
            cur = self._conn.cursor()
            cur.execute(sql.replace("?", "%s"), params)
            return cur
        return self._conn.execute(sql, params)

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


def _get_conn() -> _CompatConn:
    mp = _mysql_params()
    if mp:
        import pymysql  # type: ignore
        import pymysql.cursors  # type: ignore

        conn_kwargs: Dict[str, Any] = {
            "host": mp["host"],
            "port": mp["port"],
            "user": mp["user"],
            "password": mp["password"],
            "database": mp["database"],
            "charset": "utf8mb4",
            "cursorclass": pymysql.cursors.DictCursor,
            "autocommit": False,
        }
        if mp.get("ssl"):
            conn_kwargs["ssl"] = {"ssl": {}}
        conn = pymysql.connect(**conn_kwargs)
        return _CompatConn(conn, is_mysql=True)

    LICENSING_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(LICENSING_DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return _CompatConn(conn, is_mysql=False)


def init_licensing_db() -> None:
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    with _DB_LOCK:
        if _DB_INITIALIZED:
            return
        conn = _get_conn()
        try:
            if conn.is_mysql:
                stmts = [
                    """
                    CREATE TABLE IF NOT EXISTS licenses (
                        license_key VARCHAR(64) PRIMARY KEY,
                        plan VARCHAR(32) NOT NULL,
                        duration_days INT NULL,
                        is_lifetime TINYINT(1) NOT NULL DEFAULT 0,
                        status VARCHAR(24) NOT NULL DEFAULT 'unused',
                        bound_device_id VARCHAR(128) NULL,
                        activated_at BIGINT NULL,
                        expires_at BIGINT NULL,
                        note TEXT,
                        created_at BIGINT NOT NULL
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                    """,
                    """
                    CREATE TABLE IF NOT EXISTS devices (
                        device_id VARCHAR(128) PRIMARY KEY,
                        trial_used TINYINT(1) NOT NULL DEFAULT 0,
                        active_key VARCHAR(64) NULL,
                        first_seen_at BIGINT NOT NULL,
                        last_seen_at BIGINT NOT NULL
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                    """,
                    """
                    CREATE TABLE IF NOT EXISTS orders (
                        order_id VARCHAR(64) PRIMARY KEY,
                        payment_code VARCHAR(32) UNIQUE NOT NULL,
                        device_id VARCHAR(128) NOT NULL,
                        plan VARCHAR(32) NOT NULL,
                        amount_vnd INT NOT NULL,
                        status VARCHAR(24) NOT NULL DEFAULT 'pending',
                        issued_key VARCHAR(64) NULL,
                        tx_ref VARCHAR(128) NULL,
                        buyer_name VARCHAR(128) NULL,
                        buyer_contact VARCHAR(128) NULL,
                        payer_info TEXT NULL,
                        created_at BIGINT NOT NULL,
                        paid_at BIGINT NULL
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                    """,
                ]
                for s in stmts:
                    conn.execute(s)
                for col_def in (
                    "buyer_name VARCHAR(128) NULL",
                    "buyer_contact VARCHAR(128) NULL",
                    "payer_info TEXT NULL",
                ):
                    try:
                        conn.execute(f"ALTER TABLE orders ADD COLUMN {col_def}")
                    except Exception:
                        pass
            else:
                conn._conn.executescript("""
                    CREATE TABLE IF NOT EXISTS licenses (
                        license_key TEXT PRIMARY KEY,
                        plan TEXT NOT NULL,
                        duration_days INTEGER,
                        is_lifetime INTEGER NOT NULL DEFAULT 0,
                        status TEXT NOT NULL DEFAULT 'unused',
                        bound_device_id TEXT,
                        activated_at INTEGER,
                        expires_at INTEGER,
                        note TEXT DEFAULT '',
                        created_at INTEGER NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS devices (
                        device_id TEXT PRIMARY KEY,
                        trial_used INTEGER NOT NULL DEFAULT 0,
                        active_key TEXT,
                        first_seen_at INTEGER NOT NULL,
                        last_seen_at INTEGER NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS orders (
                        order_id TEXT PRIMARY KEY,
                        payment_code TEXT UNIQUE NOT NULL,
                        device_id TEXT NOT NULL,
                        plan TEXT NOT NULL,
                        amount_vnd INTEGER NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending',
                        issued_key TEXT,
                        tx_ref TEXT,
                        buyer_name TEXT DEFAULT '',
                        buyer_contact TEXT DEFAULT '',
                        payer_info TEXT DEFAULT '',
                        created_at INTEGER NOT NULL,
                        paid_at INTEGER
                    );
                    """)
                for col_def in (
                    "buyer_name TEXT DEFAULT ''",
                    "buyer_contact TEXT DEFAULT ''",
                    "payer_info TEXT DEFAULT ''",
                ):
                    try:
                        conn.execute(f"ALTER TABLE orders ADD COLUMN {col_def}")
                    except Exception:
                        pass
            conn.commit()
            _DB_INITIALIZED = True
        finally:
            conn.close()


def _generate_key_code(plan: str) -> str:
    spec = PLANS[plan]
    prefix = spec["prefix"]
    raw = secrets.token_hex(6).upper()
    return f"{prefix}-{raw[0:4]}-{raw[4:8]}-{raw[8:12]}"


def _ensure_device(conn: sqlite3.Connection, device_id: str) -> sqlite3.Row:
    now = _now_ts()
    row = conn.execute("SELECT * FROM devices WHERE device_id = ?", (device_id,)).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO devices (device_id, trial_used, active_key, first_seen_at, last_seen_at) VALUES (?, 0, NULL, ?, ?)",
            (device_id, now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM devices WHERE device_id = ?", (device_id,)).fetchone()
    else:
        conn.execute("UPDATE devices SET last_seen_at = ? WHERE device_id = ?", (now, device_id))
        conn.commit()
    return row


def get_license_status(device_id: str) -> Dict[str, Any]:
    init_licensing_db()
    clean_dev = (device_id or "").strip() or "default-browser"
    now = _now_ts()

    with _DB_LOCK:
        conn = _get_conn()
        try:
            dev = _ensure_device(conn, clean_dev)
            trial_used = bool(dev["trial_used"])
            active_key = dev["active_key"]

            if not active_key:
                return {
                    "ok": True,
                    "active": False,
                    "device_id": clean_dev,
                    "plan": None,
                    "plan_label": "Chưa kích hoạt",
                    "key": None,
                    "is_lifetime": False,
                    "expires_at": None,
                    "expires_at_text": None,
                    "days_left": 0,
                    "hours_left": 0,
                    "trial_used": trial_used,
                    "trial_eligible": not trial_used,
                    "locked_reason": (
                        "Bạn đã dùng hết 3 ngày miễn phí. Vui lòng mua gói 30 ngày (49k) hoặc Key Vĩnh viễn (499k) để tiếp tục."
                        if trial_used
                        else "Chưa kích hoạt bản quyền. Bạn có thể bấm Dùng thử 3 ngày miễn phí hoặc nhập Key."
                    ),
                }

            lic = conn.execute(
                "SELECT * FROM licenses WHERE license_key = ?", (active_key,)
            ).fetchone()
            if lic is None or lic["status"] == "revoked":
                return {
                    "ok": True,
                    "active": False,
                    "device_id": clean_dev,
                    "plan": None,
                    "plan_label": "Key đã bị thu hồi",
                    "key": active_key,
                    "is_lifetime": False,
                    "expires_at": None,
                    "expires_at_text": None,
                    "days_left": 0,
                    "hours_left": 0,
                    "trial_used": trial_used,
                    "trial_eligible": not trial_used,
                    "locked_reason": "Key bản quyền không hợp lệ hoặc đã bị thu hồi.",
                }

            plan_id = lic["plan"]
            plan_info = PLANS.get(plan_id, {"name": plan_id})
            is_lifetime = bool(lic["is_lifetime"])
            expires_at = lic["expires_at"]

            if is_lifetime:
                return {
                    "ok": True,
                    "active": True,
                    "device_id": clean_dev,
                    "plan": plan_id,
                    "plan_label": plan_info["name"],
                    "key": active_key,
                    "is_lifetime": True,
                    "expires_at": None,
                    "expires_at_text": "Vĩnh viễn",
                    "days_left": 99999,
                    "hours_left": 99999,
                    "trial_used": trial_used,
                    "trial_eligible": False,
                    "locked_reason": None,
                }

            remaining_sec = max(0, int(expires_at or 0) - now)
            is_active = remaining_sec > 0
            days_left = remaining_sec // 86400
            hours_left = (remaining_sec % 86400) // 3600
            if not is_active and lic["status"] != "expired":
                conn.execute(
                    "UPDATE licenses SET status = 'expired' WHERE license_key = ?", (active_key,)
                )
                conn.commit()

            return {
                "ok": True,
                "active": is_active,
                "device_id": clean_dev,
                "plan": plan_id,
                "plan_label": plan_info["name"],
                "key": active_key,
                "is_lifetime": False,
                "expires_at": expires_at,
                "expires_at_text": _iso_from_ts(expires_at),
                "days_left": days_left,
                "hours_left": hours_left,
                "trial_used": trial_used,
                "trial_eligible": False,
                "locked_reason": (
                    None
                    if is_active
                    else f"Gói {plan_info['name']} đã hết hạn. Vui lòng mua gói 30 ngày (49k) hoặc Key Vĩnh viễn (499k) để tiếp tục."
                ),
            }
        finally:
            conn.close()


def start_free_trial(device_id: str) -> Dict[str, Any]:
    init_licensing_db()
    clean_dev = (device_id or "").strip()
    if not clean_dev:
        raise ValueError("Thiếu device_id để kích hoạt dùng thử.")

    now = _now_ts()
    expires_at = now + 3 * 86400
    with _DB_LOCK:
        conn = _get_conn()
        try:
            dev = _ensure_device(conn, clean_dev)
            if int(dev["trial_used"]) == 1:
                raise PermissionError(
                    "Thiết bị này đã sử dụng lượt dùng thử 3 ngày miễn phí trước đó. Vui lòng mua gói 30 ngày (49k) hoặc Key Vĩnh viễn (499k)."
                )
            key = _generate_key_code("trial_3d")
            conn.execute(
                """
                INSERT INTO licenses (license_key, plan, duration_days, is_lifetime, status, bound_device_id, activated_at, expires_at, note, created_at)
                VALUES (?, 'trial_3d', 3, 0, 'active', ?, ?, ?, 'Auto 3-day free trial', ?)
                """,
                (key, clean_dev, now, expires_at, now),
            )
            conn.execute(
                "UPDATE devices SET trial_used = 1, active_key = ?, last_seen_at = ? WHERE device_id = ?",
                (key, now, clean_dev),
            )
            conn.commit()
        finally:
            conn.close()
    return get_license_status(clean_dev)


def activate_license_key(device_id: str, raw_key: str) -> Dict[str, Any]:
    init_licensing_db()
    clean_dev = (device_id or "").strip()
    key = (raw_key or "").strip().upper()
    if not clean_dev:
        raise ValueError("Thiếu device_id.")
    if not key:
        raise ValueError("Vui lòng nhập mã License Key.")

    now = _now_ts()
    with _DB_LOCK:
        conn = _get_conn()
        try:
            dev = _ensure_device(conn, clean_dev)
            lic = conn.execute("SELECT * FROM licenses WHERE license_key = ?", (key,)).fetchone()
            if lic is None:
                raise ValueError("Mã Key không tồn tại. Vui lòng kiểm tra lại.")
            if lic["status"] == "revoked":
                raise PermissionError("Mã Key này đã bị khóa/thu hồi.")

            if dev["active_key"] == key and lic["status"] == "active":
                if bool(lic["is_lifetime"]) or (lic["expires_at"] and int(lic["expires_at"]) > now):
                    raise ValueError("Mã Key này đang được kích hoạt trên thiết bị của bạn rồi.")

            plan = lic["plan"]
            if (
                plan in ("trial_3d", "trial_7d")
                and int(dev["trial_used"]) == 1
                and lic["bound_device_id"] != clean_dev
            ):
                raise PermissionError(
                    "Thiết bị này đã hết lượt dùng thử 3 ngày miễn phí, không thể nhập thêm key dùng thử."
                )

            bound = lic["bound_device_id"]
            if bound and bound != clean_dev:
                raise PermissionError("Mã Key này đã được kích hoạt trên một thiết bị khác.")

            is_lifetime = bool(lic["is_lifetime"])
            activated_at = lic["activated_at"] or now
            expires_at = lic["expires_at"]
            is_brand_new_key = lic["status"] == "unused" and not lic["activated_at"]

            # Check if device already has an active license to stack days onto
            cur_active_key = dev["active_key"]
            if cur_active_key and cur_active_key != key:
                cur_lic = conn.execute(
                    "SELECT * FROM licenses WHERE license_key = ?", (cur_active_key,)
                ).fetchone()
                if cur_lic and cur_lic["status"] == "active":
                    if bool(cur_lic["is_lifetime"]) and not is_lifetime:
                        raise PermissionError("Thiết bị này đã kích hoạt Key Vĩnh viễn rồi.")
                    if (
                        is_brand_new_key
                        and not is_lifetime
                        and cur_lic["plan"] != "trial_3d"
                        and cur_lic["expires_at"]
                        and int(cur_lic["expires_at"]) > now
                    ):
                        days = int(
                            lic["duration_days"] or PLANS.get(plan, {}).get("duration_days") or 30
                        )
                        expires_at = int(cur_lic["expires_at"]) + days * 86400
                        old_note = (cur_lic["note"] or "").strip()
                        merged_note = f"{old_note} (Gộp sang {key})".strip()
                        conn.execute(
                            "UPDATE licenses SET status = 'expired', note = ? WHERE license_key = ?",
                            (merged_note, cur_active_key),
                        )

            if not is_lifetime and not expires_at:
                days = int(lic["duration_days"] or PLANS.get(plan, {}).get("duration_days") or 30)
                expires_at = now + days * 86400

            if not is_lifetime and expires_at and int(expires_at) <= now:
                conn.execute("UPDATE licenses SET status = 'expired' WHERE license_key = ?", (key,))
                conn.commit()
                raise PermissionError("Mã Key này đã hết hạn sử dụng.")

            conn.execute(
                """
                UPDATE licenses
                SET status = 'active', bound_device_id = ?, activated_at = ?, expires_at = ?
                WHERE license_key = ?
                """,
                (clean_dev, activated_at, expires_at, key),
            )
            trial_flag = (
                1 if (int(dev["trial_used"]) == 1 or plan in ("trial_3d", "trial_7d")) else 0
            )
            conn.execute(
                "UPDATE devices SET active_key = ?, trial_used = ?, last_seen_at = ? WHERE device_id = ?",
                (key, trial_flag, now, clean_dev),
            )
            conn.commit()
        finally:
            conn.close()
    return get_license_status(clean_dev)


def update_license_key(
    raw_key: str,
    note: Optional[str] = None,
    status: Optional[str] = None,
    unbind_device: bool = False,
) -> Dict[str, Any]:
    """Edit note/status or unbind a license key from its device."""
    init_licensing_db()
    key = (raw_key or "").strip().upper()
    if not key:
        raise ValueError("Thiếu mã License Key.")

    with _DB_LOCK:
        conn = _get_conn()
        try:
            lic = conn.execute("SELECT * FROM licenses WHERE license_key = ?", (key,)).fetchone()
            if lic is None:
                raise ValueError("Không tìm thấy License Key này.")

            new_note = lic["note"] if note is None else note.strip()
            new_status = lic["status"] if not status else status.strip()
            if new_status not in ("unused", "active", "expired", "revoked"):
                raise ValueError("Trạng thái không hợp lệ.")

            new_bound = lic["bound_device_id"]
            if unbind_device:
                if new_bound:
                    conn.execute(
                        "UPDATE devices SET active_key = NULL WHERE device_id = ? AND active_key = ?",
                        (new_bound, key),
                    )
                new_bound = None
                if new_status == "active" and not status:
                    new_status = "unused"

            conn.execute(
                "UPDATE licenses SET note = ?, status = ?, bound_device_id = ? WHERE license_key = ?",
                (new_note, new_status, new_bound, key),
            )
            conn.commit()
            return {
                "ok": True,
                "license_key": key,
                "note": new_note,
                "status": new_status,
                "bound_device_id": new_bound,
            }
        finally:
            conn.close()


def delete_license_key(raw_key: str) -> Dict[str, Any]:
    """Delete a license key permanently from database."""
    init_licensing_db()
    key = (raw_key or "").strip().upper()
    if not key:
        raise ValueError("Thiếu mã License Key.")

    with _DB_LOCK:
        conn = _get_conn()
        try:
            cur = conn.execute("DELETE FROM licenses WHERE license_key = ?", (key,))
            conn.execute("UPDATE devices SET active_key = NULL WHERE active_key = ?", (key,))
            conn.commit()
            if cur.rowcount == 0:
                raise ValueError("Không tìm thấy License Key để xoá.")
            return {"ok": True, "deleted_key": key}
        finally:
            conn.close()


def extend_license_key(
    raw_key: str, add_days: int = 30, make_lifetime: bool = False
) -> Dict[str, Any]:
    """Extend an existing license key by add_days or upgrade it to lifetime."""
    init_licensing_db()
    key = (raw_key or "").strip().upper()
    if not key:
        raise ValueError("Thiếu mã License Key cần gia hạn.")
    now = _now_ts()

    with _DB_LOCK:
        conn = _get_conn()
        try:
            lic = conn.execute("SELECT * FROM licenses WHERE license_key = ?", (key,)).fetchone()
            if lic is None:
                raise ValueError("Không tìm thấy License Key này.")

            if make_lifetime:
                conn.execute(
                    """
                    UPDATE licenses
                    SET plan = 'lifetime', duration_days = NULL, is_lifetime = 1, expires_at = NULL, status = 'active'
                    WHERE license_key = ?
                    """,
                    (key,),
                )
            else:
                days = max(1, int(add_days))
                base_ts = max(now, int(lic["expires_at"] or 0))
                new_exp = base_ts + days * 86400
                new_status = "active" if lic["bound_device_id"] else "unused"
                new_plan = "rent_30d" if lic["plan"] in ("trial_3d", "trial_7d") else lic["plan"]
                conn.execute(
                    """
                    UPDATE licenses
                    SET plan = ?, is_lifetime = 0, expires_at = ?, status = ?
                    WHERE license_key = ?
                    """,
                    (new_plan, new_exp, new_status, key),
                )
            conn.commit()
            updated = conn.execute("SELECT * FROM licenses WHERE license_key = ?", (key,)).fetchone()
            return {
                "ok": True,
                "license_key": updated["license_key"],
                "plan": updated["plan"],
                "is_lifetime": bool(updated["is_lifetime"]),
                "status": updated["status"],
                "expires_at_text": (
                    "Vĩnh viễn" if updated["is_lifetime"] else _iso_from_ts(updated["expires_at"])
                ),
            }
        finally:
            conn.close()


def generate_keys(plan: str, count: int = 1, note: str = "") -> List[Dict[str, Any]]:
    init_licensing_db()
    if plan not in PLANS:
        raise ValueError(f"Gói không hợp lệ: {plan}. Chỉ hỗ trợ: {', '.join(PLANS.keys())}")
    spec = PLANS[plan]
    qty = max(1, min(50, int(count)))
    now = _now_ts()
    created: List[Dict[str, Any]] = []

    with _DB_LOCK:
        conn = _get_conn()
        try:
            for _ in range(qty):
                key = _generate_key_code(plan)
                conn.execute(
                    """
                    INSERT INTO licenses (license_key, plan, duration_days, is_lifetime, status, bound_device_id, activated_at, expires_at, note, created_at)
                    VALUES (?, ?, ?, ?, 'unused', NULL, NULL, NULL, ?, ?)
                    """,
                    (
                        key,
                        plan,
                        spec["duration_days"],
                        1 if spec["is_lifetime"] else 0,
                        (note or "").strip(),
                        now,
                    ),
                )
                created.append(
                    {
                        "license_key": key,
                        "plan": plan,
                        "plan_name": spec["name"],
                        "duration_days": spec["duration_days"],
                        "is_lifetime": spec["is_lifetime"],
                        "status": "unused",
                    }
                )
            conn.commit()
        finally:
            conn.close()
    return created


def list_all_keys(limit: int = 50) -> List[Dict[str, Any]]:
    init_licensing_db()
    with _DB_LOCK:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM licenses ORDER BY created_at DESC LIMIT ?",
                (max(1, min(200, int(limit))),),
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "license_key": r["license_key"],
                        "plan": r["plan"],
                        "plan_name": PLANS.get(r["plan"], {}).get("name", r["plan"]),
                        "is_lifetime": bool(r["is_lifetime"]),
                        "status": r["status"],
                        "bound_device_id": r["bound_device_id"],
                        "expires_at_text": (
                            "Vĩnh viễn" if r["is_lifetime"] else _iso_from_ts(r["expires_at"])
                        ),
                        "note": r["note"],
                        "created_at_text": _iso_from_ts(r["created_at"]),
                    }
                )
            return out
        finally:
            conn.close()


def create_payment_order(
    device_id: str,
    plan: str,
    bank_cfg: Optional[Dict[str, Any]] = None,
    buyer_name: str = "",
    buyer_contact: str = "",
) -> Dict[str, Any]:
    init_licensing_db()
    clean_dev = (device_id or "").strip() or "default-browser"
    if plan not in ("rent_30d", "lifetime"):
        raise ValueError("Chỉ hỗ trợ thanh toán gói 'rent_30d' (49k) hoặc 'lifetime' (499k).")

    spec = PLANS[plan]
    amount = int(spec["price_vnd"])
    now = _now_ts()
    order_id = f"ord_{secrets.token_hex(6)}"
    payment_code = f"TVM{secrets.token_hex(3).upper()}"
    b_name = (buyer_name or "").strip()
    b_contact = (buyer_contact or "").strip()

    with _DB_LOCK:
        conn = _get_conn()
        try:
            if conn.is_mysql:
                conn.execute(
                    "INSERT IGNORE INTO devices (device_id, trial_used, active_key, first_seen_at, last_seen_at) VALUES (?, 0, NULL, ?, ?)",
                    (clean_dev, now, now),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO devices (device_id, trial_used, active_key, first_seen_at, last_seen_at) VALUES (?, 0, NULL, ?, ?)",
                    (clean_dev, now, now),
                )
            conn.execute(
                """
                INSERT INTO orders (order_id, payment_code, device_id, plan, amount_vnd, status, issued_key, tx_ref, buyer_name, buyer_contact, payer_info, created_at, paid_at)
                VALUES (?, ?, ?, ?, ?, 'pending', NULL, NULL, ?, ?, '', ?, NULL)
                """,
                (order_id, payment_code, clean_dev, plan, amount, b_name, b_contact, now),
            )
            conn.commit()
        finally:
            conn.close()

    return _format_order_response(
        order_id=order_id,
        payment_code=payment_code,
        device_id=clean_dev,
        plan=plan,
        amount=amount,
        status="pending",
        issued_key=None,
        created_at=now,
        paid_at=None,
        bank_cfg=bank_cfg,
        buyer_name=b_name,
        buyer_contact=b_contact,
    )


def _format_order_response(
    order_id: str,
    payment_code: str,
    device_id: str,
    plan: str,
    amount: int,
    status: str,
    issued_key: Optional[str],
    created_at: int,
    paid_at: Optional[int],
    bank_cfg: Optional[Dict[str, Any]] = None,
    tx_ref: Optional[str] = None,
    buyer_name: Optional[str] = None,
    buyer_contact: Optional[str] = None,
    payer_info: Optional[str] = None,
) -> Dict[str, Any]:
    cfg = bank_cfg or {}
    bank_id = str(cfg.get("payment_bank_id") or os.environ.get("PAYMENT_BANK_ID") or "ICB").strip()
    bank_account = str(
        cfg.get("payment_bank_account") or os.environ.get("PAYMENT_BANK_ACCOUNT") or "104876222218"
    ).strip()
    bank_owner = str(
        cfg.get("payment_bank_owner") or os.environ.get("PAYMENT_BANK_OWNER") or "HO DANG KHAI"
    ).strip()
    qr_url = (
        f"https://img.vietqr.io/image/{urllib.parse.quote(bank_id)}-{urllib.parse.quote(bank_account)}-compact2.png"
        f"?amount={amount}&addInfo={urllib.parse.quote(payment_code)}&accountName={urllib.parse.quote(bank_owner)}"
    )
    return {
        "ok": True,
        "order_id": order_id,
        "payment_code": payment_code,
        "device_id": device_id,
        "plan": plan,
        "plan_name": PLANS[plan]["name"],
        "amount_vnd": amount,
        "status": status,
        "issued_key": issued_key,
        "tx_ref": tx_ref or "",
        "buyer_name": buyer_name or "",
        "buyer_contact": buyer_contact or "",
        "payer_info": payer_info or "",
        "created_at_text": _iso_from_ts(created_at),
        "paid_at_text": _iso_from_ts(paid_at),
        "bank": {
            "bank_id": bank_id,
            "account_no": bank_account,
            "account_name": bank_owner,
            "transfer_content": payment_code,
            "qr_url": qr_url,
        },
    }


def get_order_status(order_id: str, bank_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    init_licensing_db()
    with _DB_LOCK:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM orders WHERE order_id = ? OR payment_code = ?",
                (order_id, order_id),
            ).fetchone()
            if row is None:
                raise ValueError("Không tìm thấy đơn hàng.")
            return _format_order_response(
                order_id=row["order_id"],
                payment_code=row["payment_code"],
                device_id=row["device_id"],
                plan=row["plan"],
                amount=int(row["amount_vnd"]),
                status=row["status"],
                issued_key=row["issued_key"],
                created_at=int(row["created_at"]),
                paid_at=row["paid_at"],
                bank_cfg=bank_cfg,
                tx_ref=row["tx_ref"],
                buyer_name=row["buyer_name"],
                buyer_contact=row["buyer_contact"],
                payer_info=row["payer_info"],
            )
        finally:
            conn.close()


def confirm_payment_order(
    order_id_or_code: str,
    tx_ref: str = "",
    bank_cfg: Optional[Dict[str, Any]] = None,
    payer_info: str = "",
) -> Dict[str, Any]:
    """Mark order paid, generate a license key, and auto-activate it for the buyer's device_id."""
    init_licensing_db()
    now = _now_ts()
    with _DB_LOCK:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM orders WHERE order_id = ? OR payment_code = ?",
                (order_id_or_code.strip(), order_id_or_code.strip().upper()),
            ).fetchone()
            if row is None:
                raise ValueError("Không tìm thấy đơn hàng cần xác nhận.")
            if row["status"] == "paid" and row["issued_key"]:
                return _format_order_response(
                    order_id=row["order_id"],
                    payment_code=row["payment_code"],
                    device_id=row["device_id"],
                    plan=row["plan"],
                    amount=int(row["amount_vnd"]),
                    status="paid",
                    issued_key=row["issued_key"],
                    created_at=int(row["created_at"]),
                    paid_at=row["paid_at"],
                    bank_cfg=bank_cfg,
                    tx_ref=row["tx_ref"],
                    buyer_name=row["buyer_name"],
                    buyer_contact=row["buyer_contact"],
                    payer_info=row["payer_info"],
                )

            plan = row["plan"]
            spec = PLANS[plan]
            device_id = row["device_id"]
            key = _generate_key_code(plan)
            dev_row = _ensure_device(conn, device_id)
            expires_at = None if spec["is_lifetime"] else (now + int(spec["duration_days"]) * 86400)
            if not spec["is_lifetime"] and dev_row["active_key"]:
                cur_lic = conn.execute(
                    "SELECT * FROM licenses WHERE license_key = ?", (dev_row["active_key"],)
                ).fetchone()
                if (
                    cur_lic
                    and cur_lic["status"] == "active"
                    and not bool(cur_lic["is_lifetime"])
                    and cur_lic["plan"] != "trial_3d"
                    and cur_lic["expires_at"]
                    and int(cur_lic["expires_at"]) > now
                ):
                    expires_at = int(cur_lic["expires_at"]) + int(spec["duration_days"]) * 86400
                    old_note = (cur_lic["note"] or "").strip()
                    merged_note = f"{old_note} (Gộp sang {key})".strip()
                    conn.execute(
                        "UPDATE licenses SET status = 'expired', note = ? WHERE license_key = ?",
                        (merged_note, dev_row["active_key"]),
                    )
            note_parts = [
                p for p in [row["buyer_name"], row["buyer_contact"], f"Order {row['order_id']}"] if p
            ]

            conn.execute(
                """
                INSERT INTO licenses (license_key, plan, duration_days, is_lifetime, status, bound_device_id, activated_at, expires_at, note, created_at)
                VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    plan,
                    spec["duration_days"],
                    1 if spec["is_lifetime"] else 0,
                    device_id,
                    now,
                    expires_at,
                    " · ".join(note_parts),
                    now,
                ),
            )
            _ensure_device(conn, device_id)
            conn.execute(
                "UPDATE devices SET active_key = ?, last_seen_at = ? WHERE device_id = ?",
                (key, now, device_id),
            )
            conn.execute(
                "UPDATE orders SET status = 'paid', issued_key = ?, tx_ref = ?, payer_info = ?, paid_at = ? WHERE order_id = ?",
                (
                    key,
                    (tx_ref or "manual-confirm").strip(),
                    (payer_info or "").strip(),
                    now,
                    row["order_id"],
                ),
            )
            conn.commit()
        finally:
            conn.close()

    return get_order_status(row["order_id"], bank_cfg=bank_cfg)


def list_recent_orders(
    limit: int = 30, bank_cfg: Optional[Dict[str, Any]] = None
) -> List[Dict[str, Any]]:
    init_licensing_db()
    with _DB_LOCK:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM orders ORDER BY created_at DESC LIMIT ?",
                (max(1, min(100, int(limit))),),
            ).fetchall()
            return [
                _format_order_response(
                    order_id=r["order_id"],
                    payment_code=r["payment_code"],
                    device_id=r["device_id"],
                    plan=r["plan"],
                    amount=int(r["amount_vnd"]),
                    status=r["status"],
                    issued_key=r["issued_key"],
                    created_at=int(r["created_at"]),
                    paid_at=r["paid_at"],
                    bank_cfg=bank_cfg,
                    tx_ref=r["tx_ref"],
                    buyer_name=r["buyer_name"],
                    buyer_contact=r["buyer_contact"],
                    payer_info=r["payer_info"],
                )
                for r in rows
            ]
        finally:
            conn.close()


def delete_payment_order(order_id: str = "", pending_only: bool = False) -> Dict[str, Any]:
    init_licensing_db()
    with _DB_LOCK:
        conn = _get_conn()
        try:
            if pending_only:
                cur = conn.execute("DELETE FROM orders WHERE status != 'paid'")
                conn.commit()
                return {"ok": True, "deleted": int(getattr(cur, "rowcount", 0) or 0)}
            oid = (order_id or "").strip()
            if not oid:
                raise ValueError("Thiếu order_id để xoá.")
            cur = conn.execute("DELETE FROM orders WHERE order_id = ?", (oid,))
            conn.commit()
            return {"ok": True, "deleted": int(getattr(cur, "rowcount", 0) or 0)}
        finally:
            conn.close()


def handle_payment_webhook(
    payload: Dict[str, Any], bank_cfg: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Compatible with SePay / Casso / PayOS-style bank transfer webhooks."""
    import re

    content = str(
        payload.get("content")
        or payload.get("description")
        or payload.get("transferContent")
        or payload.get("addInfo")
        or ""
    ).upper()
    amount = int(float(payload.get("transferAmount") or payload.get("amount") or 0))
    tx_ref = str(
        payload.get("referenceCode")
        or payload.get("id")
        or payload.get("transactionId")
        or "webhook"
    )
    gateway = str(payload.get("gateway") or payload.get("bankName") or "")
    counter_acc = str(payload.get("counterAccountNumber") or payload.get("accountNumber") or "")
    counter_name = str(payload.get("counterAccountName") or payload.get("senderName") or "")
    tx_date = str(payload.get("transactionDate") or payload.get("when") or "")
    payer_bits = [x for x in [counter_name, counter_acc, gateway, tx_date, content] if x]
    payer_info = " | ".join(payer_bits)

    m = re.search(r"TVM[A-Z0-9]{6}", content)
    if not m:
        raise ValueError("Không tìm thấy mã đơn hàng (TVM...) trong nội dung chuyển khoản.")
    payment_code = m.group(0)

    order = get_order_status(payment_code, bank_cfg=bank_cfg)
    if amount > 0 and amount < int(order["amount_vnd"]):
        raise ValueError(
            f"Số tiền chuyển ({amount:,}đ) nhỏ hơn giá trị đơn hàng ({order['amount_vnd']:,}đ)."
        )

    return confirm_payment_order(
        payment_code, tx_ref=tx_ref, bank_cfg=bank_cfg, payer_info=payer_info
    )
