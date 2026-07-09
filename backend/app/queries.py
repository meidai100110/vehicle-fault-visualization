"""
数据源：dwd.dwd_vehicle_breakdown_di（主表，8.95亿行）
关联：dim.dim_vehicle_da（车辆属性）、dws.dws_vehicle_operation_wide_da（里程）、
      ods.ods_vehicle_network_vehicle_app_version_dm（版本）
时间字段：kafka_time_string（varchar，格式 2026-06-18 18:31:11）
只统计 state=1（故障发生）的记录。
"""
import re
from sqlalchemy import text
from datetime import date, timedelta
from .config import settings

DWD = "dwd.dwd_vehicle_breakdown_di"
DIM = "dim.dim_vehicle_da"
DWS = "dws.dws_vehicle_operation_wide_da"
VER = "ods.ods_vehicle_network_vehicle_app_version_dm"

MAX_DAYS_SPAN = 180
MAX_MULTI_VALUES = 50
MIN_VIN_LENGTH = 4

# 脏数据过滤条件，追加在所有查询的 WHERE 子句末尾
DWD_CLEAN = "AND d.breakdown_code_frame_id NOT IN ('0x602') AND d.module IS NOT NULL"

PARTS = {
    "aurix": ("tc397",                "Aurix"),
    "mcu":   ("mcu_version",          "MCU"),
    "bcu":   ("bcu_version",          "BCU"),
    "vcu":   ("vcu_version",          "VCU"),
    "aeb":   ("aeb_version",          "AEB"),
    "ehb":   ("ehb_version",          "EHB"),
    "epb":   ("epb_version",          "EPB"),
    "eps":   ("eps_version",          "EPS"),
}


def default_range():
    today = date.today()
    return str(today - timedelta(days=6)) + " 00:00:00", str(today) + " 23:59:59"


def _range(start, end):
    """返回 (s, e, part_cond, pc_params)。
    part_cond 是 report_datetime 分区裁剪条件，比 kafka_time_string 各扩展1天，
    触发 Doris 分区裁剪，实测查询速度提升 3-4 倍。
    精确结果仍由 kafka_time_string 条件保证。
    pc_params 是 part_cond 的绑定参数，需合并进各查询的 params dict。
    """
    ds, de = default_range()
    s = start or ds
    e = end or de
    # 先交换原始入参（裸日期或完整时间），再补时间。
    # 若先补时间再交换，倒置入参会把 23:59:59 灌进 s，漏掉起始日整天数据。
    if s > e:
        s, e = e, s
    if len(s) <= 10:
        s += " 00:00:00"
    if len(e) <= 10:
        e += " 23:59:59"
    today_end = str(date.today()) + " 23:59:59"
    if e > today_end:
        e = today_end
    try:
        from datetime import datetime as dt
        d_s = dt.strptime(s[:10], "%Y-%m-%d")
        d_e = dt.strptime(e[:10], "%Y-%m-%d")
        if (d_e - d_s).days > MAX_DAYS_SPAN:
            s = str((d_e - timedelta(days=MAX_DAYS_SPAN)).date()) + s[10:]
            d_s = dt.strptime(s[:10], "%Y-%m-%d")
        ps = (d_s - timedelta(days=1)).strftime("%Y-%m-%d") + " 00:00:00"
        pe = (d_e + timedelta(days=1)).strftime("%Y-%m-%d") + " 23:59:59"
        part_cond = " AND d.report_datetime BETWEEN :pc_start AND :pc_end"
        pc_params = {"pc_start": ps, "pc_end": pe}
    except Exception:
        part_cond = ""
        pc_params = {}
    return s, e, part_cond, pc_params


