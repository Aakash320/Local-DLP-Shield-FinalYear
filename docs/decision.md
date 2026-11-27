# Local Shield DLP — Architecture Decision Records (ADRs) & Engineering Decisions

This document provides a detailed, comprehensive log of all architectural, algorithmic, and engineering decisions made throughout the lifecycle of Local Shield DLP. It serves as an audit trail for system design, academic defense, and future maintainers.

---

## Retrospective Log: Phases 0 – 2

### [ADR-000] Pure Core, Impure Edges & Offline Privacy Invariant

- **Status:** Implemented (Phase 0 & 1)
- **Context:** DLP systems handling confidential documents and raw secrets risk leaking information if network calls, telemetry, or unredacted logging are permitted.
- **Decision:**
  1. All services bind strictly to `127.0.0.1` (localhost).
  2. Core detection functions (`run_tier0`, `run_tier1`) are pure functions: string in, structured dataclass instances out, with zero disk or network I/O.
  3. Raw matched sensitive snippets are never stored in `Detection` dataclasses — only character spans `(start, end)` are retained.

### [ADR-001] Tiered Detection Funnel (Tier 0 Certainty vs Tier 1 Heuristics)

- **Status:** Implemented (Phase 1)
- **Context:** Running heavy AI models on every raw text stream introduces latency spikes (>1s), while naive regexes suffer from severe false positives (e.g., 12-digit order IDs matching Aadhaar numbers, or arbitrary 16-digit numbers matching credit cards).
- **Decision:**
  - **Tier 0 (High Certainty):** Algorithmic verification with near-zero false positives. Includes Luhn checksum validation for credit cards, Verhoeff dihedral group $D_5$ permutations for Indian Aadhaar numbers, PAN structural syntax checking, AWS keys, and database URIs with credentials. Tier 0 matches short-circuit directly to critical risk.
  - **Tier 1 (Heuristic / Ambiguous):** Shannon entropy analysis for high-entropy secrets, regexes for emails and Indian phone numbers, and configurable confidential keyword matching.

### [ADR-002] Tier 2 Local LLM Runtime & JSON Schema Output Constraint

- **Status:** Implemented (Phase 2)
- **Context:** Ambiguous Tier 1 triggers require context-aware disambiguation without sending text to third-party cloud APIs.
- **Decision:**
  1. Use **Ollama** running locally on localhost (`127.0.0.1:11434`) as the model execution engine.
  2. Select **`llama3.2:3b`** as the default chat model for its compact footprint (~2.0 GB), low latency (<1.5s on GPU), and strong instructional adherence.
  3. Enforce structured JSON schema output at the model generation layer via Ollama's `format` parameter to prevent prose hallucination.
  4. Follow the **"Fail Safe, Never Fail Open"** principle: on client timeout or communication failure, return an `LLMVerdict` with `needs_review=True` and `is_sensitive=True`.

---

## Phase 3: Confidential File Store & Vector Indexing

### [ADR-003] Designated Confidential Vault Directory Architecture

- **Date:** 2026-11-26
- **Status:** Approved / Implementing
- **Context:** In early design iterations, generic scanning was considered for broad directories like Downloads or Desktop. This introduced severe CPU overhead, endless indexing loops, and privacy concerns regarding personal user files.
- **Decision:**
  - Define a designated, isolated directory: `data/confidential_vault/` (configurable via `config.yaml`).
  - Only files placed inside this specific vault are indexed into the local vector database.
  - File extraction and chunking are read-only operations on this vault.

### [ADR-004] Local Embedding Model Selection (`nomic-embed-text`)

- **Date:** 2026-11-26
- **Status:** Approved / Implementing
- **Context:** Vector embeddings require high semantic fidelity, small disk/memory footprint, and standard vector dimensionality supported by ChromaDB.
- **Decision:**
  - Deploy **`nomic-embed-text`** (~274 MB) via Ollama.
  - Output vector dimensionality: **768 dimensions**.
  - Context window: 8192 tokens, ensuring even larger chunks can be embedded without truncation.
  - Expose an embedder module (`backend/indexing/embedder.py`) with support for batch embedding to optimize throughput when indexing multi-page documents.

