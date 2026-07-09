# -*- coding: utf-8 -*-
"""
Step 1 连通性探查脚本
运行: cd backend && python -m tests.test_db_conn
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import socket
import pymysql

HOST = "your-doris-host"
PORT = 9030
USER = "your-db-user"
PASSWORD = "your-db-password"

def check_tcp():
    print(f"\n[1] TCP 连通性测试 {HOST}:{PORT} ...")
    s = socket.socket()
    s.settimeout(5)
    r = s.connect_ex((HOST, PORT))
    s.close()
    if r == 0:
        print("    ✅ 端口可达")
        return True
    else:
        print(f"    ❌ 端口不通 (error code {r})")
        print("    建议: 确认是否在内网环境，或配置 VPN/SSH 隧道")
        return False

def check_db():
    print(f"\n[2] 数据库连接测试 ...")
    try:
        conn = pymysql.connect(
            host=HOST, port=PORT, user=USER, password=PASSWORD,
            charset="utf8mb4", connect_timeout=8
        )
        cur = conn.cursor()
        cur.execute("SELECT 1")
        print(f"    ✅ SELECT 1 = {cur.fetchone()[0]}")

        print("\n[3] 列出所有数据库:")
        cur.execute("SHOW DATABASES")
        dbs = [r[0] for r in cur.fetchall()]
        for db in dbs:
            print(f"    - {db}")

        print("\n[4] 各库的表:")
        keywords = ["error","fault","alarm","vehicle","car","故障","报错","车辆","warn"]
        for db in dbs:
            if db in ("information_schema","mysql","performance_schema","sys","_statistics_"):
                continue
            try:
                cur.execute(f"SHOW TABLES FROM `{db}`")
                tables = [r[0] for r in cur.fetchall()]
                if tables:
                    print(f"\n  数据库: {db}")
                    for t in tables:
                        flag = " ⭐" if any(k in t.lower() for k in keywords) else ""
                        print(f"    - {t}{flag}")
                    # 对有星的表做 DESCRIBE
                    starred = [t for t in tables if any(k in t.lower() for k in keywords)]
                    for t in starred:
                        print(f"\n  DESCRIBE {db}.{t}:")
                        cur.execute(f"DESCRIBE `{db}`.`{t}`")
                        for row in cur.fetchall():
                            print(f"    {row}")
                        cur.execute(f"SELECT COUNT(*) FROM `{db}`.`{t}`")
                        cnt = cur.fetchone()[0]
                        print(f"    行数: {cnt}")
                        cur.execute(f"SELECT * FROM `{db}`.`{t}` LIMIT 3")
                        samples = cur.fetchall()
                        print(f"    样本(3行):")
                        for s in samples:
                            print(f"      {s}")
            except Exception as e:
                print(f"    (跳过 {db}: {e})")

        conn.close()
    except pymysql.Error as e:
        print(f"    ❌ 连接失败: {e}")

if __name__ == "__main__":
    ok = check_tcp()
    if ok:
        check_db()
    else:
        print("\n⚠️  TCP 不通，跳过 DB 连接测试")
        print("请先解决网络问题，再重新运行此脚本")