def prev_range(start, end):
    """
    计算与当前范围同长度的"上一周期"时间范围，用于环比对比。
    先调 _range 规整（交换/补时间/未来截断/180天限制），再基于规整后的范围往回推。
    prev_end = start - 1秒（避免与当前 start 重叠），prev_start = prev_end - 同长度。
    返回 (prev_start, prev_end) 两个 "YYYY-MM-DD HH:MM:SS" 字符串。
    F-V-06: 收到非标准格式（如 '2026/01/01'、'bad-date'）时 _dt.strptime 会抛 ValueError，
    本函数 try/except 捕获后返回 (None, None)，让调用方（stats.summary / avg_error_rate）
    降级为 prev_* 字段填 None，而不是 500 崩溃。
    """
    import logging
    _logger = logging.getLogger(__name__)
    from datetime import datetime as _dt, timedelta as _td
    try:
        s, e, _, _ = _range(start, end)
        d_s = _dt.strptime(s, "%Y-%m-%d %H:%M:%S")
        d_e = _dt.strptime(e, "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError) as ex:
        _logger.warning("prev_range: 无法解析时间 start=%s end=%s: %s", start, end, ex)
        return None, None
    delta = d_e - d_s
    prev_end = d_s - _td(seconds=1)
    prev_start = prev_end - delta
    return prev_start.strftime("%Y-%m-%d %H:%M:%S"), prev_end.strftime("%Y-%m-%d %H:%M:%S")


def _bind_list(col_expr: str, prefix: str, values: list, params: dict) -> str:
    """生成单列 IN 或 = 的 WHERE 片段，同时写入绑定参数。
    返回形如 ' AND col = :p0' 或 ' AND col IN (:p0,:p1,...)' 的字符串。"""
    if not values:
        return ""
    if len(values) == 1:
        params[f"{prefix}0"] = values[0]
        return f" AND {col_expr} = :{prefix}0"
    ph = ','.join(f":{prefix}{i}" for i in range(len(values)))
    for i, v in enumerate(values):
        params[f"{prefix}{i}"] = v
    return f" AND {col_expr} IN ({ph})"


def _rename_clause(sql, params, new_prefix="km_"):
    """对 helper 返回的 (sql, params) 做参数名重命名：每个 params 的 key 加 new_prefix 前缀，
    同时把 sql 里的 :old_key 占位符替换为 :new_key。
    - sql 可以是单个 str，也可以是 list[str]（多个 SQL 片段共享同一组 params 时，全部一并替换）。
    - 按 key 长度降序替换，避免短 key 误伤长 key 的前缀（如 :sup 误伤 :sup0）。
    - 用 regex 负向断言 :old_key(?![A-Za-z0-9_]) 确保替换完整 token，不会把 :sup0 替成 :km_sup0 的中间态出错。
    返回 (new_sql_or_list, new_params)。
    用于 F-V-01：heatmap_sql 的 km 子查询用 km_ 前缀隔离参数，避免与外层 fault 子查询同名参数冲突。

    ⚠️ 前提假设：调用方传入的 SQL 片段里的 `:xxx` 全部是真实的绑定占位符，
    不含 SQL 字符串字面量（如 `LIKE ':fake'`）里的 `:xxx`——本 helper 会
    无差别做正则替换，字面量中的 `:xxx` 会被误换。

    当前所有 helper 生成的 SQL（_extra/_park_clause/_version_clause/
    _part_ver_join/_part_ver_filter）都保证不含字面量 :xxx，因此本函数
    在 heatmap_sql 内使用安全。如需在其他上下文使用，需先审计 SQL 片段
    是否含字面量绑定符。
    """
    is_single = isinstance(sql, str)
    sql_list = [sql] if is_single else list(sql)
    new_params = {}
    for old_k in sorted(params.keys(), key=len, reverse=True):
        new_k = f"{new_prefix}{old_k}"
        new_params[new_k] = params[old_k]
        pat = re.compile(rf":{re.escape(old_k)}(?![A-Za-z0-9_])")
        for i, s in enumerate(sql_list):
            sql_list[i] = pat.sub(f":{new_k}", s)
    return (sql_list[0] if is_single else sql_list, new_params)


def _normalize_modules(mods):
    """对每个短横线或下划线格式的模块名，同时生成两种拼写，去重保序。
    例: ['CAN-Aurix', 'CAN_MCU'] → ['CAN-Aurix', 'CAN_Aurix', 'CAN_MCU', 'CAN-MCU']
    """
    out = []
    seen = set()
    for m in mods:
        for v in (m, m.replace('_', '-'), m.replace('-', '_')):
            if v and v not in seen:
                seen.add(v)
                out.append(v)
    return out


def _extra(park=None, supplier=None, vin=None, module=None, raw_vin=None):
    """可选筛选。park 需要 JOIN dim（由调用方处理），这里只加 dwd 本表字段。
    vin: 按 vin_id 模糊匹配（用户输入）；raw_vin: 按真实 vin 精确匹配（图表点击跳转）。"""
    clauses, params = [], {}

    if supplier:
        items = [x.strip() for x in supplier.split(',') if x.strip()][:MAX_MULTI_VALUES]
        c = _bind_list("d.supplier_name", "sup", items, params)
        if c: clauses.append(c.lstrip(" AND "))

    if vin:
        # 按 vin_id 模糊搜索，通过 dim 子查询转为真实 vin（不限日期）
        vins = [v.strip() for v in vin.split(',') if v.strip() and len(v.strip()) >= MIN_VIN_LENGTH][:MAX_MULTI_VALUES]
        if vins:
            like_parts = ' OR '.join(f"vin_id LIKE :vid{i}" for i in range(len(vins)))
            for i, v in enumerate(vins):
                params[f"vid{i}"] = f"%{v}%"
            clauses.append(f"d.vin IN (SELECT DISTINCT vin FROM {DIM} WHERE ({like_parts}))")

    if raw_vin:
        # 图表点击跳转传的真实 vin，精确匹配
        raw_vins = [v.strip() for v in raw_vin.split(',') if v.strip()][:MAX_MULTI_VALUES]
        c = _bind_list("d.vin", "raw_vin", raw_vins, params)
        if c: clauses.append(c.lstrip(" AND "))

    if module:
        mods = [m.strip() for m in module.split(',') if m.strip()]
        mods = mods[:MAX_MULTI_VALUES]
        mods = _normalize_modules(mods)
        c = _bind_list("d.module", "mod", mods, params)
        if c: clauses.append(c.lstrip(" AND "))

    extra = (" AND " + " AND ".join(clauses)) if clauses else ""
    return extra, params


def _part_ver_join(start=None, end=None):
    """按故障日期取当天最新版本快照，下推时间过滤到子查询减少扫描量，使用参数绑定防止注入。"""
    cols = ', '.join(info[0] for info in PARTS.values())
    time_filter = ""
    pj_params = {}
    if start and end:
        # 版本记录只需覆盖故障时间段，扩展1天缓冲
        time_filter = " WHERE date_upd >= DATE_SUB(:pj_start, INTERVAL 1 DAY) AND date_upd <= DATE_ADD(:pj_end, INTERVAL 1 DAY)"
        pj_params = {"pj_start": start[:10], "pj_end": end[:10]}
    join_sql = f"""
 LEFT JOIN (
   SELECT vehicle_vin, DATE(date_upd) AS ver_dt, {cols},
          ROW_NUMBER() OVER (PARTITION BY vehicle_vin, DATE(date_upd) ORDER BY date_upd DESC) AS _rn
   FROM {VER}{time_filter}
 ) ver ON ver.vehicle_vin = d.vin
       AND ver.ver_dt = LEFT(d.kafka_time_string, 10)
       AND ver._rn = 1"""
    return join_sql, pj_params


def _part_ver_filter(part_versions):
    """part_versions: dict {part_key: [ver1, ver2, ...]}  →  (WHERE子句字符串, params dict)"""
    clauses, params = [], {}
    for part, versions in (part_versions or {}).items():
        if part not in PARTS or not versions:
            continue
        col = PARTS[part][0]
        clean = [v.strip() for v in versions if v.strip()][:MAX_MULTI_VALUES]
        c = _bind_list(f"ver.{col}", f"{part}_pv", clean, params)
        if c: clauses.append(c.lstrip(" AND "))
    extra = (" AND " + " AND ".join(clauses)) if clauses else ""
    return extra, params


def _part_ver_select(show_parts):
    """show_parts: list of part keys → 追加到 SELECT 的版本列字符串"""
    cols = []
    for part in (show_parts or []):
        if part in PARTS:
            col = PARTS[part][0]
            cols.append(f"COALESCE(ver.{col}, '') AS {part}_ver")
    return (', ' + ', '.join(cols)) if cols else ''


def _version_clause(version, prefix="ver", alias="d"):
    """AD版本子查询过滤。alias 为主表别名（默认 d，error_rate 子查询外层用 fault）。"""
    if not version:
        return "", {}
    vers = [v.strip() for v in version.split(',') if v.strip()][:MAX_MULTI_VALUES]
    if not vers:
        return "", {}
    os_ph  = ','.join(f":{prefix}_os{i}"  for i in range(len(vers)))
    vci_ph = ','.join(f":{prefix}_vci{i}" for i in range(len(vers)))
    clause = f" AND {alias}.vin IN (SELECT DISTINCT vehicle_vin FROM {VER} WHERE autopilot_os_version IN ({os_ph}) OR vci_app_version IN ({vci_ph}))"
    params = {}
    for i, v in enumerate(vers):
        params[f"{prefix}_os{i}"]  = v
        params[f"{prefix}_vci{i}"] = v
    return clause, params


def _park_clause(park):
    """园区筛选需 JOIN dim，返回 (join_sql, where_clause, params)。"""
    if not park:
        return "", "", {}
    parks = [p.strip() for p in park.split(',') if p.strip()][:MAX_MULTI_VALUES]
    join_sql = f" JOIN {DIM} dim ON d.vin = dim.vin AND dim.dt = LEFT(d.kafka_time_string, 10)"
    if len(parks) == 1:
        return join_sql, " AND dim.park_name = :park", {"park": parks[0]}
    else:
        ph = ','.join(f":park{i}" for i in range(len(parks)))
        params = {f"park{i}": p for i, p in enumerate(parks)}
        return join_sql, f" AND dim.park_name IN ({ph})", params


# ── 基础统计（只查 dwd） ──

def summary_sql(start, end, park=None, supplier=None, vin=None, module=None, version=None, raw_vin=None, part_versions=None):
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    ver_clause, vcp = _version_clause(version, "sver")
    ep.update(vcp)
    # 部件版本过滤须与明细(records)同口径：按故障当天版本快照精确匹配，
    # 而非 _pv_clause 的"车辆历史任意时间装过即命中"宽松子查询。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)
    sql = text(f"""
        SELECT COUNT(*) AS total,
               COUNT(DISTINCT d.vin) AS vehicle_count,
               COUNT(DISTINCT REPLACE(d.module, '_', '-')) AS type_count
        FROM {DWD} d{park_join}{part_ver_join}
        WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}{extra}{park_where}{ver_clause}{part_ver_clause}
    """)
    return sql, {"start": s, "end": e, **ep, **park_params, **pjp, **pcp}


def error_types_sql(start, end, park=None, supplier=None, vin=None, module=None, version=None, raw_vin=None, part_versions=None):
    """按 module 分布（故障模块）。"""
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    ver_clause, vcp = _version_clause(version, "etver")
    ep.update(vcp)
    # 部件版本过滤须与明细(records)同口径：按故障当天版本快照精确匹配。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)
    # REPLACE(module, '_', '-')：合并同名不同拼写的脏数据（如 CAN_Aurix 归到 CAN-Aurix）
    sql = text(f"""
        SELECT COALESCE(REPLACE(d.module, '_', '-'), '未分类') AS name, COUNT(*) AS value
        FROM {DWD} d{park_join}{part_ver_join}
        WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}{extra}{park_where}{ver_clause}{part_ver_clause}
        GROUP BY REPLACE(d.module, '_', '-')
        ORDER BY value DESC
        LIMIT 100
    """)
    return sql, {"start": s, "end": e, **ep, **park_params, **pjp, **pcp}


def trend_sql(start, end, granularity, park=None, supplier=None, vin=None, module=None, version=None, raw_vin=None, part_versions=None, code=None, name=None):
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    ver_clause, vcp = _version_clause(version, "tver")
    ep.update(vcp)
    # 部件版本过滤：必须与明细查询(records)采用同一套逻辑——
    # 按故障当天版本快照 JOIN(_part_ver_join) + 精确匹配(_part_ver_filter)，
    # 而非 _pv_clause 的"车辆历史任意时间装过即命中"宽松子查询，
    # 否则趋势图统计口径会远大于明细表格。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)
    # 故障码/故障名称过滤（与明细查询保持一致）
    code_clause = ""
    if code:
        codes = [c.strip() for c in code.split(',') if c.strip()][:MAX_MULTI_VALUES]
        if len(codes) == 1:
            code_clause = " AND d.breakdown_code = :tcode0"
            ep["tcode0"] = codes[0]
        elif codes:
            ph = ','.join(f":tcode{i}" for i in range(len(codes)))
            code_clause = f" AND d.breakdown_code IN ({ph})"
            for i, c in enumerate(codes):
                ep[f"tcode{i}"] = c
    name_clause = ""
    if name:
        names = [n.strip() for n in name.split(',') if n.strip()][:MAX_MULTI_VALUES]
        if len(names) == 1:
            name_clause = " AND d.breakdown_name = :tname0"
            ep["tname0"] = names[0]
        elif names:
            ph = ','.join(f":tname{i}" for i in range(len(names)))
            name_clause = f" AND d.breakdown_name IN ({ph})"
            for i, n in enumerate(names):
                ep[f"tname{i}"] = n
    if granularity == "hour":
        date_expr = "LEFT(d.kafka_time_string, 13)"
    else:
        date_expr = "LEFT(d.kafka_time_string, 10)"
    sql = text(f"""
        SELECT {date_expr} AS dt, COUNT(*) AS cnt
        FROM {DWD} d{park_join}{part_ver_join}
        WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}{extra}{park_where}{ver_clause}{part_ver_clause}{code_clause}{name_clause}
        GROUP BY {date_expr}
        ORDER BY dt ASC
    """)
    return sql, {"start": s, "end": e, **ep, **park_params, **pjp, **pcp}


def top_vehicles_sql(start, end, limit, park=None, supplier=None, vin=None, module=None, version=None, raw_vin=None, part_versions=None):
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    ver_clause, vcp = _version_clause(version, "tvver")
    ep.update(vcp)
    # 部件版本过滤须与明细(records)同口径：按故障当天版本快照精确匹配。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)
    # dim 最新快照用派生表，MAX(dt) 只算一次
    dim_join = f" LEFT JOIN (SELECT vin, vin_id, park_name FROM {DIM} WHERE dt=(SELECT MAX(dt) FROM {DIM})) dim2 ON d.vin = dim2.vin"
    # 两层结构：内层先取 TOP N 车辆，外层 JOIN dws 取里程（避免全量扫里程表）
    sql = text(f"""
        SELECT tv.vin, tv.vehicle_id, tv.park_name, tv.count,
               '' AS modules,
               ROUND(SUM(CAST(w.total_meter AS DOUBLE))/1000.0, 1) AS km
        FROM (
            SELECT d.vin AS vin,
                   COALESCE(MAX(dim2.vin_id), d.vin) AS vehicle_id,
                   COALESCE(MAX(dim2.park_name), '') AS park_name,
                   COUNT(*) AS count
            FROM {DWD} d{park_join}{part_ver_join}{dim_join}
            WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}{extra}{park_where}{ver_clause}{part_ver_clause}
            GROUP BY d.vin
            ORDER BY count DESC, d.vin ASC
            LIMIT :lim
        ) tv
        LEFT JOIN {DWS} w ON tv.vin = w.vin
          AND w.dt BETWEEN :tv_start_d AND :tv_end_d
          AND CAST(w.total_meter AS DOUBLE) > 0
        GROUP BY tv.vin, tv.vehicle_id, tv.park_name, tv.count
        ORDER BY tv.count DESC, tv.vin ASC
    """)
    return sql, {"start": s, "end": e, "lim": min(limit, 100),
                 "tv_start_d": s[:10], "tv_end_d": e[:10], **ep, **park_params, **pjp, **pcp}


def top_codes_sql(start, end, limit, park=None, supplier=None, vin=None, module=None, version=None, raw_vin=None, part_versions=None):
    """高频故障名称 breakdown_name。"""
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    ver_clause, vcp = _version_clause(version, "tcver")
    ep.update(vcp)
    # 部件版本过滤须与明细(records)同口径：按故障当天版本快照精确匹配。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)
    sql = text(f"""
        SELECT d.breakdown_name AS name, COUNT(*) AS value
        FROM {DWD} d{park_join}{part_ver_join}
        WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}
          AND d.breakdown_name IS NOT NULL AND d.breakdown_name != ''{extra}{park_where}{ver_clause}{part_ver_clause}
        GROUP BY d.breakdown_name
        ORDER BY value DESC
        LIMIT :lim
    """)
    return sql, {"start": s, "end": e, "lim": min(limit, 100), **ep, **park_params, **pjp, **pcp}


def by_park_sql(start, end, limit, supplier=None, vin=None, module=None, raw_vin=None, part_versions=None):
    """按园区统计。
    使用 dim 最新快照 JOIN（替代逐行按日期匹配），大幅降低 JOIN 代价。
    园区是相对稳定的属性，用最新快照误差极小。
    """
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    # 部件版本过滤须与明细(records)同口径：按故障当天版本快照精确匹配。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)
    sql = text(f"""
        SELECT dim_snap.park_name AS name, COUNT(*) AS value
        FROM {DWD} d{part_ver_join}
        JOIN (SELECT vin, park_name FROM {DIM} WHERE dt=(SELECT MAX(dt) FROM {DIM})) dim_snap
          ON d.vin = dim_snap.vin
        WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}
          AND dim_snap.park_name IS NOT NULL AND dim_snap.park_name != ''{extra}{part_ver_clause}
        GROUP BY dim_snap.park_name
        ORDER BY value DESC
        LIMIT :lim
    """)
    return sql, {"start": s, "end": e, "lim": min(limit, 100), **ep, **pjp, **pcp}


def breakdown_sql(start, end, mod, park=None, supplier=None, vin=None, raw_vin=None, part_versions=None):
    """某模块下的故障码明细分布（替代原来的子模块下钻）。"""
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    # 部件版本过滤须与明细(records)同口径：按故障当天版本快照精确匹配。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)
    # B17: 模块名归一化（短横线/下划线双写），用 IN 同时匹配两种拼写
    mods_norm = _normalize_modules([mod])
    target_mod_ph = ','.join(f":target_mod{i}" for i in range(len(mods_norm)))
    target_mod_params = {f"target_mod{i}": v for i, v in enumerate(mods_norm)}
    sql = text(f"""
        SELECT COALESCE(d.breakdown_name, d.breakdown_code, '未知') AS name, COUNT(*) AS value
        FROM {DWD} d{park_join}{part_ver_join}
        WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}
          AND d.module IN ({target_mod_ph}){extra}{park_where}{part_ver_clause}
        GROUP BY COALESCE(d.breakdown_name, d.breakdown_code, '未知')
        ORDER BY value DESC
        LIMIT 20
    """)
    return sql, {"start": s, "end": e, **target_mod_params, **ep, **park_params, **pjp, **pcp}


# ── 明细记录 ──

def records_count_sql(start, end, park=None, supplier=None, vin=None, raw_vin=None, module=None, code=None, name=None, version=None, part_versions=None):
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    codes_list = [c.strip() for c in code.split(',') if c.strip()][:MAX_MULTI_VALUES] if code else []
    names_list = [n.strip() for n in name.split(',') if n.strip()][:MAX_MULTI_VALUES] if name else []
    code_clause = _bind_list("d.breakdown_code", "code",  codes_list, ep)
    name_clause = _bind_list("d.breakdown_name", "bname", names_list, ep)
    ver_clause, vcp = _version_clause(version, "ver")
    ep.update(vcp)
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    sql = text(f"""
        SELECT COUNT(*) AS total
        FROM {DWD} d{park_join}{part_ver_join}
        WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}{extra}{park_where}{code_clause}{name_clause}{ver_clause}{part_ver_clause}
    """)
    return sql, {"start": s, "end": e, **ep, **park_params, **pvp, **pjp, **pcp}


def records_sql(start, end, page, page_size, park=None, supplier=None, vin=None, raw_vin=None, module=None, code=None, name=None, version=None, part_versions=None, show_parts=None):
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    codes_list = [c.strip() for c in code.split(',') if c.strip()][:MAX_MULTI_VALUES] if code else []
    names_list = [n.strip() for n in name.split(',') if n.strip()][:MAX_MULTI_VALUES] if name else []
    code_clause = _bind_list("d.breakdown_code", "code",  codes_list, ep)
    name_clause = _bind_list("d.breakdown_name", "bname", names_list, ep)
    ver_clause, vcp = _version_clause(version, "ver")
    ep.update(vcp)
    need_ver = bool(part_versions) or bool(show_parts)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ver_cols = _part_ver_select(show_parts)
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100000)
    offset = (page - 1) * page_size
    sql = text(f"""
        SELECT d.kafka_time_string AS date_time,
               d.vin,
               COALESCE(dim_r.vin_id, d.vin) AS vin_id,
               COALESCE(REPLACE(d.module, '_', '-'), '') AS fault_module,
               COALESCE(d.breakdown_name, '') AS breakdown_name,
               COALESCE(d.breakdown_code, '') AS breakdown_code,
               COALESCE(d.supplier_name, '') AS supplier_name,
               COALESCE(d.breakdown_solution, '') AS solution{ver_cols}
        FROM {DWD} d{park_join}{part_ver_join}
        LEFT JOIN (SELECT vin, vin_id FROM {DIM} WHERE dt=(SELECT MAX(dt) FROM {DIM})) dim_r ON d.vin = dim_r.vin
        WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}{extra}{park_where}{code_clause}{name_clause}{ver_clause}{part_ver_clause}
        ORDER BY d.kafka_time_string DESC, d.vin ASC
        LIMIT :lim OFFSET :off
    """)
    return sql, {"start": s, "end": e, "lim": page_size, "off": offset, **ep, **park_params, **pvp, **pjp, **pcp}


