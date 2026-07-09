from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.engine import Connection
from typing import Optional
from datetime import date
import logging
import csv
import io

from ..db import get_conn, ping_db
from ..schemas import Resp, TrendData
from ..queries import (
    summary_sql, error_types_sql, trend_sql, top_vehicles_sql,
    top_codes_sql, by_park_sql, breakdown_sql,
    records_count_sql, records_sql, error_rate_sql, avg_error_rate_sql,
    parks_list_sql, parks_search_sql, versions_list_sql, suppliers_list_sql,
    PARTS, part_versions_list_sql, heatmap_sql, vehicle_versions_sql,
    vehicle_profile_sql, vehicle_parts_history_sql, prev_range,
)
from ..config import settings

router = APIRouter(prefix="/api", tags=["stats"])
logger = logging.getLogger(__name__)


def _use_mock():
    return settings.use_mock


# 将 8 个部件版本查询参数解析为 {part_key: [ver, ...]} 字典
def _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver,
              aeb_ver, ehb_ver, epb_ver, eps_ver) -> dict:
    raw = dict(aurix=aurix_ver, mcu=mcu_ver, bcu=bcu_ver, vcu=vcu_ver,
               aeb=aeb_ver, ehb=ehb_ver, epb=epb_ver, eps=eps_ver)
    return {k: [v.strip() for v in val.split(',') if v.strip()]
            for k, val in raw.items() if val}


@router.get("/health")
def health():
    db_ok = False if _use_mock() else ping_db()
    return Resp(data={"db": "ok" if db_ok else "unavailable", "mock_mode": _use_mock()})


@router.get("/stats/summary")
def summary(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None), version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data={"total": 100000, "vehicle_count": 500, "type_count": 8,
                          "prev_total": 89000, "prev_vehicle_count": 515, "prev_type_count": 8})
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = summary_sql(start, end, park, supplier, vin, module, version, raw_vin=raw_vin, part_versions=pv)
        row = conn.execute(sql, params).fetchone()
        # 环比：查上一同长度周期
        ps, pe = prev_range(start, end)
        if ps is not None:
            sql2, params2 = summary_sql(ps, pe, park, supplier, vin, module, version, raw_vin=raw_vin, part_versions=pv)
            row2 = conn.execute(sql2, params2).fetchone()
            prev_total = row2.total
            prev_vehicle_count = row2.vehicle_count
            prev_type_count = row2.type_count
        else:
            # F-V-06: prev_range 收到非标准日期格式返回 (None, None)，prev 字段降级为 None
            prev_total = None
            prev_vehicle_count = None
            prev_type_count = None
        return Resp(data={
            "total": row.total, "vehicle_count": row.vehicle_count, "type_count": row.type_count,
            "prev_total": prev_total, "prev_vehicle_count": prev_vehicle_count, "prev_type_count": prev_type_count,
        })
    except Exception as e:
        logger.error("summary: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data={
            "total": 0, "vehicle_count": 0, "type_count": 0,
            "prev_total": None, "prev_vehicle_count": None, "prev_type_count": None,
        })


@router.get("/stats/error-types")
def error_types(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None), version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data=[{"name": "CAN-Aurix", "value": 3000}])
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = error_types_sql(start, end, park, supplier, vin, module, version, raw_vin=raw_vin, part_versions=pv)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[{"name": r.name, "value": r.value} for r in rows])
    except Exception as e:
        logger.error("error_types: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/stats/trend")
def trend(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    granularity: str = Query("day", pattern="^(day|hour)$"),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None), version: Optional[str] = Query(None),
    code: Optional[str] = Query(None), name: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data={"dates": [], "counts": []})
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = trend_sql(start, end, granularity, park, supplier, vin, module, version, raw_vin=raw_vin, part_versions=pv, code=code, name=name)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=TrendData(dates=[str(r.dt) for r in rows], counts=[r.cnt for r in rows]).model_dump())
    except Exception as e:
        logger.error("trend: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data={"dates": [], "counts": []})


@router.get("/stats/top-vehicles")
def top_vehicles(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    limit: int = Query(10, ge=1, le=100),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None), version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data=[])
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = top_vehicles_sql(start, end, limit, park, supplier, vin, module, version=version, raw_vin=raw_vin, part_versions=pv)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[{
            "vehicle_id": str(r.vehicle_id),
            "vin":        str(r.vin),
            "park_name":  str(r.park_name) if r.park_name else "",
            "count":      r.count,
            "modules":    str(r.modules) if r.modules else "",
            "km":         round(float(r.km), 1) if r.km else None,
        } for r in rows])
    except Exception as e:
        logger.error("top_vehicles: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/stats/top-codes")
