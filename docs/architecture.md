# 架构概览

本文描述 LLM 编排型游戏系统的整体结构、回合流水线，以及"程序护栏 + AI 叙事"的落地方式。

## 1. 分层

```mermaid
flowchart LR
    subgraph Client["前端 / CLI"]
        UI[React UI]
        CLI[main.py CLI]
    end

    subgraph Web["Web 层"]
        API[FastAPI routes]
        GS[GameSession]
        SER[serializers]
    end

    subgraph Orchestration["LLM 编排"]
        CB[context_builder / prompts]
        CLIENT[DeepSeekClient]
        VAL[output_validator / 修复重试]
    end

    subgraph Core["确定性引擎"]
        TE[turn_executor]
        TP[turn_processor]
        DB[(SQLite 19 tables)]
        RULES[rules / data contracts]
    end

    UI --> API --> GS --> TE
    CLI --> TE
    TE --> CB --> CLIENT --> VAL --> TE
    TE --> TP --> DB
    TE --> RULES
    GS --> SER --> UI
    GS --> DB
```

| 层 | 职责 | 关键位置 |
|---|---|---|
| 前端 | 状态面板、叙事、选项、存档 UI | `frontend/src/` |
| Web 层 | 路由、会话隔离、SSE、存档读写、序列化 | `server/` |
| LLM 编排 | 上下文构建、提示词分层、API 调用、输出校验与修复 | `prompts/`、`api/` |
| 确定性引擎 | 回合推进、数值计算、事件、婚姻/子嗣、传承 | `engine/`、`rules/` |
| 数据 | 规则/数值唯一来源、启动期契约自检 | `data/`、`engine/data_contracts.py` |

核心原则：**LLM 只能"提议"（叙事、结构化变更建议），最终状态由 `engine/` 校验、计算并写入 SQLite。**

## 2. 回合流水线（简化）

```mermaid
flowchart TD
    A[玩家输入 / 选项] --> B[解析选择 + 状态快照]
    B --> C[构建上下文：历史 / 家族 / NPC / 剧情 / 规则]
    C --> D[主叙事调用（JSON 输出）]
    D --> E[解析 + schema/规则校验]
    E -->|不合规| F[本地修复 / 重试]
    F --> E
    E -->|通过| G[NPC 调度与自主行为（按需）]
    G --> H[复杂推演（按需）]
    H --> I[数值结算 / 事件 / 剧情线后处理]
    I --> J[写入 SQLite]
    J --> K[序列化状态 → 返回前端]
```

流水线的关键点：

- **主叙事**输出结构化 JSON：叙事文本 + 数值变化建议 + 新 NPC + 事件 + 选项；
- **NPC 调度**按活跃度、关系、剧情权重挑选少数 NPC 生成自主行为，避免全员调用；
- **复杂推演**只在特定条件触发（高优剧情到期、后宅稳定度低、健康危急、多线并行等），并可配置为更强的推理模型；
- 所有 AI 建议都要经过 `rules/` 与 `engine/` 校验后才落库。

## 3. 多调用编排

| 调用 | 触发 | 目的 | 输出 |
|---|---|---|---|
| 主叙事 | 每回合 | 生成回合叙事与结构化变更 | 叙事 + `stat_changes` / `new_npcs` / `family_events` / `options` 等 |
| NPC 自主行为 | 按调度评分触发 | 让 NPC 在主角视野外有独立行动 | NPC 行为叙事与关系变化 |
| 复杂推演 | 条件触发 | 处理跨回合复杂局面 | 推演结论 / 剧情建议 |

拆分调用的原因：单次大 Prompt 同时做叙事、记状态、推演、NPC 调度时注意力分散、输出易失控；
拆分后每次只做一件事，校验和重试的粒度更小，提示词也更容易维护。

## 4. 状态与数据

- SQLite 19 张业务表：王朝、主角、夫侍、子嗣、NPC、仆从、产业、后宅、事件、剧情线、关系、族谱、代际归档、支出等；
- `engine/database.py` 提供完整 CRUD；存档 = 复制数据库文件（含 WAL/SHM sidecar），保证精确恢复；
- `data/*.json` 是规则/数值的唯一数据源，启动期通过 `engine/data_contracts.py` 做契约自检（缺键/顺序错误直接失败）；
- 代码中不保留硬编码的规则副本，避免"文档/数据/代码三份真相"。

## 5. 可靠性与失败处理

| 机制 | 目的 |
|---|---|
| JSON 输出校验 + 本地修复 + 重试 | 非法/截断输出不进入状态 |
| 截断检测与增大 token 预算重试 | 长叙事 JSON 的常见失败模式 |
| HTTP 超时 + SDK 重试 + 指数退避 | 网络抖动/API 慢响应 |
| `expected_turn` 防重复执行 | 前端双请求/旧页面重放 |
| 读档时数据库安全切换 | 回合进行中读档不破坏状态 |
| 叙事历史代际（epoch） | 读档/新游戏后旧页面不能覆盖新叙事 |
| 成本追踪 | 按调用类型统计 token/成本，定位昂贵路径 |

## 6. Web 会话

- 每个用户独立 `GameSession`，数据目录按用户隔离；
- 回合执行支持 SSE 流式进度，同时保留非流式降级路径；
- 叙事历史由客户端持久化，服务端做代际校验，避免"旧页面覆盖新档"；
- 存档/读档通过复制数据库 + 安全替换实现。

## 7. 部署

- 多阶段 Dockerfile：Node 构建前端 → Python 运行后端；
- docker-compose：nginx 反向代理 + 应用容器，健康检查；
- 生产环境配置、服务器信息、密钥均不随仓库分发。

## 8. 扩展点

- 新规则/数值：优先改 `data/*.json`，由契约测试保证覆盖；
- 新提示词模块：在 `prompts/` 增加模块并在 `context_builder` 注册；
- 新事件/剧情线：通过数据与 `engine/dynasty_events.py` 扩展；
- 新模型/提供商：`api/deepseek_client.py` 已抽象 base_url/model 配置，可切换 OpenAI 兼容服务。
