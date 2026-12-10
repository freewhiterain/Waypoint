"""
初始化 RAG 系统
运行方式：python scripts/init_rag.py

前提：
1. .env 已配置 EMBEDDING_BASE_URL、EMBEDDING_MODEL 和云端服务的 EMBEDDING_API_KEY
2. data/documents/ 目录下有 .md 文档
"""
import asyncio
import sys
import os

# === 兼容性修复（课件没有）：让脚本能直接运行 ===
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# === 修复结束 ===

if sys.platform.startswith("win"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from scripts.build_vectorstore import build_vectorstore


async def main():
    build_vectorstore()


if __name__ == "__main__":
    asyncio.run(main())