def top_codes(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    limit: int = Query(10, ge=1, le=100),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None), version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data=[])
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = top_codes_sql(start, end, limit, park, supplier, vin, module, version=version, raw_vin=raw_vin, part_versions=pv)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[{"name": r.name, "value": r.value} for r in rows])
    except Exception as e:
        logger.error("top_codes: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/stats/by-park")
def by_park(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    limit: int = Query(15, ge=1, le=100),
    supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), module: Optional[str] = Query(None),
    raw_vin: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data=[])
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = by_park_sql(start, end, limit, supplier, vin, module, raw_vin=raw_vin, part_versions=pv)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[{"name": r.name, "value": r.value} for r in rows])
    except Exception as e:
        logger.error("by_park: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/stats/breakdown")
def breakdown(
    module: str = Query(..., min_length=1),
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data=[])
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = breakdown_sql(start, end, module, park, supplier, vin, raw_vin=raw_vin, part_versions=pv)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[{"name": r.name, "value": r.value} for r in rows])
    except Exception as e:
        logger.error("breakdown: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/records")
def records(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None),
    code: Optional[str] = Query(None), name: Optional[str] = Query(None),
    version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    show_parts: Optional[str] = Query(None),
    page: int = Query(1, ge=1), page_size: int = Query(1000, ge=1, le=100000),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data={"total": 0, "page": page, "page_size": page_size, "rows": []})
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        show_parts_list = [p.strip() for p in show_parts.split(',')
                           if p.strip() and p.strip() in PARTS] if show_parts else []
        csql, cp = records_count_sql(start, end, park, supplier, vin, raw_vin, module, code,
                                     name=name, version=version, part_versions=pv)
        total = conn.execute(csql, cp).fetchone().total
        sql, params = records_sql(start, end, page, page_size, park, supplier, vin, raw_vin,
                                  module, code, name=name, version=version,
                                  part_versions=pv, show_parts=show_parts_list)
        rows = conn.execute(sql, params).fetchall()
        data = []
        for r in rows:
            row = {
                "date_time":      str(r.date_time),
                "vin":            r.vin,
                "vin_id":         r.vin_id,
                "fault_module":   r.fault_module,
                "breakdown_name": r.breakdown_name,
                "breakdown_code": r.breakdown_code,
                "supplier_name":  r.supplier_name,
                "solution":       r.solution,
            }
            for part in show_parts_list:
                col = f"{part}_ver"
                row[col] = getattr(r, col, '') or ''
            data.append(row)
        return Resp(data={"total": total, "page": page, "page_size": page_size, "rows": data})
    except Exception as e:
        logger.error("records: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试",
                    data={"total": 0, "page": page, "page_size": page_size, "rows": []})


