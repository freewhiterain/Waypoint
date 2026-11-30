import json

import httpx

from app.config import settings
from app.rag.local_knowledge import LocalKnowledgeService
from scripts import init_rag


async def test_cloud_index_build_and_query_use_the_same_embeddings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "embedding_base_url", "https://embedding.example/v1")
    monkeypatch.setattr(settings, "embedding_model", "test-model")
    monkeypatch.setattr(settings, "embedding_api_key", "embedding-only")
    monkeypatch.setattr(settings, "embedding_batch_size", 2)
    calls = []

    def send(client, request, **kwargs):
        assert str(request.url) == "https://embedding.example/v1/embeddings"
        assert request.headers["Authorization"] == "Bearer embedding-only"
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        assert body["encoding_format"] == "float"
        texts = body["input"]
        assert 1 <= len(texts) <= 2 and all(isinstance(text, str) for text in texts)
        calls.append(texts)
        return httpx.Response(200, request=request, json={
            "object": "list",
            "data": [
                {"object": "embedding", "index": i, "embedding": [0.1, 0.2, 0.3]}
                for i in range(len(texts))
            ],
        })

    monkeypatch.setattr(httpx.Client, "send", send)
    await init_rag.main()
    assert len(calls) > 1
    assert LocalKnowledgeService().vectorstore.similarity_search("熊猫基地", k=1)
    assert calls[-1] == ["熊猫基地"]

    monkeypatch.setattr(settings, "embedding_model", "another-model")
    assert LocalKnowledgeService().vectorstore is None
    monkeypatch.setattr(settings, "embedding_model", "test-model")
    assert LocalKnowledgeService().vectorstore is not None