# ── 报错率（JOIN dws）──

def error_rate_sql(start, end, limit, park=None, supplier=None, vin=None, module=None, version=None, raw_vin=None, part_versions=None):
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    # version 下推到内层：先按 AD版本过滤，再统计故障数并截断，确保结果精确
    ver_clause, vcp = _version_clause(version, "er_ver", alias="d")
    ep.update(vcp)
    # 部件版本过滤须与明细(records)同口径：按故障当天版本快照精确匹配（在子查询内 JOIN d）。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)
    # 两阶段策略：内层先取故障最多的500辆候选（有统计意义），外层按里程>=0.5km过滤再按报错率排序
    # 模块分布：(vin,module)二级聚合得到每模块数量，拼接成"模块:数量"格式供tooltip使用
    # 精简版（性能优先）：去掉 GROUP_CONCAT，主查询只计算报错率排名
    # 模块分布在前端 tooltip hover 时通过 breakdown 接口按需加载，不阻塞主图
    inner_limit = 500  # 从报错数量前500辆中筛选报错率Top10
    sql = text(f"""
        SELECT fault.vin AS vin,
               COALESCE(MAX(dim2.vin_id), fault.vin) AS vehicle_id,
               COALESCE(MAX(dim2.park_name), '') AS park_name,
               MAX(fault.error_count) AS error_count,
               '' AS modules,
               SUM(CAST(w.total_meter AS DOUBLE))/1000.0 AS km,
               MAX(fault.error_count) / (SUM(CAST(w.total_meter AS DOUBLE))/1000.0) AS rate
        FROM (
            SELECT d.vin, COUNT(*) AS error_count
            FROM {DWD} d{park_join}{part_ver_join}
            WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}{extra}{park_where}{ver_clause}{part_ver_clause}
            GROUP BY d.vin
            ORDER BY error_count DESC
            LIMIT :inner_lim
        ) fault
        JOIN {DWS} w ON fault.vin = w.vin
          AND w.dt BETWEEN :start_d AND :end_d
          AND CAST(w.total_meter AS DOUBLE) > 0
        LEFT JOIN (SELECT vin, vin_id, park_name FROM {DIM} WHERE dt=(SELECT MAX(dt) FROM {DIM})) dim2
          ON fault.vin = dim2.vin
        WHERE 1=1
        GROUP BY fault.vin
        HAVING SUM(CAST(w.total_meter AS DOUBLE))/1000.0 >= 0.5
        ORDER BY rate DESC
        LIMIT :lim
    """)
    ep["start_d"]   = s[:10]
    ep["end_d"]     = e[:10]
    ep["inner_lim"] = inner_limit
    return sql, {"start": s, "end": e, "lim": min(limit, 100), **ep, **park_params, **pjp, **pcp}


