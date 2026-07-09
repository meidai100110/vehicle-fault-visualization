# 变更日志

> 注：历史辅助文档 STRUCTURE.md / CLAUDE.md 已不在本仓库中。

## v2.6 (2026-07-08) — SQL 参数彻底隔离 + 事务化 + UX

### SQL 参数彻底隔离
- F-V-01: `_rename_clause` 辅助函数——heatmap_sql km 子查询所有参数（不只时间参数）彻底隔离，防止同名绑定参数冲突
- F5: `_rename_clause` docstring 加字面量风险警告

### 事务化
- F1: `change_password` 加 `BEGIN IMMEDIATE` 事务，对齐 login 风格

### UX
- F2: 改密成功后先弹 toast 提示再 `reload`，体验与其他操作统一

### 其他
- F-V-02: `must_change_password` 首屏时序修复——`DOMContentLoaded` 不再直接 `loadAll`，改为 `/auth/me` 成功且 `must_change=false` 才调 `loadAll`（index.html 逻辑调整）
- F-V-06: `prev_range` 加 `try/except`，非标准日期返回 `(None, None)`；stats.py summary / avg-error-rate 加 None 分支降级（prev 字段置 null）
- F3: `.gitignore` 追加 `backend/users.db*` 通配符（覆盖 WAL/SHM 文件）

涉及文件：queries.py / backend/app/routers/stats.py / auth.py / frontend/index.html / .gitignore

---

## v2.5 (2026-07-08) — KPI 环比 + SQL 严密性 + 收尾清理

### KPI 环比（批 12）
- queries.py 新增 `prev_range()` 工具函数，计算等长上一时间窗口
- stats.py `summary` + `avg-error-rate` 路由加环比：每次请求额外跑一次 SQL，返回 `prev_total / prev_vehicle_count / prev_type_count / prev_rate / prev_total_errors / prev_total_km`
- index.html 加 4 个 hint 元素（`hintTotal` / `hintVehicles` / `hintTypes` / `hintRate`）
- style.css 加 `.up` / `.down` / `.flat` 颜色类（红/绿/灰）
- charts.js 新增 `calcChange` + `_fillHint` 工具函数；版本号刷到 1788700000

### avg-error-rate 参数扩展
- stats.py avg-error-rate 路由暴露 8 个部件版本 Query 参数（`aurix_ver` ~ `eps_ver`）

### 死代码清理
- queries.py 删除 `_pv_clause` 函数
- stats.py 删除 `_PV_PARAMS` 常量

### SQL 严密性（批 14）
- H-2: `top_vehicles` INNER JOIN → LEFT JOIN（保留无里程车辆，避免漏排）
- H-3: `avg_error_rate` km_agg 加 `HAVING >= 0.5`（与 error_rate_sql 口径一致）
- H-4: heatmap_sql km 子查询同名参数 `:start/:end/:pc_start/:pc_end` 重命名为 `:km_*`
- M-2: `must_change_password` 白名单扩展（`/auth/me` + `/auth/logout`）
- M-3: `init_db` 迁移警告 docstring + `logger.warning`
- L-2: multiselect.js 服务端搜索 `options` 不累积历史（每次覆盖）
- L-3: `applyTheme` 改用 `documentElement` 统一设置主题属性

### 安全/前端
- admin.html 检查 403 + `X-Must-Change-Password` 头（批 12）；index.html + query.html 同款检查（批 13）
- stats.py MOCK 数据自洽（`rate = 10000/3125000 = 0.0032`）

涉及文件：queries.py / stats.py / multiselect.js / charts.js / style.css / index.html / query.html / admin.html

---

## v2.4 (2026-07-08) — 界面重构 + 数据准确度修复

### 界面重构（批 8）
- 主页/明细页筛选栏从横排两行 → 左侧可折叠边栏（新增 `.main-grid` / `.filter-panel` / `.filter-panel-inner` / `.filter-toggle` / `.collapsed-hint` CSS 类；`toggleFilterPanel` 函数）
- 概览部件：3 卡片 → 4 KPI 卡片（新增"总报错率" sumRate），彩色顶条 + 图标 + 大字号
- 热力图从 summary-bar 内移出 → KPI 卡片下方独立行（`.heatmap-bar`）
- style.css 新增 CSS 变量 `--btn-teal` / `--shadow-md` / `--shadow-lg`
- api.js 新增 `avgErrorRate` 方法；版本号刷新到 1788500000

### avg-error-rate 恢复 + park bug 修复（批 8）
- queries.py `avg_error_rate_sql` 恢复
- park 参数真修：加 `_park_clause` + dim JOIN（学 error_rate_sql 模式）
- stats.py 恢复 `/api/stats/avg-error-rate` 路由

### 数据准确度修复（批 10）
- R-F1: `avg_error_rate_sql` version 过滤下推到内层子查询，alias 改为 `'d'`
- R-F2: `avg_error_rate_sql` LEFT JOIN → JOIN + `total_meter > 0`（防报错率高估）
- E-F1: `vehicle_profile_sql` VIN 精确匹配 → LIKE 模糊 + `< 4` 长度防御；stats.py 路由 `min_length=1→4` + None 兜底
- E-F2: `vehicle_profile_sql` fault_agg 时间口径统一（用 `_range()` 的 pc 分区裁剪，与 top_vehicles 对齐）
- E-F4: km 阈值对齐 error_rate_sql（`>= 0.5`）
- E-F5: `vehicle_parts_history_sql` docstring 说明全历史查询语义
- stats.py breakdown module 参数 `min_length=1`
- 前端清理：删过时 hint / 死节点 / 回退无关版本号（R-F3/R-F4/R-F5）