@router.get("/export/records")
def export_records(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None),
    code: Optional[str] = Query(None), name: Optional[str] = Query(None),
    version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    show_parts: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    # MOCK 模式：返回带表头的空 CSV，前端 window.open 也能正常下载
    if _use_mock():
        def _empty_csv():
            yield "报错时间,车辆ID,车辆VIN,故障模块,故障名称,故障码,供应商/车型,处理方案\r\n".encode('utf-8-sig')
        return StreamingResponse(
            _empty_csv(),
            media_type='text/csv; charset=utf-8',
            headers={'Content-Disposition': 'attachment; filename="records_mock.csv"'}
        )

    def safe_csv(val):
        s = str(val) if val is not None else ''
        if s and s[0] in ('=', '+', '-', '@', '\t', '\r', '\n'):
            s = "'" + s
        return s

    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        show_parts_list = [p.strip() for p in show_parts.split(',')
                           if p.strip() and p.strip() in PARTS] if show_parts else []
        sql, params = records_sql(start, end, 1, 100000, park, supplier, vin, raw_vin,
                                  module, code, name=name, version=version,
                                  part_versions=pv, show_parts=show_parts_list)
        rows = conn.execute(sql, params).fetchall()
        ver_headers = [PARTS[p][1] + '版本' for p in show_parts_list if p in PARTS]
        today = date.today().strftime('%Y%m%d')

        def generate():
            buf = io.StringIO()
            csv.writer(buf).writerow(
                ['报错时间', '车辆ID', '车辆VIN', '故障模块', '故障名称', '故障码', '供应商/车型', '处理方案']
                + ver_headers
            )
            yield ('﻿' + buf.getvalue()).encode('utf-8')
            for r in rows:
                buf = io.StringIO()
                ver_vals = [safe_csv(getattr(r, f"{p}_ver", '')) for p in show_parts_list if p in PARTS]
                csv.writer(buf).writerow(
                    ["'" + str(r.date_time), safe_csv(r.vin_id), safe_csv(r.vin),
                     safe_csv(r.fault_module), safe_csv(r.breakdown_name),
                     safe_csv(r.breakdown_code), safe_csv(r.supplier_name),
                     safe_csv(r.solution), *ver_vals]
                )
                yield buf.getvalue().encode('utf-8')

        return StreamingResponse(
            generate(),
            media_type='text/csv; charset=utf-8',
            headers={'Content-Disposition': f'attachment; filename="vehicle_fault_{today}.csv"'}
        )
    except Exception as e:
        logger.error("export: %s", e)
        return Resp(code=1, msg="导出失败", data=None)


@router.get("/stats/error-rate")
def error_rate(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    limit: int = Query(10, ge=1, le=100),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None), version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data=[])
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = error_rate_sql(start, end, limit, park, supplier, vin, module, version,
                                     raw_vin=raw_vin, part_versions=pv)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[{
            "vehicle_id": str(r.vehicle_id),
            "vin":        str(r.vin),
            "park_name":  str(r.park_name) if r.park_name else "",
            "error_count": r.error_count,
            "km":         round(float(r.km), 3),
            "rate":       round(float(r.rate), 4),
            "modules":    str(r.modules) if r.modules else "",
        } for r in rows])
    except Exception as e:
        logger.error("error_rate: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/stats/avg-error-rate")
def avg_error_rate(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None), version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        # rate = total_errors / total_km：保持分子分母自洽，便于前端展示与断言校验
        # 0.0032 * 3125000 = 10000；0.0029 * 3068965 ≈ 8900
        return Resp(data={"rate": 0.0032, "total_errors": 10000, "total_km": 3125000,
                          "prev_rate": 0.0029, "prev_total_errors": 8900, "prev_total_km": 3068965})
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        # 当前
        sql, params = avg_error_rate_sql(start, end, park, supplier, vin, module, version, raw_vin=raw_vin, part_versions=pv)
        row = conn.execute(sql, params).fetchone()
        total_km = float(row.total_km) if row.total_km else 0
        total_errors = int(row.total_errors) if row.total_errors else 0
        rate = total_errors / total_km if total_km > 0 else 0
        # 环比
        ps, pe = prev_range(start, end)
        if ps is not None:
            sql2, params2 = avg_error_rate_sql(ps, pe, park, supplier, vin, module, version, raw_vin=raw_vin, part_versions=pv)
            row2 = conn.execute(sql2, params2).fetchone()
            prev_km = float(row2.total_km) if row2.total_km else 0
            prev_errors = int(row2.total_errors) if row2.total_errors else 0
            prev_rate = prev_errors / prev_km if prev_km > 0 else 0
        else:
            # F-V-06: prev_range 收到非标准日期格式返回 (None, None)，prev 字段降级为 None
            prev_km = None
            prev_errors = None
            prev_rate = None
        return Resp(data={
            "rate": round(rate, 4), "total_errors": total_errors, "total_km": round(total_km, 1),
            "prev_rate": round(prev_rate, 4) if prev_rate is not None else None,
            "prev_total_errors": prev_errors,
            "prev_total_km": round(prev_km, 1) if prev_km is not None else None,
        })
    except Exception as e:
        logger.error("avg_error_rate: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data={
            "rate": 0, "total_errors": 0, "total_km": 0,
            "prev_rate": None, "prev_total_errors": None, "prev_total_km": None,
        })


