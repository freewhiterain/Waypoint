# WayPoint · 多 Agent 旅行规划助手

[![CI](https://github.com/freewhiterain/Waypoint/actions/workflows/ci.yml/badge.svg)](https://github.com/freewhiterain/Waypoint/actions/workflows/ci.yml)

**用一句话说清想去哪，在地图上看每天怎么走。** WayPoint 把目的地、同行人数、到离时间和预算整理成一张确认卡。你可以先核对条件，再看逐日路线、餐宿和费用，随时替换一站或腾出半天。

项目用 **LangGraph** 协调五类研究任务。模型从有来源的候选地点里选点，排程器检查开放时间、路程和预算。仓库内置 10 座城市的 [11,934 条地点记录](#数据来源与边界)。

[界面预览](#界面预览) · [杭州两日游示例](#杭州两日游示例) · [快速开始](#快速开始) · [架构](#架构) · [测试与评测](#测试与评测) · [主要接口](#主要接口)

## 界面预览

下图展示 [WayPoint 在线版](https://waypoint.whiterain5.cn/) 的界面。点击截图可查看大图。

| 旅行灵感 · 从城市卡片选路线 | 夜间模式 · 选日期、人数和偏好 |
| --- | --- |
| ![日间首页的规划输入框和杭州、大理、成都、北京四张旅行灵感卡片](assets/screenshots/explore-day.jpg) | ![夜间首页已填入杭州两日游需求，选中 4 月 10 日出发、两人同行和慢游](assets/screenshots/explore-night.jpg) |
| **杭州两日游 · 核对行程和费用** | **逐日地图 · 查看住宿和各站顺序** |
| ![左侧确认出行条件，右侧列出杭州两日游的费用估算和第一天的游览安排](assets/screenshots/hangzhou-itinerary.jpg) | ![杭州西湖周边的行程地图，蓝色和绿色编号分别对应第一天和第二天的停靠点](assets/screenshots/hangzhou-map.jpg) |

行程和地图使用演示数据。两人住一间房，门票 110 元、餐饮 646 元、住宿一晚 482 元，合计 **1,238 元**，未计交通费。地图虚线表示游览顺序，实际路线请以导航为准。

## 杭州两日游示例

> 两个人去杭州玩两天，第一天 10:30 到，第二天 17:00 离开。想逛西湖、去龙井村喝茶，节奏轻松一点。两人预算共 2,000 元，不吃辣。

在确认卡里选好出发日期，核对时间和人数，再提交规划。拿到草稿后，可以用下面三个问题检查安排。

| 想知道什么 | 在哪里看 | 可以怎么改 |
| --- | --- | --- |
| 第一天赶得上吗？ | 时间线会按抵达时间、已知路程和开放区间筛选首站。 | 抵达时间改为 13:00，再看上午的安排是否移除。 |
| 预算够两个人用吗？ | 门票、餐费按人数算，住宿按一间房的晚数算。未标价的项目和交通费没有计入合计。 | 对照省钱版，看看换了哪些餐厅或景点。 |
| 第二天能按时离开吗？ | 17:00 离开时，排程至少留出 30 分钟机动时间。到车站或机场的路程需要另外核实。 | 在草稿里试用半日备选，或手动移除一站。 |

这段话可以直接拿来体验，具体景点取决于候选数据。遇到必去地点没排上、预算超出或某段路程未知，先看草稿的核对清单。改动后，系统会按新版本重新检查。

## 功能一览

| 旅行阶段 | 可以做什么 | 实现入口 |
| --- | --- | --- |
| 选目的地 | 问天气、查资料、比较路程，或者按偏好推荐城市。问答最多进行 4 轮工具调用。 | [主 Agent](app/services/main_agent.py) · [ReAct 问答](app/services/react_agent.py) |
| 整理计划 | 粘贴攻略，或从航班、车票和酒店确认信息中提取条件。可按城市分段规划。 | [文本导入](app/services/imports.py) · [多城规划](app/services/multi_city.py) |
| 确认要求 | 只补缺失的条件。确认卡的改动优先于本次对话，已确认的长期偏好只补空缺，也可以单次关闭。 | [需求合并](app/planning/intake.py) · [偏好读取](app/memory/defaults.py) |
| 生成路线 | 按依赖并行查询景点、住宿、美食和天气，拿到候选地点后再算交通。明确当天往返时跳过住宿。 | [任务分组](app/agents/planner.py) · [调度图](app/agents/supervisor.py) |
| 调整草稿 | 交换两天的安排、替换或删除一站、增加自选停靠点，或试试室内备选、半日游、轻松版和省钱版。 | [行程编辑](app/services/plan_editor.py) · [费用估算](app/agents/trip_cost.py) |
| 保存与分享 | 保存正式行程、查看足迹，或创建可撤销的只读快照。拿到链接的人可以查看快照，分享前请检查内容。 | [行程接口](app/api/v1/planning.py) · [分享接口](app/api/v1/shares.py) |

## 架构

“想吃当地菜”影响候选餐厅，“下午五点要走”决定当天最晚能排到几点。模型选点时只返回候选 ID，代码根据地点库中的字段计算路程、时间和费用。最后由模型为已经排好的时段补充描述。

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="assets/architecture/waypoint-mobile-dark.png">
  <source media="(max-width: 600px)" srcset="assets/architecture/waypoint-mobile-light.png">
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/waypoint-dark.png">
  <img src="assets/architecture/waypoint-light.png" alt="WayPoint 旅行规划系统架构。主 Agent 将问答交给 ReAct，用户确认需求后由 LangGraph 分批调度景点、美食、住宿、交通和天气研究。核验来源后，模型选点，代码排程并校验，进度与行程通过 SSE 返回前端。">
</picture>

### 分层架构详图

![WayPoint 分层架构。前端通过 FastAPI 提交需求，LangGraph 调度研究和排程，SSE 返回进度与行程。下方列出地点库、PostgreSQL、Redis 及外部服务。](assets/architecture/waypoint-layers.png)

### 一次规划的数据流

1. **把口语变成条件。** [槽位校验](app/services/slots.py)核对用户表达，确认卡可以纠正识别结果。换城市时去掉旧城市的必去、避开和到离时间，缩短天数时移除超出范围的休息日。
2. **保留地点依据。** [地点库](data/places/README.md)覆盖的城市直接读取名称、坐标、开放时间和价格。库外城市依赖可检索的资料。证据不足的地点或属性会被过滤，数据不完整时仍可能留下待核实项。
3. **把路程计入选择。** [交通代价](app/agents/itinerary/travel.py)区分可展示的耗时和用于内部排序的估算。优先使用交通图谱和高德路线，缺少数据时可用坐标估算。地图上的顺序线只用于查看行程。
4. **检查后再交付。** [编排器](app/agents/itinerary/planner.py)最多进行 3 轮选点、排程与检查。模型选点失败时可按规则选点。路程或预算仍有问题时，[修复逻辑](app/agents/itinerary/repair.py)会尝试去掉偏远景点或降低开销。
5. **改完重算。** 新生成、手动编辑和多城合并的草稿都经过 [finalize_plan](app/planning/output.py)。它先处理到离时间，再重算本版的 `review_notes`，原始数据源的提示保留在 `warnings` 中。

## 文档

- [行程确认、记忆与交付](docs/planning-contract.md) 说明条件如何进入排程、如何覆盖长期偏好，以及如何在本机验证两次连续规划
- [系统架构](docs/architecture.md)：一条消息从 SSE 接口到 Supervisor 图、子 Agent、MCP、搜索降级与缓存、高德路线，再推回前端
- [行程编排引擎](docs/planning-engine.md)：选点 → 排程 → 检查的每个阶段、关键规则，以及为什么确定性优先
- [评测体系](docs/evaluation.md)：可判定约束、固定场景与模拟用户（DR/EPR/LPR/FPR、pass^k）、模型评审及其局限、已记录的结果

## 快速开始

### 1. 准备环境

以下命令适用于 Windows PowerShell。需要 Git、Python 3.11+、Node.js 18+ 和运行中的 Docker Desktop。已有仓库时直接在仓库根目录开始，已有 `.env` 时保留原配置。

```powershell
git clone https://github.com/freewhiterain/Waypoint.git
Set-Location Waypoint
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

### 2. 配置并启动

打开 [`.env.example`](.env.example) 的本地副本 `.env`。第一次运行时，先核对以下几项。

| 配置 | 建议 |
| --- | --- |
| `POSTGRES_PORT` | **用 `start.bat` 新建数据库容器时填 `15432`。** 脚本把主机的 15432 映射到容器的 5432，示例文件填的是 5432。已有数据库按实际端口填写。 |
| `JWT_SECRET_KEY` | 使用独立随机值。可在本机运行 `python -c "import secrets; print(secrets.token_hex(32))"` 生成。 |
| `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL` | 要体验完整对话和选点，请配置支持结构化输出的 OpenAI 兼容模型。模型不可用时，部分环节可以回退到规则。 |
| `ENABLE_EXTERNAL_TOOLS` | 默认关闭。需要查询天气、路线和联网资料时设为 `true`，再按需填写 `AMAP_API_KEY` 或搜索服务配置。 |

```powershell
.\start.bat
```

[启动脚本](start.bat)会启动 PostgreSQL 17（pgvector）和 Redis，初始化数据库，在缺少前端构建产物时构建网页，随后启动 API。脚本会发布数据库和缓存端口，请在隔离的开发环境使用。密钥只写入本地配置。

打开 [规划页](http://localhost:18000/ui/) 查看应用，访问 [API 文档](http://localhost:18000/docs) 或 [健康检查](http://localhost:18000/api/v1/health/detail) 确认服务状态。

### 手动启动

已有 PostgreSQL（含 pgvector）和 Redis 时，在仓库根目录核对连接配置，用虚拟环境里的 Python 运行以下命令。`scripts.serve_local` 只监听本机回环地址。

```powershell
.\.venv\Scripts\python.exe scripts/init_db.py
Set-Location web
npm ci
npm run build
Set-Location ..
.\.venv\Scripts\python.exe -m scripts.serve_local
```

开发前端时，在 `web/` 目录执行 `npm run dev`，访问 [Vite 开发页](http://localhost:5173/ui/)。`/api` 自动代理到 18000 端口。

如需检查模型连接和结构化输出，在虚拟环境运行 `python scripts/test_llm.py`，该步骤会调用模型。使用默认的 DeepSeek 配置时，可先保留 `LLM_DISABLE_THINKING=true`。

<details>
<summary>可选配置 · 为知识库建立向量索引</summary>

4 GB 服务器可通过 OpenAI 兼容的 Embedding API 生成文档向量和查询向量。下面以阿里云百炼北京地域为例，其他服务商可替换地址、模型和密钥。地址填到 API 根路径，客户端会追加 `/embeddings`。[百炼接口文档](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai)

```dotenv
EMBEDDING_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_MODEL=text-embedding-v4
EMBEDDING_API_KEY=替换为向量服务的密钥
EMBEDDING_BATCH_SIZE=10
ENABLE_CROSS_ENCODER_RERANK=false
```

在项目根目录执行 `python scripts/init_rag.py`，将 `data/documents/` 的文本分块发送给向量服务，索引保存在服务器的 `data/vectorstore/`。查询时只需为检索文本生成向量。切换服务地址或模型后重新执行建库命令，再重启应用。每套配置使用独立的索引集合；缺少索引、云端密钥或查询接口不可用时，检索会回退到 BM25。

已有本机 Ollama 环境可以沿用原地址和模型。4 GB 部署使用默认的词项重排。若要开启本地 CrossEncoder 重排，先安装 `pip install ".[rerank]"`。

</details>

## 测试与评测

要先验证杭州示例里的时间和修改逻辑，可以只跑 [时间窗口](tests/test_trip_window.py)、[行程编辑](tests/test_plan_editor.py) 和 [草稿核对](tests/test_trip_quality.py) 三组测试。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_trip_window.py tests/test_plan_editor.py tests/test_trip_quality.py
```

其余命令在已激活的虚拟环境中运行。对话评测需要启动服务，模拟用户和模型评审可能消耗 API 额度。

```powershell
python -m ruff check app scripts tests    # 未使用的导入与变量、未定义名称和基础语法检查
python -m pytest -q                       # 单元 + 集成测试（默认跳过需要真实模型和网络的用例）
python scripts/eval_dialogues.py          # 端到端对话评测，需先启动服务
python scripts/eval_dialogues.py --no-plan  # 只看路由和表单预填，不跑规划
python scripts/eval_dialogues.py --repeat 3 # 每个场景跑 3 次，报告 pass^3
python scripts/eval_simulated_users.py      # 模型扮演用户的多轮对话评测
python scripts/judge_plans.py               # 模型给行程的路线/节奏/贴合/描述打分，挑出该细看的
```

评测设计参考 [ChinaTravel](https://arxiv.org/abs/2412.13682)（ICLR 2026）和 [τ-bench](https://github.com/sierra-research/tau-bench)。

| 层 | 工具 | 测什么 |
| --- | --- | --- |
| 可判定约束 | [plan_checks.py](app/evaluation/plan_checks.py) | 比对地点库和行程里的票价、开放时间，检查天数、日期、重复地点、必去与避开要求、休息日和用餐安排。 |
| 固定台词场景 | [eval_dialogues.py](scripts/eval_dialogues.py) | 27 个场景覆盖条件补充、临时换城市、多城和规划后修改等。分别报告交付率 DR、环境通过率 EPR、逻辑通过率 LPR 和最终通过率 FPR。 |
| 模拟用户 | [eval_simulated_users.py](scripts/eval_simulated_users.py) | 给模型一个隐藏目标和说话风格，让它在多轮对话中临时组织语言，检查需求理解和行程交付。 |
| 模型评审 | [judge_plans.py](scripts/judge_plans.py) | 对路线、节奏、贴合度和描述分别打 1 到 5 分，用于筛选需要人工复核的行程。分数未与人工标注校准。 |

模型输出有随机性。`--repeat N` 报告 pass^N（N 次全过的场景占比），并列出时好时坏的场景。
调优流程按 [error analysis](https://hamel.dev/blog/posts/evals-faq/why-is-error-analysis-so-important-in-llm-evals-and-how-is-it-performed.html)
的做法：读失败的完整对话（`logs/*.json`），找第一个出错的环节，归类计数，先修最常见的一类，并把它固化成单元测试。

## 项目结构

```
app/
├── api/           FastAPI 路由：只做鉴权、归属校验和响应封装
├── services/      业务流程：一轮对话（chat_flow）、表单提交与规划（trip_form）、
│                  主 Agent（意图 + 槽位）、ReAct 问答、需求抽取（requirements）、行程渲染（plan_render）
├── agents/        Supervisor 图、五个子 Agent、行程编排、交通耗时、交通图谱
├── core/          LLM 工厂、Checkpointer、Store
├── research/      深度搜索子图
├── rag/           文档加载、父子分块、BM25 + Dense + RRF 混合检索、重排、知识图谱
├── places/        地点库读取与候选筛选
├── governance/    任务事件、证据治理、审批、行程草稿、工具调用幂等
├── mcp_core/      MCP 客户端与自建天气/搜索 Server、超时重试熔断
├── memory/        长期偏好与历史行程
├── models/        SQLAlchemy 模型
└── schemas/       Pydantic 契约
web/               React + TypeScript + Tailwind 前端
scripts/           初始化、数据导入、评测脚本
tests/             pytest
data/places/       地点库（ChinaTravel 数据集，CC BY 4.0）
data/documents/    RAG 文档（开发用模拟资料）
```

## 主要接口

以下路径以服务根地址为起点。请求体和认证方式见启动后的 [OpenAPI 文档](http://localhost:18000/docs)。

- `POST /api/v1/chat/stream/{conversation_id}` 以 SSE 返回对话结果，每轮判断意图并提取条件。
- `POST /api/v1/chat/tools/{call_id}/result` 提交需求表单，触发规划并以 SSE 返回研究进度和行程。
- `GET /api/v1/chat/history/{conversation_id}` 查询会话历史（含表单状态和行程结构化结果）。
- `GET /api/v1/drafts/{conversation_id}` 读取会话当前的行程草稿。
- `POST /api/v1/tasks` 直接提交结构化需求执行规划。
- `POST /api/v1/tasks/multi-city` 按城市分段规划。
- `POST /api/v1/drafts/mutate` 编辑草稿，`POST /api/v1/drafts/variant` 生成省钱版或轻松版。
- `POST /api/v1/shares` 创建只读快照，`DELETE /api/v1/shares/{token}` 撤销分享。

## 数据来源与边界

- **地点库**（`data/places/`）覆盖北京、上海、广州、深圳、成都、重庆、杭州、南京、苏州、武汉 10 城共 11,934 条记录（景点 3,413 条、餐厅 4,655 条、住宿 3,866 条）。[数据说明与许可](data/places/README.md)记录了转换方式和版本。数据来自 [ChinaTravel](https://huggingface.co/datasets/LAMDA-NeSy/ChinaTravel-Sandbox) 静态快照。
- **联网搜索**在开启 `ENABLE_EXTERNAL_TOOLS` 后按已配置的 DeepSeek、Tavily、SearXNG 顺序调用。DeepSeek 使用 `DEEPSEEK_SEARCH_API_KEY` 和 `DEEPSEEK_SEARCH_URL`，通过 Bearer 鉴权发送 `query`、`count`、`need_content`，将返回的标题、链接和摘要转换为项目的 Evidence。Tavily 使用 `TAVILY_API_KEY` 和 `TAVILY_SEARCH_URL`，保留自己的请求格式。[DeepSeek 搜索接口](https://api-docs.deepseek.com/zh-cn/guides/search/)
- **网页地图**需要在项目根目录的 `.env` 中填写 `MAP_TILE_URL`（含 `{z}`、`{x}`、`{y}` 的兼容 XYZ 底图模板）、`MAP_TILE_ATTRIBUTION`（公开署名文本）。模板使用 `{s}` 时设置 `MAP_TILE_SUBDOMAINS`。选择与现有坐标匹配的底图。配置修改后重启后端，再打开地图即可生效。瓦片地址会发送给浏览器。
- **天气**使用 Open-Meteo，高德作为备用。超出预报范围的日期需在出发前再查。
- **路程**优先使用交通图谱（表 `travelroute`），其次是高德路线和坐标估算。
- 出发前请再次确认票价、营业时间和交通。项目不提供购票、预订或支付功能。

## 技术栈

LangGraph 1.0 · LangChain 1.2 · FastAPI · PostgreSQL 17 + pgvector · Redis · ChromaDB · DeepSeek（OpenAI 兼容）·
OpenAI 兼容 Embedding API · SSE · React 18 · TypeScript · Tailwind CSS · Leaflet · Zustand
