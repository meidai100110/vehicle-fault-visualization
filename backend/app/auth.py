"""用户认证与管理模块。用 SQLite 本地存储用户信息。"""
import os
import sqlite3
import hashlib
import secrets
import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional
from fastapi import Request, HTTPException
from passlib.hash import bcrypt as bcrypt_hash
import time as _time

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent.parent / "users.db"
TOKEN_EXPIRE_HOURS = 24
MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


def _get_db():
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")   # 允许并发读写，避免多用户时锁冲突
    conn.execute("PRAGMA synchronous=NORMAL") # WAL 模式下性能与安全的平衡点
    return conn


def _next_user_id(conn, role: str) -> str:
    """按角色生成下一个用户ID，格式 admin001 / user001。"""
    prefix = "admin" if role == "admin" else "user"
    rows = conn.execute("SELECT id FROM users WHERE id LIKE ?", (f"{prefix}%",)).fetchall()
    nums = []
    for r in rows:
        try:
            nums.append(int(r["id"][len(prefix):]))
        except (ValueError, IndexError):
            pass
    return f"{prefix}{max(nums, default=0) + 1:03d}"


def init_db():
    """初始化用户表。首次运行自动创建管理员账号。旧 INTEGER id 表自动迁移。

    ⚠️ 注意：检测到旧 INTEGER id 表时会执行 DROP TABLE 重建（当前折中方案），
    这会**清空所有用户账号与 session 数据**。生产环境版本升级前请务必先备份
    users/sessions 表。真做 ALTER TABLE 迁移涉及数据兼容性验证，风险较大，
    暂缓到下次真升级时再仔细做。
    """
    conn = _get_db()

    # 检测旧 INTEGER id 表并自动迁移（删除重建）
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
    if cur.fetchone():
        col_info = conn.execute("PRAGMA table_info(users)").fetchall()
        id_col = next((c for c in col_info if c["name"] == "id"), None)
        if id_col and "INT" in str(id_col["type"]).upper():
            # ⚠️ 危险操作：会清空 users/sessions 全部数据，升级前必须备份
            logger.warning("检测到旧 INTEGER id 表，将执行 DROP TABLE 重建（会清空所有用户数据！），开始迁移为 TEXT id 格式")
            conn.execute("DROP TABLE IF EXISTS users")
            conn.execute("DROP TABLE IF EXISTS sessions")
            conn.commit()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY NOT NULL,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL,
            last_login TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            login_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            must_change_password INTEGER NOT NULL DEFAULT 1
        )
    """)
    # 旧表迁移：自动补充 must_change_password 列
    existing_cols = [r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
    if "must_change_password" not in existing_cols:
        conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            client_ip TEXT NOT NULL DEFAULT ''
        )
    """)
    # 旧表迁移：自动补充 client_ip 列
    sess_cols = [r["name"] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
    if "client_ip" not in sess_cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN client_ip TEXT NOT NULL DEFAULT ''")
    conn.commit()

    cur = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin'")
    if cur.fetchone()[0] == 0:
        _create_user_internal(conn, "admin", "admin123", "admin")
        logger.info("已创建默认管理员账号: admin / admin123（请尽快修改密码）")
    conn.close()


def _hash_password(password: str) -> str:
    return bcrypt_hash.hash(password)


def _verify_password(password: str, password_hash: str) -> bool:
    # 兼容旧 sha256:salt 格式，透明升级
    if ':' in password_hash and not password_hash.startswith('$2'):
        try:
            salt, h = password_hash.split(':', 1)
            import hashlib, secrets as _s
            return hashlib.sha256((salt + password).encode()).hexdigest() == h
        except Exception:
            return False
    try:
        return bcrypt_hash.verify(password, password_hash)
    except Exception:
        return False


def _create_user_internal(conn, username: str, password: str, role: str = "user"):
    new_id = _next_user_id(conn, role)
    conn.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at, must_change_password) VALUES (?, ?, ?, ?, ?, 1)",
        (new_id, username, _hash_password(password), role, datetime.now().isoformat())
    )
    conn.commit()