def avg_error_rate_sql(start, end, park=None, supplier=None, vin=None, module=None, version=None, raw_vin=None, part_versions=None):
    """整体平均报错率 = 总故障数 / 总里程（km）。
    真修 park 支持：内层子查询按 vin 聚合故障 + park 筛选 JOIN dim（学 error_rate_sql 模式）。
    R-F1: version 下推到内层 WHERE（alias='d'），外层不再带 ver_clause。
    R-F2: 外层用 JOIN 而非 LEFT JOIN + CAST(w.total_meter)>0，与 error_rate_sql 对齐，
          避免无里程车辆进 total_errors 但不进 total_km 导致报错率高估。
    R-F3(必修1): 两段式聚合——km_agg 子查询先按 vin GROUP BY 聚合里程为每车 1 行，
          再与 fault 每车 1 行 JOIN，避免原写法 fault × dws(N天) 导致 fault.error_count
          被 SUM 累加 N 倍、total_errors 巨幅高估。
    R-F4(优化5): 加 part_versions 参数，内层与 error_rate_sql 同款 _part_ver_join + _part_ver_filter，
          按故障当天版本快照精确匹配，与明细口径一致。
    """
    s, e, pc, pcp = _range(start, end)
    # 内层过滤：用户输入的 supplier/vin/module/raw_vin 走 _extra，park 单独处理（需要 JOIN dim）
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    # alias='d' 对应内层子查询主表别名 d；ver_clause 下推到内层 WHERE
    ver_clause, vcp = _version_clause(version, prefix='av', alias='d')
    ep.update(vcp)
    # 部件版本过滤须与明细(records)同口径：按故障当天版本快照精确匹配。
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)

    sql = text(f"""
        SELECT
          SUM(fault.error_count) AS total_errors,
          SUM(km_agg.km) AS total_km
        FROM (
          SELECT d.vin, COUNT(*) AS error_count
          FROM {DWD} d{park_join}{part_ver_join}
          WHERE d.kafka_time_string BETWEEN :start AND :end{pc} AND d.state = 1 {DWD_CLEAN}
            {extra}{park_where}{ver_clause}{part_ver_clause}
          GROUP BY d.vin
        ) fault
        JOIN (
          SELECT w.vin, SUM(CAST(w.total_meter AS DOUBLE))/1000.0 AS km
          FROM {DWS} w
          WHERE w.dt BETWEEN :start_d AND :end_d
            AND CAST(w.total_meter AS DOUBLE) > 0
          GROUP BY w.vin
          HAVING SUM(CAST(w.total_meter AS DOUBLE))/1000.0 >= 0.5
        ) km_agg
          ON fault.vin = km_agg.vin
        WHERE 1=1
    """)
    start_d = s[:10]
    end_d = e[:10]
    return sql, {"start": s, "end": e, "start_d": start_d, "end_d": end_d, **ep, **park_params, **pjp, **pcp}


