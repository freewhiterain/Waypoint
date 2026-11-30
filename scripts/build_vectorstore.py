"""使用配置的 Embedding 接口为 data/documents 建立本地 Chroma 索引。"""

from __future__ import annotations

# === 兼容性修复：让脚本能按 docstring 写的方式直接运行 ===
# python scripts/build_vectorstore.py 时 sys.path 不含项目根目录，
# from app.xxx 会 ModuleNotFoundError。其余 scripts/ 下的脚本都有这段。
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# === 修复结束 ===

from app.rag.document_loader import DocumentManager
from app.rag.text_splitter import ParentDocumentSplitter
from app.rag.vectorstore import VectorStoreManager
from app.utils.logger import app_logger


def build_vectorstore(
    *,
    document_manager: DocumentManager | None = None,
    persist_directory: str = "data/vectorstore",
) -> None:
    document_manager = document_manager or DocumentManager()
    documents = document_manager.load_all_documents()
    if not documents:
        app_logger.warning("未找到文档，跳过向量库构建。")
        return

    _, children = ParentDocumentSplitter().split_documents(documents)
    if not children:
        app_logger.warning("切分后没有子文档，跳过向量库构建。")
        return

    manager = VectorStoreManager(persist_directory=persist_directory)
    manager.create_vectorstore(children)
    app_logger.info(
        f"✅ 本地向量库构建完成：{len(children)} 个子文档，"
        f"collection={manager.collection_name}，目录={persist_directory}"
    )


def main() -> None:
    build_vectorstore()


if __name__ == "__main__":
    main()