def login(username: str, password: str, client_ip: str = "") -> Optional[dict]:
    """验证登录，返回 {token, ...} 或 None 或 {"error": "locked", ...}。"""
    try:
        conn = _get_db()
    except Exception as e:
        logger.error("login: DB open failed: %s", e)
        return None

    try:
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()

        if not row:
            _time.sleep(0.1)  # 防账号枚举：与密码错误响应时间一致
            return None

        if not row["is_active"]:
            _time.sleep(0.1)  # 防账号枚举：与「用户不存在」响应时间对齐
            return None

        now = datetime.now()

        # 锁定检查
        if row["locked_until"]:
            if datetime.fromisoformat(row["locked_until"]) > now:
                locked_until = datetime.fromisoformat(row["locked_until"])
                remaining = int((locked_until - now).total_seconds() / 60) + 1
                return {"error": "locked", "remaining_minutes": remaining}
            conn.execute("UPDATE users SET login_attempts=0, locked_until=NULL WHERE id=?", (row["id"],))
            conn.commit()

        # 密码验证
        if not _verify_password(password, row["password_hash"]):
            attempts = row["login_attempts"] + 1
            if attempts >= MAX_LOGIN_ATTEMPTS:
                locked = (now + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
                conn.execute("UPDATE users SET login_attempts=?, locked_until=? WHERE id=?",
                             (attempts, locked, row["id"]))
            else:
                conn.execute("UPDATE users SET login_attempts=? WHERE id=?", (attempts, row["id"]))
            conn.commit()
            return None

        # 旧 SHA256 格式透明升级为 bcrypt —— 与登录成功的 UPDATE 一起放进事务
        try:
            conn.execute("BEGIN IMMEDIATE")
            if ':' in row["password_hash"] and not row["password_hash"].startswith('$2'):
                conn.execute("UPDATE users SET password_hash=? WHERE id=?",
                             (_hash_password(password), row["id"]))

            # 登录成功，重置失败计数
            conn.execute("UPDATE users SET login_attempts=0, locked_until=NULL, last_login=? WHERE id=?",
                         (now.isoformat(), row["id"]))

            # 清理该账号所有旧 session（含过期和未过期）
            # 新设备登录时直接踢掉旧设备，无需用户手动处理
            conn.execute("DELETE FROM sessions WHERE username=?", (username,))

            token = secrets.token_urlsafe(32)
            expires = (now + timedelta(hours=TOKEN_EXPIRE_HOURS)).isoformat()
            conn.execute(
                "INSERT INTO sessions (token, username, created_at, expires_at, client_ip) VALUES (?, ?, ?, ?, ?)",
                (token, username, now.isoformat(), expires, client_ip)
            )
            conn.commit()
            return {
                "token": token,
                "username": username,
                "role": row["role"],
                "expires_at": expires,
                "must_change_password": bool(row["must_change_password"]),
            }
        except Exception as tx_err:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error("login transaction failed for '%s': %s", username, tx_err)
            try:
                conn.close()
            except Exception:
                pass
            return None
        finally:
            try:
                conn.close()
            except Exception:
                pass
    except Exception as e:
        logger.error("login error for '%s': %s", username, e)
        try:
            conn.close()
        except Exception:
            pass
        return None


def verify_token(token: str) -> Optional[dict]:
    """验证 token，返回 {username, role, must_change_password} 或 None。"""
    if not token:
        return None
    try:
        conn = _get_db()
        row = conn.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
        if not row:
            conn.close()
            return None
        if datetime.fromisoformat(row["expires_at"]) < datetime.now():
            conn.execute("DELETE FROM sessions WHERE token=?", (token,))
            conn.commit()
            conn.close()
            return None
        user = conn.execute(
            "SELECT username, role, is_active, must_change_password FROM users WHERE username=?",
            (row["username"],)
        ).fetchone()
        conn.close()
        if not user or not user["is_active"]:
            return None
        return {
            "username": user["username"],
            "role": user["role"],
            "must_change_password": bool(user["must_change_password"]),
        }
    except Exception as e:
        logger.error("verify_token error: %s", e)
        return None


def logout(token: str):
    conn = _get_db()
    conn.execute("DELETE FROM sessions WHERE token=?", (token,))
    conn.commit()
    conn.close()


def change_password(username: str, old_password: str, new_password: str) -> dict:
    """修改密码。返回 {ok: bool, msg: str}。"""
    if len(new_password) < 6:
        return {"ok": False, "msg": "新密码至少 6 位"}
    try:
        conn = _get_db()
    except Exception as e:
        logger.error("change_password: DB open failed: %s", e)
        return {"ok": False, "msg": "数据库连接失败"}

    try:
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row:
            conn.close()
            return {"ok": False, "msg": "用户不存在"}
        # 首次修改（must_change_password=1）不校验旧密码
        if row["must_change_password"] == 0:
            if not _verify_password(old_password, row["password_hash"]):
                conn.close()
                return {"ok": False, "msg": "旧密码错误"}
        if _verify_password(new_password, row["password_hash"]):
            conn.close()
            return {"ok": False, "msg": "新密码不能与旧密码相同"}

        # 密码校验（bcrypt 慢操作）在事务外完成，避免拉长写锁。
        # 仅把 UPDATE users + DELETE sessions 两步放进 BEGIN IMMEDIATE 事务，
        # 保证要么同时成功要么同时回滚（与 login 一致的模式）。
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE users SET password_hash=?, must_change_password=0 WHERE username=?",
                (_hash_password(new_password), username)
            )
            # 密码修改后清除所有旧 session，强制重新登录
            conn.execute("DELETE FROM sessions WHERE username=?", (username,))
            conn.commit()
            return {"ok": True, "msg": "密码修改成功，请重新登录"}
        except Exception as tx_err:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error("change_password transaction failed for '%s': %s", username, tx_err)
            try:
                conn.close()
            except Exception:
                pass
            return {"ok": False, "msg": f"密码修改失败：{tx_err}"}
        finally:
            try:
                conn.close()
            except Exception:
                pass
    except Exception as e:
        logger.error("change_password error for '%s': %s", username, e)
        try:
            conn.close()
        except Exception:
            pass
        return {"ok": False, "msg": f"密码修改失败：{e}"}