# ── 筛选选项列表 ──

def parks_list_sql():
    """按近7天故障次数排序，高频园区优先，初始加载 200 个。
    用 dim 最新快照 JOIN，避免逐行按日期匹配。"""
    sql = text(f"""
        SELECT dim_snap.park_name, COUNT(*) AS fault_cnt
        FROM {DWD} d
        JOIN (SELECT vin, park_name FROM {DIM} WHERE dt=(SELECT MAX(dt) FROM {DIM})) dim_snap
          ON d.vin = dim_snap.vin
        WHERE d.kafka_time_string >= DATE_SUB(NOW(), INTERVAL 7 DAY)
          AND d.state = 1 {DWD_CLEAN}
          AND dim_snap.park_name IS NOT NULL AND dim_snap.park_name != ''
        GROUP BY dim_snap.park_name
        ORDER BY fault_cnt DESC
        LIMIT 200
    """)
    return sql, {}


def parks_search_sql(q: str):
    """按关键字搜索园区，返回匹配的园区名（按近7天故障次数排序，最多100条）。
    用 dim 最新快照 JOIN，避免逐行按日期匹配。"""
    sql = text(f"""
        SELECT dim_snap.park_name, COUNT(*) AS fault_cnt
        FROM {DWD} d
        JOIN (SELECT vin, park_name FROM {DIM} WHERE dt=(SELECT MAX(dt) FROM {DIM})) dim_snap
          ON d.vin = dim_snap.vin
        WHERE d.kafka_time_string >= DATE_SUB(NOW(), INTERVAL 30 DAY)
          AND d.state = 1 {DWD_CLEAN}
          AND dim_snap.park_name IS NOT NULL AND dim_snap.park_name != ''
          AND dim_snap.park_name LIKE :q
        GROUP BY dim_snap.park_name
        ORDER BY fault_cnt DESC
        LIMIT 100
    """)
    return sql, {"q": f"%{q}%"}