### 深查全修批（批 11）
- D-A F1（严重）: `avg_error_rate_sql` SUM 重复累加 N 倍 bug 修复（两段式聚合：km_agg 子查询独立 `GROUP BY vin`）
- D-B F3: heatmap_sql km 分子分母口径修复（有筛选时 km 子查询下推 vin 集合）
- D-B F2: `top_vehicles` LEFT JOIN → INNER JOIN（当时；后在批 14 H-2 又改回 LEFT JOIN）
- D-B F1: heatmap part_versions 改精确快照（用 `_part_ver_join` 而非 `_pv_clause`）
- D-B F5: `avg_error_rate_sql` 加 `part_versions` 参数
- D-C M1: `must_change_password` 后端拦截（middleware + `get_current_user` 双层）
- D-C M4: `renderHBar` tooltip 加 `esc` 防 XSS
- D-D F-1: MOCK 模式 `get_conn` 短路（`if settings.use_mock: yield None; return`）
- D-D F-2: `/api/export/records` MOCK 短路返回空 CSV
- D-D F-3: 删 6 个死配置字段（`db_table` / `col_type` / `col_time` / `col_vehicle` / `refresh_interval` / `api_token`）；Settings 加 `extra="ignore"` 兼容老 .env
- CORS_ORIGINS 改为从 env 读取
- `fixTime` 非法日期回退
- `applyTheme` `_pendingThemeReload` 时序修复
- `api.changePassword` 401 跳登录
- admin.html u.id 加 esc

涉及文件：queries.py / stats.py / api.js / charts.js / style.css / index.html / query.html / admin.html / config.py / main.py

---

## v2.3 (2026-07-07) — 数据准确度验证 + 前端运行顺畅度 + 布局优化

### 数据准确度（连真实 Doris 库验证）
- F1: _range() 起止倒置分支时间补全顺序修复——先交换裸入参再补时间，避免 s 携带 23:59:59 漏掉起始日整天数据
- 真实数据验证确认 B16/B17/B18/B19 模块归一化有效（数据库混存 CAN_Aurix/CAN-Aurix 等三组双拼写）
- 真实数据验证确认 B2 时区修复方向正确（kafka_time_string 存东八区本地时间）
- 真实数据验证确认里程两段式 JOIN 正确（朴素 JOIN 误差 1651 倍）

### 前端运行顺畅度
- auto 模式 URL 参数预填失效修复——suppliers/partVersions fetch then 回调里 setOptions 后立即 setSelected（方案 D，不碰 multiselect.js 核心）
- A: ResizeObserver + resize 监听外部变量化，主题切换重建前 disconnect（charts.js heatmapRO/heatmapResizeHandler + query.html qTrendRO/qTrendResizeHandler）
- B: 多选下拉/pv-panel scroll 关闭——multiselect.js window scroll capture + target 判断跳过 ms-list；pv-panel once: true scroll
- C-5: 主页 7 个 ECharts 实例 IntersectionObserver 懒加载——进入视口前 50px 才 init，不支持 IO 时回退同步 init
- F-1: 提取 _attachRO 工具函数——IO 回调/回退分支/_fire 三处统一调用，_fire 绕过 IO 重建实例时也能挂 RO

### 布局优化
- C-1: query.html qPageSize 选项 100000→50000（避免 10 万行 DOM 卡死）
- C-2: login.html 引入 style.css + 硬编码色全替换 CSS 变量（F-I-25 遗留修复）+ style.css 新增 --btn-disabled/--text-error
- C-3: query.html 表格首列 sticky（横向滚动时前 2 列固定）
- C-4: index.html heatmap 高度 80px→150px（提升可读性）
- F-2: query.html sticky 数据行背景用 --bg-card（与卡片一致）
- F-3: query.html 第 2 列 left:48px→60px（消除 5 位数行号遮挡）

### 文档
- F3 state 语义记录（见 STRUCTURE.md §5 / CLAUDE.md §5）
- F2 parks DWD_CLEAN 过滤决策记录（103 个园区消失是预期，脏数据）

涉及文件：queries.py / query.html / index.html / login.html / style.css / charts.js / multiselect.js / STRUCTURE.md / CLAUDE.md / CHANGELOG.md

### 已知遗留（未修，记入待办）
- F-03/N1: 热力图路径 charts.js:292,351,352 仍用 toISOString()（与 B2 同源时区 bug，但 B2 已修 fmtDate 主路径，热力图路径未覆盖）
- F-02/N2: 三处 esc 守卫不一致（charts 严格 vs admin/query 宽松，当前无触发场景）
- F2: update_user is_active=0 不即时清 sessions（verify_token 兜底，安全）
- F3: _prune_stale 每请求扫三字典（小规模无影响）
- apiFetch 4xx/429 response body msg 被丢弃（用户只看到"加载失败"）
- changepwd.js 401 显示"网络错误"而非引导重新登录
- top-vehicles modules 字段始终空字符串（死字段）
- F-3 第 2 列 left:60px 假设第 1 列宽 60px（设计假设，非 bug）

---

## v2.2 (2026-07-06) — 19 项 bug 修复合集

auth 事务化/模块归一化/时区/CSV 导出兜底等 + 文档对齐

涉及文件：auth.py / auth_routes.py / main.py / queries.py / stats.py / api.js / charts.js / query.html / index.html / STRUCTURE.md / CLAUDE.md / CHANGELOG.md
