"""Knowledge-base utilities for retrieval-augmented generation."""

import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import faiss
import numpy as np
from openai import OpenAI


EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")


def load_knowledge_base(base_path: str) -> List[Dict[str, str]]:
    """Return a list of {content, source} dicts from markdown / json files."""

    documents: List[Dict[str, str]] = []
    for file in Path(base_path).glob("**/*"):
        if file.is_dir():
            continue
        if file.suffix.lower() == ".md":
            with open(file, "r", encoding="utf-8") as handle:
                documents.append({"content": handle.read(), "source": str(file)})
        elif file.suffix.lower() == ".json":
            with open(file, "r", encoding="utf-8") as handle:
                data = json.load(handle)
                if isinstance(data, dict):
                    for key, value in data.items():
                        documents.append({"content": f"{key}: {value}", "source": str(file)})
                else:
                    documents.append({"content": json.dumps(data, ensure_ascii=False), "source": str(file)})
    return documents


def _ensure_client(client: Optional[OpenAI] = None, api_key: Optional[str] = None) -> OpenAI:
    if client:
        return client
    key = api_key or os.getenv("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY is required for embedding operations")
    return OpenAI(api_key=key)


def generate_embeddings(
    documents: List[Dict[str, str]],
    *,
    client: Optional[OpenAI] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> List[Dict[str, object]]:
    """Embed each document via the modern OpenAI SDK."""

    if not documents:
        return []

    openai_client = _ensure_client(client, api_key)
    embedding_model = model or EMBEDDING_MODEL
    results: List[Dict[str, object]] = []

    for doc in documents:
        response = openai_client.embeddings.create(
            input=doc["content"],
            model=embedding_model,
        )
        vector = response.data[0].embedding
        results.append(
            {
                "embedding": vector,
                "source": doc["source"],
                "content": doc["content"],
            }
        )

    return results


def create_faiss_index(embeddings: List[Dict[str, object]]) -> Tuple[faiss.IndexFlatL2, List[Dict[str, str]]]:
    if not embeddings:
        raise ValueError("No embeddings provided for FAISS index creation")

    dimension = len(embeddings[0]["embedding"])
    index = faiss.IndexFlatL2(dimension)
    metadata: List[Dict[str, str]] = []

    for entry in embeddings:
        vector = np.array(entry["embedding"], dtype="float32").reshape(1, -1)
        index.add(vector)
        metadata.append({"source": entry["source"], "content": entry["content"]})

    return index, metadata


def save_faiss_metadata(metadata: List[Dict[str, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(metadata, handle, ensure_ascii=False, indent=2)


def load_faiss_index_and_metadata(
    index_path: Path,
    metadata_path: Path,
) -> Tuple[Optional[faiss.Index], List[Dict[str, str]]]:
    if not index_path.exists() or not metadata_path.exists():
        return None, []
    index = faiss.read_index(str(index_path))
    with open(metadata_path, "r", encoding="utf-8") as handle:
        metadata = json.load(handle)
    return index, metadata


def query_faiss_index(
    index: faiss.Index,
    metadata: List[Dict[str, str]],
    query: str,
    *,
    client: Optional[OpenAI] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    top_k: int = 3,
) -> List[Dict[str, object]]:
    if index is None or not metadata:
        return []

    openai_client = _ensure_client(client, api_key)
    embedding_model = model or EMBEDDING_MODEL

    response = openai_client.embeddings.create(
        input=query,
        model=embedding_model,
    )
    vector = response.data[0].embedding
    query_embedding = np.array(vector, dtype="float32").reshape(1, -1)

    k = min(top_k, len(metadata))
    distances, indices = index.search(query_embedding, k)

    results: List[Dict[str, object]] = []
    for distance, idx in zip(distances[0], indices[0]):
        if idx < 0 or idx >= len(metadata):
            continue
        item = dict(metadata[idx])
        item["score"] = float(distance)
        results.append(item)

    return results