@router.get("/stats/heatmap")
def heatmap(
    start: Optional[str] = Query(None), end: Optional[str] = Query(None),
    park: Optional[str] = Query(None), supplier: Optional[str] = Query(None),
    vin: Optional[str] = Query(None), raw_vin: Optional[str] = Query(None),
    module: Optional[str] = Query(None), version: Optional[str] = Query(None),
    aurix_ver: Optional[str] = Query(None), mcu_ver: Optional[str] = Query(None),
    bcu_ver: Optional[str] = Query(None),   vcu_ver: Optional[str] = Query(None),
    aeb_ver: Optional[str] = Query(None),   ehb_ver: Optional[str] = Query(None),
    epb_ver: Optional[str] = Query(None),   eps_ver: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data=[])
    try:
        pv = _parse_pv(aurix_ver, mcu_ver, bcu_ver, vcu_ver, aeb_ver, ehb_ver, epb_ver, eps_ver)
        sql, params = heatmap_sql(start, end, park, supplier, vin, module, version, raw_vin=raw_vin, part_versions=pv)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[{
            "dt": str(r.dt),
            "fault_cnt": r.fault_cnt,
            "km": round(float(r.km), 1) if r.km else 0,
            "rate": round(float(r.rate), 4) if r.rate else None,
        } for r in rows])
    except Exception as e:
        logger.error("heatmap: %s", e)
        return Resp(code=1, msg="查询失败", data=[])


@router.get("/stats/vehicle-versions")
def vehicle_versions(
    vin: str = Query(...),
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    conn: Connection = Depends(get_conn),
):
    if _use_mock():
        return Resp(data={"current": {}, "history": []})
    try:
        ds, de = start or "", end or ""
        if not ds:
            from datetime import date, timedelta
            de = str(date.today())
            ds = str(date.today() - timedelta(days=180))
        sql, params = vehicle_versions_sql(vin, ds, de)
        rows = conn.execute(sql, params).fetchall()
        if not rows:
            return Resp(data={"current": {}, "history": []})
        # 当前版本：取最后一条记录的各部件版本
        last = rows[-1]
        part_keys = list(PARTS.keys()) + ['ad', 'vci']
        part_labels = {k: v[1] for k, v in PARTS.items()}
        part_labels['ad'] = 'AD系统'
        part_labels['vci'] = 'VCI App'
        current = {f"{k}_ver": getattr(last, f"{k}_ver", None) or "" for k in part_keys}
        # 版本更新记录：相邻行对比，记录有变化的部件
        history = []
        prev = None
        for r in rows:
            entry = {"dt": str(r.dt), "changes": []}
            for k in part_keys:
                col = f"{k}_ver"
                val = getattr(r, col, None) or ""
                prev_val = getattr(prev, col, None) or "" if prev else None
                if prev is None:
                    entry["changes"].append({"part": part_labels.get(k, k), "from": None, "to": val})
                elif val != prev_val:
                    entry["changes"].append({"part": part_labels.get(k, k), "from": prev_val, "to": val})
            if prev is None or entry["changes"]:
                history.append(entry)
            prev = r
        return Resp(data={"current": current, "history": history})
    except Exception as e:
        logger.error("vehicle_versions: %s", e)
        return Resp(code=1, msg="查询失败", data={"current": {}, "history": []})


