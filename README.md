# 🏯 架空古代家族模拟器

> 世代经营 · 文字 RPG 游戏引擎（LLM 编排）

在一个**性别权力完全翻转**的架空古代世界中，你扮演一位女性家主，从白手起家开始，经历科举仕途、后宅经营、子嗣培养、家族兴衰。当主角老去或逝世，女儿会继承一切，开启新的一代——如此世代传承，书写家族的兴衰史诗。

游戏以回合制推进（每回合约一季度）。核心设计是**程序负责精确的数值计算、规则校验与状态存储，LLM 只负责叙事与 NPC 决策**：AI 的不确定性被隔离在叙事层，游戏状态始终由确定性程序引擎掌控。

> **在线试玩**：邀请制内测，可联系作者获取邀请码。

## 技术亮点

核心工程难点不是"接入 LLM"，而是让 LLM 的输出在长回合中保持**可校验、可落库、可恢复**。

这是一个把 LLM 接入长期运行游戏系统的工程实践，重点不在"接了一个聊天 API"，而在**如何让 LLM 在严格约束下持续产出可用状态**：

- **程序 / AI 分层**：状态与数值由 Python + SQLite 负责，LLM 只输出叙事和结构化建议；
- **结构化输出校验**：LLM 输出 JSON 后经过 schema 校验、违规扫描、自动修正与重试，非法内容不会进入游戏状态；
- **多次调用编排**：每回合按需拆成"主叙事 + NPC 自主行为 + 复杂推演"，各司其职，避免单次大 Prompt 注意力分散；
- **长程状态一致性**：19 张表持久化家族、人物、关系、事件、族谱、代际传承；回合推进、年龄、怀孕、婚姻、经济全部程序化；
- **失败模式处理**：JSON 截断修复、超时控制、指数退避重试、重复回合防护、读档竞态保护；
- **成本与可观测**：分类型 token 成本追踪、缓存命中、效果/成本对比。

## 界面预览

**第 1 回合：主界面**

![叙事流、属性与财务面板](assets/game-turn1-overview.png)

**第 1 回合：家族与选项**

![家族页签与回合选项](assets/game-turn1-family-options.png)

**第 2 回合：叙事与事件**

![叙事与事件面板](assets/game-turn2-narrative-events.png)

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.11+、FastAPI、SQLite |
| LLM | DeepSeek / Fireworks（OpenAI 兼容接口，可切换） |
| 前端 | React、Vite、Tailwind CSS |
| 部署 | Docker、docker-compose、nginx |
| 测试 | Python stdlib `unittest`（离线，无需 API Key） |

## 快速开始

### 1. 环境准备

```bash
# Python 3.11+
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

前端（可选，仅 Web UI）：

```bash
cd frontend
npm install
```

### 2. 配置

```bash
cp .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY 或 FIREWORKS_API_KEY
cp config.yaml.example config.yaml
# 按需修改模型、端口等
```

### 3. 运行

CLI：

```bash
python main.py
```

Web：

```bash
python run_server.py
# 打开 http://localhost:8000
```

Docker：

```bash
docker compose up -d --build
```

## 项目结构

```
.
├── main.py                  # CLI 入口与主循环
├── run_server.py            # Web 服务入口
├── api/                     # LLM 客户端、流式解析、成本追踪
├── engine/                  # 确定性引擎：回合、规则、状态、传承、事件
├── prompts/                 # 提示词分层与上下文构建
├── rules/                   # 规则校验（性别、仕途、输出合规）
├── data/                    # 规则与数值数据（唯一数据源）
├── server/                  # FastAPI 路由、会话、存档、序列化
├── frontend/                # React 前端
├── tests/                   # 离线回归测试
├── nginx/                   # 反向代理配置
├── Dockerfile
└── docker-compose.yml
```

## 测试

```bash
python -m unittest discover -s tests -v
```

测试覆盖数据契约、婚姻/子嗣状态同步、存档/读档竞态、叙事历史代际、API 客户端重试与配置、规则数据一致性等。

## 设计文档

想了解 Agent/系统如何设计，建议按顺序阅读：

- [架构概览](docs/architecture.md)：分层、回合流水线、多调用编排、校验与状态；
- [设计决策](docs/design-decisions.md)：关键取舍与原因（ADR 风格）；
- [Prompt 工程](docs/prompting.md)：分层提示词、结构化输出、修正与重试；
- [评测与可靠性](docs/evaluation.md)：测试、冒烟指标、成本/延迟/截断实测。

## 开发状态

个人独立开发中的**早期预览版本**：数据结构、接口与存档格式仍可能调整，升级后旧存档可能不兼容；欢迎通过 GitHub 交流。

## License

源码与内容采用 PolyForm Noncommercial License 1.0.0（非商业用途），完整条款见 [LICENSE](LICENSE)。第三方依赖与素材遵循各自许可证，详见 [NOTICE.md](NOTICE.md)。

Copyright (c) 2026 Nan9331. All rights reserved.
