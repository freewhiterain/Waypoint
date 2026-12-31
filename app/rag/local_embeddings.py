"""本地知识库使用的 OpenAI 兼容 Embedding 接口。"""

from urllib.parse import urlsplit

from langchain_openai import OpenAIEmbeddings

from app.config import settings
from app.rag.identifiers import stable_hash


def knowledge_collection_name() -> str:
    """不同服务或模型的向量不可混用，即使维数相同。旧默认配置可直接读原索引。"""
    base_url = settings.embedding_base_url.strip().rstrip("/")
    model = settings.embedding_model.strip()
    if base_url == "http://127.0.0.1:11434/v1" and model == "qwen3-embedding:4b":
        return "local_mock_dense"
    return f"knowledge_{stable_hash(base_url, model)[:24]}"


def get_embeddings() -> OpenAIEmbeddings:
    base_url = settings.embedding_base_url.strip().rstrip("/")
    endpoint = urlsplit(base_url)
    if endpoint.scheme not in {"http", "https"} or not endpoint.hostname:
        raise ValueError("EMBEDDING_BASE_URL 需要填写向量服务的完整 HTTP(S) 地址")
    api_key = settings.effective_embedding_key.strip()
    if not api_key:
        if endpoint.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("云端向量服务需要配置 EMBEDDING_API_KEY")
        api_key = "ollama-local-placeholder"

    return OpenAIEmbeddings(
        base_url=base_url,
        model=settings.embedding_model.strip(),
        api_key=api_key,
        chunk_size=settings.embedding_batch_size,
        request_timeout=settings.external_timeout_seconds,
        max_retries=settings.external_max_retries,
        check_embedding_ctx_length=False,
        model_kwargs={"encoding_format": "float"},
    )
