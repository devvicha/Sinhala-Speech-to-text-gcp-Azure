#!/usr/bin/env python3
"""
Knowledge Base Manager for RAG System
Helps manage multiple knowledge bases and switch between them.
"""

import os
import sys
from pathlib import Path
import shutil
from typing import List, Dict

def list_knowledge_bases() -> List[str]:
    """List all available knowledge base directories."""
    current_dir = Path(".")
    kb_dirs = []
    
    # Look for directories that could be knowledge bases
    for item in current_dir.iterdir():
        if item.is_dir() and ("knowledge" in item.name.lower() or "kb" in item.name.lower()):
            kb_dirs.append(item.name)
    
    return kb_dirs

def list_indexed_knowledge_bases() -> Dict[str, List[str]]:
    """List all indexed knowledge bases (FAISS indices)."""
    embeddings_dir = Path("./embeddings")
    if not embeddings_dir.exists():
        return {}
    
    indices = {}
    for file in embeddings_dir.glob("*faiss_index.bin"):
        name = file.stem.replace("_faiss_index", "").replace("faiss_index", "default")
        metadata_file = embeddings_dir / f"{file.stem.replace('faiss_index', 'faiss_sources')}.json"
        indices[name] = [str(file), str(metadata_file) if metadata_file.exists() else "Missing metadata"]
    
    return indices

def add_knowledge_base(source_path: str, name: str = None):
    """Add a new knowledge base from source path."""
    source = Path(source_path)
    if not source.exists():
        print(f"❌ Source path does not exist: {source_path}")
        return
    
    # Generate name if not provided
    if not name:
        name = source.name
    
    target = Path(f"Knowledge_base_{name}")
    
    if target.exists():
        response = input(f"Knowledge base '{name}' already exists. Overwrite? (y/N): ")
        if response.lower() != 'y':
            print("❌ Operation cancelled.")
            return
        shutil.rmtree(target)
    
    # Copy the knowledge base
    shutil.copytree(source, target)
    print(f"✅ Knowledge base '{name}' added from {source_path}")
    print(f"   ↳ Location: {target}")
    
    # Ask if user wants to index it
    response = input("Index this knowledge base now? (Y/n): ")
    if response.lower() != 'n':
        print(f"🔄 Indexing knowledge base '{name}'...")
        os.system(f"python src/index_knowledge_base.py {target} {name}")

def switch_knowledge_base(name: str):
    """Switch to a different indexed knowledge base."""
    embeddings_dir = Path("./embeddings")
    
    if name == "default":
        source_index = embeddings_dir / "faiss_index.bin"
        source_metadata = embeddings_dir / "faiss_sources.json"
    else:
        source_index = embeddings_dir / f"{name}_faiss_index.bin"
        source_metadata = embeddings_dir / f"{name}_faiss_sources.json"
    
    if not source_index.exists():
        print(f"❌ Knowledge base '{name}' is not indexed.")
        print("Available indexed knowledge bases:")
        indices = list_indexed_knowledge_bases()
        for kb_name in indices:
            print(f"   - {kb_name}")
        return
    
    # Backup current if it's not default
    current_index = embeddings_dir / "faiss_index.bin"
    current_metadata = embeddings_dir / "faiss_sources.json"
    
    if current_index.exists() and name != "default":
        backup_index = embeddings_dir / "current_backup_faiss_index.bin"
        backup_metadata = embeddings_dir / "current_backup_faiss_sources.json"
        shutil.copy2(current_index, backup_index)
        if current_metadata.exists():
            shutil.copy2(current_metadata, backup_metadata)
    
    # Switch to new knowledge base
    shutil.copy2(source_index, current_index)
    if source_metadata.exists():
        shutil.copy2(source_metadata, current_metadata)
    
    print(f"✅ Switched to knowledge base: {name}")
    print("🔄 Restart your speech-to-text application to use the new knowledge base.")

def main():
    if len(sys.argv) < 2:
        print("📚 Knowledge Base Manager")
        print("=" * 50)
        print("Usage:")
        print("  python kb_manager.py list              - List all knowledge bases")
        print("  python kb_manager.py add <path> [name] - Add new knowledge base")
        print("  python kb_manager.py switch <name>     - Switch to knowledge base")
        print("  python kb_manager.py index <path> [name] - Index a knowledge base")
        print()
        
        # Show current status
        print("📁 Available Knowledge Base Directories:")
        kb_dirs = list_knowledge_bases()
        for kb_dir in kb_dirs:
            print(f"   - {kb_dir}")
        
        print()
        print("🔍 Indexed Knowledge Bases:")
        indices = list_indexed_knowledge_bases()
        for name, files in indices.items():
            print(f"   - {name}: {files[0]}")
        
        return
    
    command = sys.argv[1].lower()
    
    if command == "list":
        print("📁 Available Knowledge Base Directories:")
        kb_dirs = list_knowledge_bases()
        for kb_dir in kb_dirs:
            print(f"   - {kb_dir}")
        
        print()
        print("🔍 Indexed Knowledge Bases:")
        indices = list_indexed_knowledge_bases()
        for name, files in indices.items():
            print(f"   - {name}")
    
    elif command == "add":
        if len(sys.argv) < 3:
            print("❌ Please provide source path: python kb_manager.py add <path> [name]")
            return
        source_path = sys.argv[2]
        name = sys.argv[3] if len(sys.argv) > 3 else None
        add_knowledge_base(source_path, name)
    
    elif command == "switch":
        if len(sys.argv) < 3:
            print("❌ Please provide knowledge base name: python kb_manager.py switch <name>")
            return
        name = sys.argv[2]
        switch_knowledge_base(name)
    
    elif command == "index":
        if len(sys.argv) < 3:
            print("❌ Please provide knowledge base path: python kb_manager.py index <path> [name]")
            return
        kb_path = sys.argv[2]
        name = sys.argv[3] if len(sys.argv) > 3 else None
        if name:
            os.system(f"python src/index_knowledge_base.py {kb_path} {name}")
        else:
            os.system(f"python src/index_knowledge_base.py {kb_path}")
    
    else:
        print(f"❌ Unknown command: {command}")

if __name__ == "__main__":
    main()
