#!/usr/bin/env python3
"""
启动 Web UI 后端服务器

用法：
    python run_server.py                 # 开发模式（自动重载）
    python run_server.py --prod          # 生产模式
    python run_server.py --port 3001     # 指定端口
"""

import argparse
import os
import sys

# 确保项目根目录在 sys.path 中
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)


def main():
    parser = argparse.ArgumentParser(description="架空古代家族模拟器 Web 后端")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址")
    parser.add_argument("--port", type=int, default=8000, help="监听端口")
    parser.add_argument("--prod", action="store_true", help="生产模式（禁用调试路由和自动重载）")
    parser.add_argument("--workers", type=int, default=None,
                        help="工作进程数（默认: 生产=1, 开发=1）。"
                             "注意: >1 需要 nginx ip_hash 和外部会话存储")
    args = parser.parse_args()

    import uvicorn

    workers = args.workers or 1

    print()
    print("🏯 架空古代家族模拟器 — Web 后端启动中...")
    print(f"   地址：http://{args.host}:{args.port}")
    print(f"   API 文档：http://localhost:{args.port}/docs")
    print(f"   模式：{'生产' if args.prod else '开发（自动重载）'}")
    print(f"   工作进程：{workers}")
    print()

    uvicorn.run(
        "server.app:app",
        host=args.host,
        port=args.port,
        reload=not args.prod,
        workers=workers if args.prod else 1,
        log_level="info",
    )


if __name__ == "__main__":
    main()
