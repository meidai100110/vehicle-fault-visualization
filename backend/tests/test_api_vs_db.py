# -*- coding: utf-8 -*-
# API vs 数据库直查一致性测试
# 运行: PYTHONUTF8=1 python -m tests.test_api_vs_db  (在 backend 目录下)
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pymysql
import requests
import json

# ── 数据库连接参数（从 .env 读取） ──
ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")


def load_env(path):
    env = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


env = load_env(ENV_PATH)
DB_HOST = env.get("DB_HOST", "your-doris-host")
DB_PORT = int(env.get("DB_PORT", 9030))
DB_USER = env.get("DB_USER", "your-db-user")
DB_PASSWORD = env.get("DB_PASSWORD", "your-db-password")

# ── 测试参数 ──
START = "2026-06-25 00:00:00"
END   = "2026-07-02 23:59:59"
API_BASE = "http://localhost:8888"

# 登录凭据（使用默认管理员账号）
LOGIN_USER = "admin"
LOGIN_PASS = "admin123"

# ── 结果统计 ──
passed = 0
failed = 0
results = []


def mark(label, ok, detail=""):
    global passed, failed
    symbol = "PASS" if ok else "FAIL"
    print(f"  [{symbol}] {label}")
    if detail:
        print(f"         {detail}")
    if ok:
        passed += 1
    else:
        failed += 1
    results.append((label, ok, detail))


def mark_near(label, db_val, api_val, tol_pct=0.01, tol_abs=200):
    """
    实时写入数据库中，DB 直查与 API 查询存在时间差（通常数秒到十几秒），
    数据仍在持续写入，导致两次查询结果有细微数值差异。
    本函数同时检查两种容忍策略：
      - 若完全一致: PASS（精确匹配）
      - 若差值在 tol_pct（相对）或 tol_abs（绝对）阈值内: PASS（时间差导致的写入差异）
      - 否则: FAIL（数值差异超出合理范围，可能是逻辑 bug）
    """
    if api_val is None:
        mark(label, False, f"API返回None  DB={db_val}")
        return
    diff = abs(int(db_val) - int(api_val))
    rel = diff / max(abs(int(db_val)), 1)
    within_tol = (rel <= tol_pct) or (diff <= tol_abs)
    detail = f"DB={db_val}  API={api_val}  差值={int(db_val)-int(api_val):+d}  ({rel*100:.4f}%)"
    if db_val == api_val:
        detail += "  [精确一致]"
    elif within_tol:
        detail += f"  [在容忍范围内 tol={tol_pct*100}%/{tol_abs}条，数据实时写入导致]"
    mark(label, within_tol, detail)


def get_db_conn():
    return pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        charset="utf8mb4",
        connect_timeout=15,
        cursorclass=pymysql.cursors.DictCursor,
    )


def get_api_session():
    """登录并返回带 token cookie 的 requests.Session。"""
    s = requests.Session()
    resp = s.post(
        f"{API_BASE}/auth/login",
        json={"username": LOGIN_USER, "password": LOGIN_PASS},
        timeout=10,
    )
    body = resp.json()
    # 登录成功：code==0，token 在 body["data"]["token"]
    if resp.status_code != 200 or body.get("code", -1) != 0:
        raise RuntimeError(f"登录失败: {resp.status_code} {body}")
    token = body["data"]["token"]
    s.cookies.set("token", token)
    print(f"  登录成功，用户: {LOGIN_USER}  token={token[:12]}...")
    return s


def call_api(session, path, params=None):
    """调用 API，返回 (status_code, data_field)。data_field 为 resp.json()['data']。"""
    url = f"{API_BASE}{path}"
    resp = session.get(url, params=params, timeout=30)
    body = resp.json()
    return resp.status_code, body.get("data")


# ════════════════════════════════════════════════════
# 1. TCP + DB 连通性
# ════════════════════════════════════════════════════
def test_connectivity():
    import socket
    print("\n[1] TCP 连通性测试 ...")
    s = socket.socket()
    s.settimeout(5)
    r = s.connect_ex((DB_HOST, DB_PORT))
    s.close()
    mark("TCP 端口可达", r == 0,
         f"host={DB_HOST} port={DB_PORT} errno={r}")
    return r == 0