def versions_list_sql():
    sql = text(f"""
        SELECT autopilot_os_version AS version, COUNT(DISTINCT vehicle_vin) AS cnt
        FROM {VER}
        WHERE date_upd >= DATE_SUB(NOW(), INTERVAL 30 DAY)
          AND autopilot_os_version IS NOT NULL AND autopilot_os_version != ''
        GROUP BY autopilot_os_version
        ORDER BY cnt DESC
        LIMIT 50
    """)
    return sql, {}


def suppliers_list_sql():
    sql = text(f"""
        SELECT DISTINCT supplier_name
        FROM {DWD}
        WHERE supplier_name IS NOT NULL AND supplier_name != ''
          AND kafka_time_string >= DATE_SUB(NOW(), INTERVAL 30 DAY)
        ORDER BY supplier_name
        LIMIT 200
    """)
    return sql, {}


def part_versions_list_sql(part_key):
    """指定部件近30天活跃版本列表。"""
    if part_key not in PARTS:
        return None, {}
    col = PARTS[part_key][0]
    sql = text(f"""
        SELECT {col} AS ver, COUNT(*) AS cnt
        FROM {VER}
        WHERE {col} IS NOT NULL AND {col} != ''
          AND date_upd >= DATE_SUB(NOW(), INTERVAL 30 DAY)
        GROUP BY {col}
        ORDER BY cnt DESC
        LIMIT 100
    """)
    return sql, {}


