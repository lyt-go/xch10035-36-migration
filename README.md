# 古树名木保护管理系统

古树保护工程师、巡护技师和养护专员共同管理古树名木保护信息，记录生长监测数据，制定养护方案后按规程编制保护档案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 古树登记 | `tree_register` | 古树档案 | 古树编号、树种名称、树龄估算 |
| 生长监测 | `growth_monitor` | 监测记录 | 监测编号、古树编号、新梢长度 |
| 土壤检测 | `soil_test` | 检测记录 | 检测编号、古树编号、有机质含量 |
| 养护方案 | `conserve_plan` | 养护方案 | 方案编号、古树编号、养护类型 |
| 病虫害防治 | `pest_control` | 防治记录 | 防治编号、古树编号、害虫种类 |
| 空洞探测 | `cavity_detect` | 探测记录 | 探测编号、古树编号、探测方法 |
| 修剪记录 | `pruning_record` | 修剪记录 | 修剪编号、古树编号、修剪部位 |
| 支撑加固 | `support_install` | 加固记录 | 加固编号、古树编号、支撑类型 |
| 根系保护 | `root_protect` | 保护记录 | 记录编号、古树编号、根系裸露 |
| 树干测量 | `trunk_measure` | 测量记录 | 测量编号、古树编号、胸径CM |
| 叶片分析 | `leaf_analysis` | 分析记录 | 分析编号、古树编号、叶片含氮 |
| 灌溉记录 | `irrigation_log` | 灌溉记录 | 灌溉编号、古树编号、灌溉方式 |
| 铭牌管理 | `heritage_sign` | 铭牌档案 | 铭牌编号、古树编号、铭牌材质 |
| 光照条件 | `light_condition` | 光照记录 | 记录编号、古树编号、光照强度 |
| 风险评估 | `risk_assess` | 评估记录 | 评估编号、古树编号、倒伏风险 |
| 施肥方案 | `fertilizer_plan` | 施肥记录 | 施肥编号、古树编号、肥料类型 |
| 周边环境 | `surround_env` | 环境记录 | 记录编号、古树编号、硬化面积 |
| 繁殖培育 | `propagation` | 繁殖记录 | 繁殖编号、母树编号、繁殖方式 |
| 应急救护 | `emergency_rescue` | 救护记录 | 救护编号、古树编号、受灾类型 |
| 保护档案 | `archive_report` | 档案记录 | 档案编号、古树编号、档案类型 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 应急救护时间线（处置开始 / 完工 / 观察起点）

旧库的「救护日期」是单个文本字段（例如只填 `09:00`）。系统在保留原文的前提下，
把救护时间升级为三个可分别保存的结构化时间，落在 SQLite 关系表
（`rescue_time_events`、`rescue_migration_ledger`、`observation_tasks`、
`handoff_vouchers`）中，与 `modules` 文档表共存：

- **处置开始 / 完工时间 / 观察起点** 独立存储；`09:00` 这类纯时刻只能解释为处置开始，
  完工与观察起点作为**具体缺项**写入迁移台账，绝不把开始处理当作观察已开始。
- 迁移**可中断续跑、按案幂等**：已完整迁移的旧案跳过，部分迁移的旧案再跑时接续补齐；
  已确认的补传不会重复生成观察任务，已被现场确认的时间拒绝被旧值覆盖。
- 观察起点确认后才为承接班组生成观察任务；同班组其它在办任务的观察窗口重叠时标记
  「冲突」并记录冲突对象，已接走/已交回的班组分配履历只改状态不删除。
- 养护方案凭**观察期交割凭据**接走（需先有观察起点）/交回现场观察；救护端可查本案
  下一次实际由谁接手、采用的时间和实际接班任务数。

接口前缀 `/api/rescue`：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/migration/run` | 运行/断点续跑迁移，可带 `rescue_id` 只迁单案 |
| GET | `/migration/ledger` | 迁移台账（原文、缺项、批次、状态） |
| GET | `/{rescue_id}/timeline` | 本案结构化时间、缺项、观察任务与凭据 |
| POST | `/{rescue_id}/backfill` | 补传 `field`（处置开始/完工时间/观察起点）与 `value` |
| POST | `/{rescue_id}/handoff/take` | 养护方案凭交割凭据接走现场观察 |
| POST | `/{rescue_id}/handoff/return` | 养护班交回现场观察 |
| GET | `/{rescue_id}/handoff` | 养护交接详情（原班是否仍负责） |
| GET | `/{rescue_id}/next-takeover` | 下一次实际接班班组、采用时间、接班任务数 |
