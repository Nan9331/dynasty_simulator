# ═══════════════════════════════════════
# 架空古代家族模拟器 — Docker 部署
# ═══════════════════════════════════════
#
# 构建：docker build -t dynasty-sim .
# 运行：docker run -p 8000:8000 -e DEEPSEEK_API_KEY=your-key dynasty-sim
#
# 开发模式（挂载代码目录）：
# docker run -p 8000:8000 -e DEEPSEEK_API_KEY=your-key \
#   -v $(pwd):/app dynasty-sim python run_server.py

FROM docker.m.daocloud.io/library/node:20-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
# npm 使用国内镜像，避免 package.json 变更后重建时卡在默认 registry
RUN npm config set registry https://registry.npmmirror.com && npm install
COPY frontend/ ./
RUN npm run build

FROM docker.m.daocloud.io/library/python:3.12-slim
WORKDIR /app
# 健康检查使用容器自带的 Python（见 docker-compose healthcheck），不再安装 curl
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt
COPY . .
COPY --from=frontend-build /app/frontend/dist /app/frontend/dist

EXPOSE 8000

ENV PRODUCTION=1

CMD ["python", "run_server.py", "--prod"]
