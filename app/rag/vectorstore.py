"""
向量数据库管理
"""
from typing import List
from pathlib import Path
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_chroma import Chroma
from app.rag.local_embeddings import get_embeddings, knowledge_collection_name
from app.utils.logger import app_logger


class VectorStoreManager:
    """向量数据库管理器"""

    def __init__(
        self,
        persist_directory: str = "data/vectorstore",
        collection_name: str | None = None,
        embeddings: Embeddings | None = None,
    ):
        self.persist_directory = Path(persist_directory)
        self.collection_name = collection_name or knowledge_collection_name()
        self.persist_directory.mkdir(parents=True, exist_ok=True)

        self.embeddings = embeddings if embeddings is not None else get_embeddings()
        self.vectorstore = None

    def create_vectorstore(self, documents: List[Document]) -> Chroma:
        """创建向量数据库"""
        app_logger.info(f"创建向量数据库（{len(documents)} 个文档）...")
        self.vectorstore = Chroma.from_documents(
            documents=documents,
            ids=[str(doc.metadata["chunk_id"]) for doc in documents],
            embedding=self.embeddings,
            persist_directory=str(self.persist_directory),
            collection_name=self.collection_name
        )
        app_logger.info("✅ 向量数据库创建完成")
        return self.vectorstore

    def load_vectorstore(self) -> Chroma:
        """加载已有向量数据库"""
        app_logger.info(f"加载向量索引 {self.collection_name}")
        store = Chroma(
            persist_directory=str(self.persist_directory),
            embedding_function=self.embeddings,
            collection_name=self.collection_name,
            create_collection_if_not_exists=False,
        )
        if not store.get(limit=1, include=[])["ids"]:
            raise ValueError("向量索引为空，请运行 python scripts/init_rag.py")
        self.vectorstore = store
        app_logger.info("✅ 向量数据库加载完成")
        return self.vectorstore

    def get_vectorstore(self) -> Chroma:
        if self.vectorstore is None:
            try:
                return self.load_vectorstore()
            except Exception:
                app_logger.warning("⚠️ 向量数据库不存在，需先运行 scripts/init_rag.py")
                raise RuntimeError("向量数据库未初始化，请先运行 scripts/init_rag.py")
        return self.vectorstore
