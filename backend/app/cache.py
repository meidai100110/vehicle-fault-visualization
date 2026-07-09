"""
内存级查询结果缓存。
相同参数的接口在 TTL 内直接返回缓存，不再触发数据库查询。
TTL 默认 60 秒，适配 5 分钟自动刷新（刷新时缓存已过期）。
"""
import time
import hashlib
import json
import threading
from typing import Any, Optional

_cache: dict = {}
_lock = threading.Lock()

CACHE_TTL = 60   # 秒；按需可在调用时覆盖


def _make_key(namespace: str, params: dict) -> str:
    raw = json.dumps(params, sort_keys=True, default=str)
    return hashlib.md5(f"{namespace}:{raw}".encode()).hexdigest()


def cache_get(namespace: str, params: dict) -> Optional[Any]:
    key = _make_key(namespace, params)
    with _lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if time.time() > expires_at:
            del _cache[key]
            return None
        return value


def cache_set(namespace: str, params: dict, value: Any, ttl: int = CACHE_TTL):
    key = _make_key(namespace, params)
    with _lock:
        _cache[key] = (value, time.time() + ttl)
        # 超过 500 条时清理过期条目，防止内存无限增长
        if len(_cache) > 500:
            now = time.time()
            for k in [k for k, (_, exp) in list(_cache.items()) if exp < now]:
                del _cache[k]


def cache_clear():
    with _lock:
        _cache.clear()