# ════════════════════════════════════════════════════
# 2. 验证 summary（总故障数、车辆数、模块数）
# ════════════════════════════════════════════════════
def test_summary(conn, session):
    print("\n[2] summary：总故障数 / 车辆数 / 模块数")

    # --- SQL 直查 ---
    sql = """
        SELECT COUNT(*) AS total,
               COUNT(DISTINCT vin) AS vehicle_count,
               COUNT(DISTINCT module) AS type_count
        FROM dwd.dwd_vehicle_breakdown_di
        WHERE kafka_time_string BETWEEN %s AND %s
          AND state = 1
          AND breakdown_code_frame_id NOT IN ('0x602')
          AND module IS NOT NULL
    """
    with conn.cursor() as cur:
        cur.execute(sql, (START, END))
        db_row = cur.fetchone()

    db_total    = db_row["total"]
    db_vehicles = db_row["vehicle_count"]
    db_types    = db_row["type_count"]
    print(f"  DB直查: total={db_total}  vehicle_count={db_vehicles}  type_count={db_types}")

    # --- API ---
    status, api_data = call_api(session, "/api/stats/summary", {
        "start": START, "end": END
    })
    print(f"  API返回: status={status}  data={api_data}")

    if status != 200 or not isinstance(api_data, dict):
        mark("summary.total 一致",   False, f"API异常 status={status} data={api_data}")
        mark("summary.vehicle_count 一致", False, "API异常，跳过")
        mark("summary.type_count 一致",    False, "API异常，跳过")
        return

    api_total    = api_data.get("total")
    api_vehicles = api_data.get("vehicle_count")
    api_types    = api_data.get("type_count")

    mark_near("summary.total 一致（含实时写入容忍）", db_total, api_total)
    mark_near("summary.vehicle_count 一致（含实时写入容忍）", db_vehicles, api_vehicles, tol_abs=10)
    mark("summary.type_count 精确一致",
         api_types == db_types,
         f"DB={db_types}  API={api_types}")


# ════════════════════════════════════════════════════
# 3. 验证 trend(day)：按天统计故障数
# ════════════════════════════════════════════════════
def test_trend(conn, session):
    print("\n[3] trend(day)：按天统计故障数")

    sql = """
        SELECT LEFT(kafka_time_string, 10) AS dt, COUNT(*) AS cnt
        FROM dwd.dwd_vehicle_breakdown_di
        WHERE kafka_time_string BETWEEN %s AND %s
          AND state = 1
          AND breakdown_code_frame_id NOT IN ('0x602')
          AND module IS NOT NULL
        GROUP BY LEFT(kafka_time_string, 10)
        ORDER BY dt ASC
    """
    with conn.cursor() as cur:
        cur.execute(sql, (START, END))
        db_rows = cur.fetchall()

    db_dates  = [r["dt"] for r in db_rows]
    db_counts = [r["cnt"] for r in db_rows]
    print(f"  DB直查: {len(db_rows)} 天, dates={db_dates}")
    print(f"  DB直查: counts={db_counts}")

    status, api_data = call_api(session, "/api/stats/trend", {
        "start": START, "end": END, "granularity": "day"
    })
    print(f"  API返回: status={status}")

    if status != 200 or not isinstance(api_data, dict):
        mark("trend 日期列表一致", False, f"API异常 status={status}")
        mark("trend 每日计数一致", False, "API异常，跳过")
        return

    api_dates  = api_data.get("dates", [])
    api_counts = api_data.get("counts", [])
    print(f"  API返回: dates={api_dates}")
    print(f"  API返回: counts={api_counts}")

    mark("trend 日期列表精确一致",
         api_dates == db_dates,
         f"DB={db_dates}  API={api_dates}")

    # 逐天对比计数（允许最近一天有实时写入差）
    if len(db_counts) == len(api_counts) and len(db_counts) > 0:
        mismatches = []
        near_ok = True
        for i, (dc, ac, dt) in enumerate(zip(db_counts, api_counts, db_dates)):
            diff = abs(dc - ac)
            rel  = diff / max(dc, 1)
            is_last_day = (i == len(db_counts) - 1)
            # 最后一天数据仍在写入，允许更大容忍；历史天只允许极小差异（分区裁剪丢数）
            if is_last_day:
                ok_day = (rel <= 0.05 or diff <= 500)
            else:
                ok_day = (dc == ac) or (diff <= 50 and rel <= 0.001)
            if not ok_day:
                near_ok = False
            mismatches.append(f"{dt}: DB={dc} API={ac} diff={dc-ac:+d}{'[OK]' if ok_day else '[FAIL]'}")
        print("    逐日明细:", mismatches)
        mark("trend 每日计数一致（含实时容忍）", near_ok,
             "详见上方逐日明细" if not near_ok else "全部在容忍范围内")
    else:
        mark("trend 每日计数一致（含实时容忍）",
             db_counts == api_counts,
             f"DB={db_counts}  API={api_counts}")