def get_current_user(request: Request) -> dict:
    """从请求中提取当前用户。失败抛 401。"""
    token = request.cookies.get("token") or request.headers.get("X-Token")
    user = verify_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="未登录或登录已过期")
    # 首次登录未改密：仅允许访问白名单端点，其余端点一律 403
    # 防止绕过前端弹窗直接调 /api/stats/* 或 /admin
    # 白名单与 main.py::security_middleware 保持一致
    _mcp_whitelist = ("/auth/change-password", "/auth/me", "/auth/logout")
    if user.get("must_change_password") and request.url.path not in _mcp_whitelist:
        raise HTTPException(
            status_code=403,
            detail="请先修改初始密码",
            headers={"X-Must-Change-Password": "1"},
        )
    return user


def require_admin(request: Request) -> dict:
    """要求管理员权限。"""
    user = get_current_user(request)
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


# ── 管理员操作 ──

def list_users() -> list:
    conn = _get_db()
    rows = conn.execute("SELECT id, username, role, created_at, last_login, is_active FROM users ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_user(username: str, password: str, role: str = "user") -> bool:
    try:
        conn = _get_db()
        _create_user_internal(conn, username, password, role)
        conn.close()
        return True
    except sqlite3.IntegrityError:
        return False


def update_user(user_id: str, password: str = None, role: str = None, is_active: int = None) -> bool:
    conn = _get_db()
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not row:
        conn.close()
        return False
    if password:
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (_hash_password(password), user_id))
        # 改密后清除所有旧 session，强制重新登录
        conn.execute("DELETE FROM sessions WHERE username=?", (row["username"],))
    if role:
        conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
    if is_active is not None:
        conn.execute("UPDATE users SET is_active=? WHERE id=?", (is_active, user_id))
        # 解禁账号时清空锁定状态，避免「解禁后仍显示 locked_until 残留」
        if is_active == 1:
            conn.execute("UPDATE users SET login_attempts=0, locked_until=NULL WHERE id=?", (user_id,))
    conn.commit()
    conn.close()
    return True


def delete_user(user_id: str) -> bool:
    conn = _get_db()
    row = conn.execute("SELECT role, username FROM users WHERE id=?", (user_id,)).fetchone()
    if not row:
        conn.close()
        return False
    if row["role"] == "admin":
        admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
        if admin_count <= 1:
            conn.close()
            return False
    conn.execute("DELETE FROM users WHERE id=?", (user_id,))
    conn.execute("DELETE FROM sessions WHERE username=?", (row["username"],))
    conn.commit()
    conn.close()
    return True