def heatmap_sql(start, end, park=None, supplier=None, vin=None, module=None, version=None, raw_vin=None, part_versions=None):
    """近N天每日故障数+里程+报错率，用于热力日历。
    返回每行：dt(date), fault_cnt, km, rate
    两段式结构：先按日聚合故障数，再 LEFT JOIN 按日聚合的里程，避免逐行 JOIN 导致里程被重复累加。
    R-F5(必修2): km 子查询同步应用 park/vin/raw_vin/supplier/module/version/part_versions 筛选——
        原写法故障数子查询有筛选、km 子查询无筛选，导致勾选筛选后报错率被全车队里程稀释。
        用共享 vin 集合子查询把筛选下推到 km。
    R-F6(优化4): part_versions 改用 _part_ver_join + _part_ver_filter（按故障当天版本快照精确匹配），
        与 top_vehicles/records/error_rate 等一致，替换原 _pv_clause 的"历史任意时间装过即命中"宽松逻辑。
    """
    s, e, pc, pcp = _range(start, end)
    extra, ep = _extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin)
    park_join, park_where, park_params = _park_clause(park)
    ver_clause, vcp = _version_clause(version, "hmver")
    ep.update(vcp)
    # 优化4：改用精确快照匹配
    need_ver = bool(part_versions)
    part_ver_join, pjp = _part_ver_join(s, e) if need_ver else ("", {})
    part_ver_clause, pvp = _part_ver_filter(part_versions)
    ep.update(pvp)

    # 必修2：km 子查询下推 vin 集合筛选——凡是能进故障子查询的 vin，才纳入 km 聚合。
    # 当所有筛选参数都为空时（park/supplier/vin/raw_vin/module/version/part_versions），
    # 保留原"全车队里程"行为；只要有任一筛选，就下推 vin 集合。
    has_filter = bool(park_join or extra or ver_clause or part_ver_join)
    if has_filter:
        # F-V-01 / H-4: km 子查询用完全隔离的参数名（km_ 前缀），彻底避免与外层 fault 子查询同名参数冲突。
        # 做法：重新调 helper 生成 km 专用副本，再用 _rename_clause 把所有参数名加 km_ 前缀。
        # 语义保持：km 子查询仍按 park/supplier/vin/module/version/part_versions 同口径过滤 vin 集合，
        #   只是参数名独立——外层 fault 用 :sup0/:vid0/:hmver_os0/:aurix_pv0/:pj_start/:pc_start/:park，
        #   km 子查询用 :km_sup0/:km_vid0/:km_hmver_os0/:km_aurix_pv0/:km_pj_start/:km_pc_start/:km_park。
        # 不采用"简化 km_vin_filter 只按时间"的保守方案：外层是 LEFT JOIN km ON fault.dt = km.dt
        #   （按 dt 关联，非按 vin），简化会让 km 分母变成"任意故障 vin 里程"，稀释故障率。
        km_pc = pc.replace(":pc_start", ":km_pc_start").replace(":pc_end", ":km_pc_end") if pc else ""
        # km 子查询专用副本：重新调 helper + 参数重命名（_rename_clause 加 km_ 前缀）
        km_extra, km_ep = _rename_clause(*_extra(park=None, supplier=supplier, vin=vin, module=module, raw_vin=raw_vin))
        # _park_clause 返回 (join, where, params) 三元组，join 与 where 共享同一组 params，一起重命名
        _kpj, _kpw, _kpp = _park_clause(park)
        [km_park_join, km_park_where], km_park_params = _rename_clause([_kpj, _kpw], _kpp)
        if need_ver:
            km_part_ver_join, km_pjp = _rename_clause(*_part_ver_join(s, e))
        else:
            km_part_ver_join, km_pjp = "", {}
        km_ver_clause, km_vcp = _rename_clause(*_version_clause(version, "hmver"))
        km_part_ver_clause, km_pvp = _rename_clause(*_part_ver_filter(part_versions))
        km_vin_filter = f"""
              AND w.vin IN (
                SELECT d.vin
                FROM {DWD} d{km_park_join}{km_part_ver_join}
                WHERE d.kafka_time_string BETWEEN :km_start AND :km_end{km_pc}
                  AND d.state = 1 {DWD_CLEAN}{km_extra}{km_park_where}{km_ver_clause}{km_part_ver_clause}
              )"""
        # km 子查询专用 params 合并到 ep（与外层 fault 的 ep 同 dict，但 key 互不冲突）
        ep.update(km_ep)
        ep.update(km_park_params)
        ep.update(km_pjp)
        ep.update(km_vcp)
        ep.update(km_pvp)
    else:
        km_vin_filter = ""

    sql = text(f"""
        SELECT
            fault.dt AS dt,
            fault.fault_cnt AS fault_cnt,
            COALESCE(km.total_km, 0) AS km,
            CASE WHEN COALESCE(km.total_km, 0) > 0
                 THEN ROUND(fault.fault_cnt / km.total_km, 4)
                 ELSE NULL END AS rate
        FROM (
            SELECT LEFT(d.kafka_time_string, 10) AS dt, COUNT(*) AS fault_cnt
            FROM {DWD} d{park_join}{part_ver_join}
            WHERE d.kafka_time_string BETWEEN :start AND :end{pc}
              AND d.state = 1 {DWD_CLEAN}{extra}{park_where}{ver_clause}{part_ver_clause}
            GROUP BY LEFT(d.kafka_time_string, 10)
        ) fault
        LEFT JOIN (
            SELECT w.dt AS dt, SUM(CAST(w.total_meter AS DOUBLE))/1000.0 AS total_km
            FROM {DWS} w
            WHERE w.dt BETWEEN :hm_start_d AND :hm_end_d
              AND CAST(w.total_meter AS DOUBLE) > 0{km_vin_filter}
            GROUP BY w.dt
        ) km ON fault.dt = km.dt
        ORDER BY fault.dt ASC
    """)
    ep["hm_start_d"] = s[:10]
    ep["hm_end_d"]   = e[:10]
    # H-4: km_vin_filter 子查询的独立时间参数（与外层 fault 子查询同名参数解耦）
    ep["km_start"] = s
    ep["km_end"]   = e
    ep["km_pc_start"] = pcp.get('pc_start')
    ep["km_pc_end"]   = pcp.get('pc_end')
    return sql, {"start": s, "end": e, **ep, **park_params, **pjp, **pcp}