# ════════════════════════════════════════════════════
# 4. 验证 top-vehicles：故障最多前5辆车
# ════════════════════════════════════════════════════
def test_top_vehicles(conn, session):
    print("\n[4] top-vehicles：故障最多前5辆车")

    sql = """
        SELECT vin, COUNT(*) AS cnt
        FROM dwd.dwd_vehicle_breakdown_di
        WHERE kafka_time_string BETWEEN %s AND %s
          AND state = 1
          AND breakdown_code_frame_id NOT IN ('0x602')
          AND module IS NOT NULL
        GROUP BY vin
        ORDER BY cnt DESC, vin ASC
        LIMIT 5
    """
    with conn.cursor() as cur:
        cur.execute(sql, (START, END))
        db_rows = cur.fetchall()

    db_vins   = [r["vin"]  for r in db_rows]
    db_counts = [r["cnt"]  for r in db_rows]
    print(f"  DB直查 top5: {list(zip(db_vins, db_counts))}")

    status, api_data = call_api(session, "/api/stats/top-vehicles", {
        "start": START, "end": END, "limit": 5
    })
    print(f"  API返回: status={status}")

    if status != 200 or not isinstance(api_data, list):
        mark("top-vehicles vin顺序一致", False, f"API异常 status={status} data={api_data}")
        mark("top-vehicles count一致",   False, "API异常，跳过")
        return

    # API 返回的是 vin 字段
    api_vins   = [r.get("vin")   for r in api_data]
    api_counts = [r.get("count") for r in api_data]
    print(f"  API返回 top5: {list(zip(api_vins, api_counts))}")

    mark("top-vehicles vin顺序一致",
         api_vins == db_vins,
         f"DB={db_vins}  API={api_vins}")
    mark("top-vehicles count一致",
         api_counts == db_counts,
         f"DB={db_counts}  API={api_counts}")


# ════════════════════════════════════════════════════
# 5. 验证 error-types：故障模块分布 TOP5
# ════════════════════════════════════════════════════
def test_error_types(conn, session):
    print("\n[5] error-types：故障模块分布 TOP5")

    sql = """
        SELECT module AS name, COUNT(*) AS value
        FROM dwd.dwd_vehicle_breakdown_di
        WHERE kafka_time_string BETWEEN %s AND %s
          AND state = 1
          AND breakdown_code_frame_id NOT IN ('0x602')
          AND module IS NOT NULL
        GROUP BY module
        ORDER BY value DESC
        LIMIT 5
    """
    with conn.cursor() as cur:
        cur.execute(sql, (START, END))
        db_rows = cur.fetchall()

    db_names  = [r["name"]  for r in db_rows]
    db_values = [r["value"] for r in db_rows]
    print(f"  DB直查 top5: {list(zip(db_names, db_values))}")

    status, api_data = call_api(session, "/api/stats/error-types", {
        "start": START, "end": END
    })
    print(f"  API返回: status={status}")

    if status != 200 or not isinstance(api_data, list):
        mark("error-types 模块名称 TOP5 一致", False, f"API异常 status={status}")
        mark("error-types 计数 TOP5 一致",     False, "API异常，跳过")
        return

    # API 可能返回超过5条（默认LIMIT 100），取前5对比
    api_top5   = api_data[:5]
    api_names  = [r.get("name")  for r in api_top5]
    api_values = [r.get("value") for r in api_top5]
    print(f"  API返回 top5: {list(zip(api_names, api_values))}")

    mark("error-types 模块名称 TOP5 精确一致",
         api_names == db_names,
         f"DB={db_names}  API={api_names}")
    # 计数允许实时写入的微小差异
    count_ok = all(
        abs(dv - av) <= max(dv * 0.001, 50)
        for dv, av in zip(db_values, api_values)
    ) if len(db_values) == len(api_values) else False
    print(f"    逐项明细: {list(zip(db_names, db_values, api_values))}")
    mark("error-types 计数 TOP5 一致（含实时容忍）",
         count_ok,
         f"DB={db_values}  API={api_values}")


