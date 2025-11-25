"""Build and persist the FAISS knowledge base index."""

import os
from pathlib import Path

import faiss
from openai import OpenAI

from rag import (
    create_faiss_index,
    generate_embeddings,
    load_knowledge_base,
    save_faiss_metadata,
)


def load_env_file() -> None:
    env_path = Path(__file__).parent.parent / ".env"
    if not env_path.exists():
        return
    with open(env_path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ[key.strip()] = value.strip()


def index_knowledge_base() -> None:
    load_env_file()

    base_dir = Path(__file__).parent.parent
    kb_path = base_dir / "Knowledge_base"
    resolved_path = kb_path.resolve()
    print(f"Resolved knowledge base path: {resolved_path}")

    if not resolved_path.exists():
        print(f"❌ Knowledge base directory does not exist: {resolved_path}")
        return

    documents = load_knowledge_base(str(resolved_path))
    if not documents:
        print("❌ No supported documents found in the knowledge base.")
        return
    print(f"📄 Preparing {len(documents)} documents for embedding…")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY is required. Set it in your environment or .env file.")
        return

    client = OpenAI(api_key=api_key)

    embeddings = generate_embeddings(documents, client=client)
    if not embeddings:
        print("❌ Failed to generate embeddings.")
        return

    index, metadata = create_faiss_index(embeddings)

    embeddings_dir = base_dir / "embeddings"
    embeddings_dir.mkdir(exist_ok=True)

    index_path = embeddings_dir / "faiss_index.bin"
    metadata_path = embeddings_dir / "faiss_sources.json"

    faiss.write_index(index, str(index_path))
    save_faiss_metadata(metadata, metadata_path)

    print(f"✅ Knowledge base indexed successfully! ({len(metadata)} documents)")
    print(f"   ↳ Index: {index_path}")
    print(f"   ↳ Metadata: {metadata_path}")


if __name__ == "__main__":
    index_knowledge_base()