@router.get("/stats/vehicle-profile")
def vehicle_profile(
    vin_id: str = Query(..., min_length=4),
    conn: Connection = Depends(get_conn),
):
    """单车档案：园区/近7日里程/报错数/报错率 + 各部件当前版本(含上一版本和更新日期)"""
    if _use_mock():
        return Resp(data={"found": False})
    try:
        from datetime import date, timedelta
        end_d = str(date.today())
        start_d = str(date.today() - timedelta(days=6))  # 近7天：今天+前6天
        # 1. 查基础档案
        sql1, p1 = vehicle_profile_sql(vin_id, start_d, end_d)
        if sql1 is None:
            return Resp(data={"found": False, "msg": f"vin_id 长度不足，至少 {4} 个字符"})
        row = conn.execute(sql1, p1).fetchone()
        if not row or not row.real_vin:
            return Resp(data={"found": False, "msg": f"未找到车辆ID为 {vin_id} 的记录"})
        real_vin = row.real_vin
        # 2. 查部件版本历史，构造 { part_key: { current, previous, updated_at } }
        sql2, p2 = vehicle_parts_history_sql(real_vin)
        history = conn.execute(sql2, p2).fetchall()  # 按时间倒序
        parts = {}
        for pkey in PARTS.keys():
            col = f"{pkey}_ver"
            current = None
            current_dt = None
            previous = None
            previous_dt = None
            for r in history:
                v = getattr(r, col, None) or ""
                if not v:
                    continue
                if current is None:
                    current = v
                    current_dt = str(r.dt)
                elif v != current:
                    previous = v
                    previous_dt = str(r.dt)
                    break
            parts[pkey] = {
                "current": current or "",
                "current_dt": current_dt or "",
                "previous": previous or "",
                "previous_dt": previous_dt or "",
            }
        return Resp(data={
            "found": True,
            "vin_id": vin_id,
            "real_vin": real_vin,
            "park_name": row.park_name or "",
            "km": round(float(row.km), 1) if row.km else 0,
            "fault_cnt": row.fault_cnt or 0,
            "rate": round(float(row.rate), 4) if row.rate is not None else None,
            "start_d": start_d,
            "end_d": end_d,
            "parts": parts,
        })
    except Exception as e:
        logger.error("vehicle_profile: %s", e)
        return Resp(code=1, msg="查询失败", data={"found": False})


@router.get("/filter/parks")
def parks_list(conn: Connection = Depends(get_conn)):
    if _use_mock():
        return Resp(data=[])
    try:
        sql, params = parks_list_sql()
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[r.park_name for r in rows])
    except Exception as e:
        logger.error("parks_list: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/filter/parks/search")
def parks_search(q: str = Query(..., min_length=1), conn: Connection = Depends(get_conn)):
    if _use_mock():
        return Resp(data=[])
    try:
        sql, params = parks_search_sql(q)
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[r.park_name for r in rows])
    except Exception as e:
        logger.error("parks_search: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/filter/versions")
def versions_list(conn: Connection = Depends(get_conn)):
    if _use_mock():
        return Resp(data=[])
    try:
        sql, params = versions_list_sql()
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[{"version": r.version, "count": r.cnt} for r in rows])
    except Exception as e:
        logger.error("versions_list: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/filter/suppliers")
def suppliers_list(conn: Connection = Depends(get_conn)):
    if _use_mock():
        return Resp(data=[])
    try:
        sql, params = suppliers_list_sql()
        rows = conn.execute(sql, params).fetchall()
        return Resp(data=[r.supplier_name for r in rows])
    except Exception as e:
        logger.error("suppliers_list: %s", e)
        return Resp(code=1, msg="查询失败，请稍后重试", data=[])


@router.get("/filter/part-versions")
def part_versions_list(conn: Connection = Depends(get_conn)):
    if _use_mock():
        return Resp(data={k: [] for k in PARTS})
    result = {}
    for part_key in PARTS:
        try:
            sql, params = part_versions_list_sql(part_key)
            rows = conn.execute(sql, params).fetchall()
            result[part_key] = [r.ver for r in rows]
        except Exception as e:
            logger.error("part_versions_list %s: %s", part_key, e)
            result[part_key] = []
    return Resp(data=result)