# ════════════════════════════════════════════════════
# 6. 验证 heatmap：按日故障数部分（fault_cnt）
# ════════════════════════════════════════════════════
def test_heatmap(conn, session):
    print("\n[6] heatmap：按日故障数 fault_cnt")

    sql = """
        SELECT LEFT(kafka_time_string, 10) AS dt, COUNT(*) AS fault_cnt
        FROM dwd.dwd_vehicle_breakdown_di
        WHERE kafka_time_string BETWEEN %s AND %s
          AND state = 1
          AND breakdown_code_frame_id NOT IN ('0x602')
          AND module IS NOT NULL
        GROUP BY LEFT(kafka_time_string, 10)
        ORDER BY dt ASC
    """
    with conn.cursor() as cur:
        cur.execute(sql, (START, END))
        db_rows = cur.fetchall()

    db_map = {r["dt"]: r["fault_cnt"] for r in db_rows}
    print(f"  DB直查: {db_map}")

    status, api_data = call_api(session, "/api/stats/heatmap", {
        "start": START, "end": END
    })
    print(f"  API返回: status={status}")

    if status != 200 or not isinstance(api_data, list):
        mark("heatmap 日期集合一致",   False, f"API异常 status={status}")
        mark("heatmap fault_cnt 一致", False, "API异常，跳过")
        return

    api_map = {r.get("dt"): r.get("fault_cnt") for r in api_data}
    print(f"  API返回: {api_map}")

    db_dates  = sorted(db_map.keys())
    api_dates = sorted(api_map.keys())
    mark("heatmap 日期集合一致",
         db_dates == api_dates,
         f"DB={db_dates}  API={api_dates}")

    near_ok = True
    mismatch_details = []
    for dt in db_dates:
        dv = db_map[dt]
        av = api_map.get(dt)
        if av is None:
            near_ok = False
            mismatch_details.append(f"{dt}: DB={dv} API=None")
            continue
        diff = abs(dv - av)
        rel  = diff / max(dv, 1)
        is_last_day = (dt == db_dates[-1])
        ok_day = (dv == av) or (diff <= 50 and rel <= 0.001) or (is_last_day and rel <= 0.05)
        if not ok_day:
            near_ok = False
            mismatch_details.append(f"{dt}: DB={dv} API={av} diff={dv-av:+d} FAIL")
        elif dv != av:
            mismatch_details.append(f"{dt}: DB={dv} API={av} diff={dv-av:+d} [容忍]")
    if mismatch_details:
        print("    逐日明细:", mismatch_details)
    mark("heatmap fault_cnt 一致（含实时容忍）",
         near_ok,
         "有超容忍差异: " + str(mismatch_details) if not near_ok else "全部在容忍范围内")


# ════════════════════════════════════════════════════
# 主流程
# ════════════════════════════════════════════════════
def main():
    print("=" * 60)
    print("API vs 数据库直查一致性测试")
    print(f"时间范围: {START} ~ {END}")
    print(f"API地址:  {API_BASE}")
    print(f"数据库:   {DB_HOST}:{DB_PORT}")
    print("=" * 60)

    # 1. 连通性
    tcp_ok = test_connectivity()
    if not tcp_ok:
        print("\n[ABORT] 数据库 TCP 不通，终止测试")
        return

    # 2. 建立 DB 连接
    try:
        conn = get_db_conn()
        print("\n  数据库连接成功")
    except Exception as e:
        mark("数据库连接", False, str(e))
        print("\n[ABORT] 无法连接数据库，终止测试")
        return

    # 3. 建立 API session（登录）
    try:
        session = get_api_session()
    except Exception as e:
        mark("API登录", False, str(e))
        conn.close()
        print("\n[ABORT] 无法登录 API，终止测试")
        return

    # 4. 逐项测试
    try:
        test_summary(conn, session)
        test_trend(conn, session)
        test_top_vehicles(conn, session)
        test_error_types(conn, session)
        test_heatmap(conn, session)
    except Exception as e:
        import traceback
        print(f"\n[ERROR] 测试过程异常: {e}")
        traceback.print_exc()
    finally:
        conn.close()

    # 5. 汇总
    total = passed + failed
    print("\n" + "=" * 60)
    print(f"测试汇总: {total} 项  通过={passed}  失败={failed}")
    print("=" * 60)
    for label, ok, detail in results:
        symbol = "PASS" if ok else "FAIL"
        print(f"  [{symbol}] {label}" + (f"  -- {detail}" if detail and not ok else ""))

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