### [ADR-005] Document Parsing & Sliding-Window Chunker Specification

- **Date:** 2026-11-26
- **Status:** Approved / Implementing
- **Context:** Files in the confidential vault can range from short confidential emails to 50-page financial reports or codebases. A uniform representation is necessary for granular vector retrieval and subsequent semantic LLM verification.
- **Decision:**
  - Standardize on an immutable `Chunk` dataclass:
    ```python
    @dataclass(frozen=True)
    class Chunk:
        chunk_id: str        # Deterministic UUID or composite {source_hash}_{index}
        text: str            # Original chunk text snippet
        source_path: str     # Relative or normalized path to source file
        chunk_index: int     # 0-indexed position within source document
        content_hash: str    # SHA-256 of the chunk text
    ```
  - **Chunk Sizing:** Default 500 characters with 100 characters overlap (`chunk_size: 500`, `chunk_overlap: 100`). The overlap ensures semantic continuity across chunk boundaries.
  - **File Type Handlers:**
    - `.txt`, `.md`, `.csv`, `.json`, `.yaml`, `.py`, `.java`, `.cpp`, `.c`, `.rs`: Direct UTF-8 textual extraction with sliding-window chunking.
    - `.pdf`: PyPDF/pypdf text extraction fallback. If a document is binary or unsupported, skip with an informational log rather than crashing the watcher.
  - Preserve original snippet text inside each chunk so Phase 5 (LLM semantic verification) can inspect the exact matching passage against uploaded files.

### [ADR-006] SQLite Chunk Index for Zero-Orphaned Vectors (`chunk_index.py`)

- **Date:** 2026-11-26
- **Status:** Approved / Implementing
- **Context:** When files are edited or deleted, vector databases (like ChromaDB) often lack atomic relational consistency between file paths and generated vector IDs. If a 10-chunk file is updated into an 8-chunk file, 2 orphaned chunks could linger in the vector DB, causing ghost false positives during upload checks.
- **Decision:**
  - Build a lightweight SQLite tracking database (`backend/storage/chunk_index.py`) at `data/chunk_index.sqlite3`.
  - Schema:
    - `files` table: `source_path` (PK), `file_hash` (SHA-256), `chunk_count`, `updated_at`.
    - `chunks` table: `chunk_id` (PK), `source_path` (FK), `chunk_index`, `content_hash`.
  - **Update Policy:**
    - On file modification: query all `chunk_id`s previously mapped to `source_path`, delete them from ChromaDB and SQLite, then insert the new chunks.
    - On file deletion: immediately retrieve all `chunk_id`s for `source_path`, execute batch deletion in ChromaDB, and remove SQLite records.
  - This architecture guarantees that **zero orphaned vectors** remain in the vector index.

### [ADR-007] ChromaDB Vector Store Integration & Distance Metric

- **Date:** 2026-11-26
- **Status:** Approved / Implementing
- **Context:** Similarity comparisons in DLP must reliably reflect semantic overlap.
- **Decision:**
  - Use `chromadb.PersistentClient` pointing to `data/chroma`.
  - Collection name: `confidential_chunks` (configured in `config.yaml`).
  - Distance metric: **Cosine similarity** (`metadata={"hnsw:space": "cosine"}`).
  - Disable default ChromaDB embedding functions (`embedding_function=None`) during manual insertion so Chroma never silently triggers an unexpected cloud or HuggingFace download.

### [ADR-008] Filesystem Synchronization Lifecycle (Dual Strategy)

- **Date:** 2026-11-26
- **Status:** Approved / Implementing
- **Context:** Real-time watchers do not catch modifications made when the application is stopped or restarted.
- **Decision:**
  - **Dual Strategy:**
    1. **Startup Full Sync (`backend/indexing/full_reindex.py`):** On application startup, walk `data/confidential_vault/`. For each file, compute the SHA-256 hash and compare against SQLite. Unchanged files are skipped in milliseconds; new or modified files are indexed; removed files are purged.
    2. **Real-Time Watcher (`backend/indexing/watcher.py`):** Run a background thread using Python's `watchdog` library (`Observer`) listening for `FileSystemEvent`s with debouncing (0.5s window) to handle rapid editor auto-saves.