def vehicle_versions_sql(vin: str, start: str, end: str):
    """查询单辆车在指定时间范围内的版本快照列表，按时间排序。
    返回每行：date_upd(日期), 以及各部件版本列。

    注意：参数 `vin` 必须传**真实 vin**（vehicle_vin 字段），不是用户可见的 vin_id。
    SQL 内部用 `vehicle_vin = :vin` 精确匹配。若误传 vin_id（模糊 ID），
    将因不匹配而返回空结果——调用方需先通过 dim 表把 vin_id 转成真实 vin。
    """
    cols = ", ".join(f"{col} AS {key}_ver" for key, (col, _) in PARTS.items())
    sql = text(f"""
        SELECT DATE(date_upd) AS dt,
               {cols},
               autopilot_os_version AS ad_ver,
               vci_app_version AS vci_ver
        FROM {VER}
        WHERE vehicle_vin = :vin
          AND date_upd >= :start
          AND date_upd <= :end
        ORDER BY date_upd ASC
    """)
    return sql, {"vin": vin, "start": start[:10], "end": end[:10]}


def vehicle_profile_sql(vin_id: str, start_d: str, end_d: str):
    """查询单车近期档案：园区、里程、报错数、报错率。
    输入 vin_id（用户可见ID），先通过 dim 找到真实 vin（模糊匹配，长度<4 拒绝以防全表扫）。
    返回单行：real_vin, park_name, km, fault_cnt, rate。
    时间口径与 top_vehicles_sql 对齐：kafka_time_string 精确过滤 + part_cond 分区裁剪，
    不再单独 AND report_datetime（避免双重时间条件漏掉脏数据）。
    km 阈值与 error_rate_sql HAVING>=0.5 对齐，防止极小里程导致报错率虚高。
    """
    if len(vin_id) < MIN_VIN_LENGTH:
        return None, {}
    s, e, pc, pcp = _range(start_d + " 00:00:00", end_d + " 23:59:59")
    sql = text(f"""
        WITH v AS (
            SELECT vin, MAX(park_name) AS park_name
            FROM {DIM}
            WHERE dt = (SELECT MAX(dt) FROM {DIM})
              AND vin_id LIKE :vid
            GROUP BY vin
            LIMIT 1
        ),
        km_agg AS (
            SELECT SUM(CAST(w.total_meter AS DOUBLE))/1000.0 AS km
            FROM {DWS} w JOIN v ON w.vin = v.vin
            WHERE w.dt BETWEEN :start_d AND :end_d
              AND CAST(w.total_meter AS DOUBLE) > 0
        ),
        fault_agg AS (
            SELECT COUNT(*) AS cnt
            FROM {DWD} d JOIN v ON d.vin = v.vin
            WHERE d.kafka_time_string BETWEEN :start_ts AND :end_ts{pc}
              AND d.state = 1 {DWD_CLEAN}
        )
        SELECT v.vin AS real_vin, v.park_name, COALESCE(k.km, 0) AS km, COALESCE(f.cnt, 0) AS fault_cnt,
               CASE WHEN COALESCE(k.km, 0) >= 0.5
                    THEN ROUND(f.cnt / k.km, 4) ELSE NULL END AS rate
        FROM v LEFT JOIN km_agg k ON 1=1 LEFT JOIN fault_agg f ON 1=1
    """)
    params = {
        "vid": f"%{vin_id}%",
        "start_d": s[:10], "end_d": e[:10],
        "start_ts": s, "end_ts": e,
        **pcp,
    }
    return sql, params


def vehicle_parts_history_sql(real_vin: str):
    """查询单车的部件版本历史（按时间倒序，最多取最近 30 条快照）。
    用于生成'当前版本 + 前一版本 + 更新日期'。
    注：查全历史最新版本（无时间限制），前端取最新 30 条快照中第一条非空值作为"当前版本"。
    """
    cols = ", ".join(f"{col} AS {key}_ver" for key, (col, _) in PARTS.items())
    sql = text(f"""
        SELECT DATE(date_upd) AS dt, {cols}
        FROM {VER}
        WHERE vehicle_vin = :vin
        ORDER BY date_upd DESC
        LIMIT 30
    """)
    return sql, {"vin": real_vin}
