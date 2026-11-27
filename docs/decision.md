# Local Shield DLP — Architecture Decision Records (ADRs) & Engineering Decisions

This document provides a detailed, comprehensive log of all architectural, algorithmic, and engineering decisions made throughout the lifecycle of Local Shield DLP. It serves as an audit trail for system design, academic defense, and future maintainers.

---

## Retrospective Log: Phases 0 – 2

### [ADR-000] Pure Core, Impure Edges & Offline Privacy Invariant
* **Status:** Implemented (Phase 0 & 1)
* **Context:** DLP systems handling confidential documents and raw secrets risk leaking information if network calls, telemetry, or unredacted logging are permitted.
* **Decision:** 
  1. All services bind strictly to `127.0.0.1` (localhost).
  2. Core detection functions (`run_tier0`, `run_tier1`) are pure functions: string in, structured dataclass instances out, with zero disk or network I/O.
  3. Raw matched sensitive snippets are never stored in `Detection` dataclasses — only character spans `(start, end)` are retained.

### [ADR-001] Tiered Detection Funnel (Tier 0 Certainty vs Tier 1 Heuristics)
* **Status:** Implemented (Phase 1)
* **Context:** Running heavy AI models on every raw text stream introduces latency spikes (>1s), while naive regexes suffer from severe false positives (e.g., 12-digit order IDs matching Aadhaar numbers, or arbitrary 16-digit numbers matching credit cards).
* **Decision:**
  - **Tier 0 (High Certainty):** Algorithmic verification with near-zero false positives. Includes Luhn checksum validation for credit cards, Verhoeff dihedral group $D_5$ permutations for Indian Aadhaar numbers, PAN structural syntax checking, AWS keys, and database URIs with credentials. Tier 0 matches short-circuit directly to critical risk.
  - **Tier 1 (Heuristic / Ambiguous):** Shannon entropy analysis for high-entropy secrets, regexes for emails and Indian phone numbers, and configurable confidential keyword matching.

### [ADR-002] Tier 2 Local LLM Runtime & JSON Schema Output Constraint
* **Status:** Implemented (Phase 2)
* **Context:** Ambiguous Tier 1 triggers require context-aware disambiguation without sending text to third-party cloud APIs.
* **Decision:**
  1. Use **Ollama** running locally on localhost (`127.0.0.1:11434`) as the model execution engine.
  2. Select **`llama3.2:3b`** as the default chat model for its compact footprint (~2.0 GB), low latency (<1.5s on GPU), and strong instructional adherence.
  3. Enforce structured JSON schema output at the model generation layer via Ollama's `format` parameter to prevent prose hallucination.
  4. Follow the **"Fail Safe, Never Fail Open"** principle: on client timeout or communication failure, return an `LLMVerdict` with `needs_review=True` and `is_sensitive=True`.

---

## Phase 3: Confidential File Store & Vector Indexing

### [ADR-003] Designated Confidential Vault Directory Architecture
* **Date:** 2026-11-26
* **Status:** Implemented & Verified (Phase 3)
* **Context:** In early design iterations, generic scanning was considered for broad directories like Downloads or Desktop. This introduced severe CPU overhead, endless indexing loops, and privacy concerns regarding personal user files.
* **Decision:**
  - Define a designated, isolated directory: `data/confidential_vault/` (configurable via `config.yaml`).
  - Only files placed inside this specific vault are indexed into the local vector database.
  - File extraction and chunking are read-only operations on this vault.

### [ADR-004] Local Embedding Model Selection (`nomic-embed-text`)
* **Date:** 2026-11-26
* **Status:** Implemented & Verified (Phase 3)
* **Context:** Vector embeddings require high semantic fidelity, small disk/memory footprint, and standard vector dimensionality supported by ChromaDB.
* **Decision:**
  - Deploy **`nomic-embed-text`** (~274 MB) via Ollama.
  - Output vector dimensionality: **768 dimensions**.
  - Context window: 8192 tokens, ensuring even larger chunks can be embedded without truncation.
  - Expose an embedder module (`backend/indexing/embedder.py`) with support for batch embedding to optimize throughput when indexing multi-page documents.

### [ADR-005] Document Parsing & Sliding-Window Chunker Specification
* **Date:** 2026-11-26
* **Status:** Implemented & Verified (Phase 3)
* **Context:** Files in the confidential vault can range from short confidential emails to 50-page financial reports or codebases. A uniform representation is necessary for granular vector retrieval and subsequent semantic LLM verification.
* **Decision:**
  - Standardize on an immutable `Chunk` dataclass:
    ```python
    @dataclass(frozen=True)
    class Chunk:
        chunk_id: str        # Composite deterministic ID: {source_hash}_{chunk_index:04d}_{content_hash[:8]}
        text: str            # Original chunk text snippet
        source_path: str     # Absolute normalized path to source file
        chunk_index: int     # 0-indexed position within source document
        content_hash: str    # SHA-256 of the chunk text
    ```
  - **Chunk Sizing:** Default 500 characters with 100 characters overlap (`chunk_size: 500`, `chunk_overlap: 100`). The overlap ensures semantic continuity across chunk boundaries.
  - **File Type Handlers:**
    - `.txt`, `.md`, `.markdown`, `.py`, `.js`, `.ts`, `.html`, `.css`, `.json`, `.yaml`, `.yml`, `.csv`, `.sql`, `.sh`, `.env`, `.log`, `.ini`, `.conf`: Direct UTF-8 textual extraction with sliding-window chunking.
    - `.pdf`: PyPDF text extraction fallback. Unsupported or binary formats fail gracefully with zero chunks rather than raising unhandled exceptions.
  - Preserve original snippet text inside each chunk so Phase 5 (LLM semantic verification) can inspect the exact matching passage against uploaded files.

### [ADR-006] SQLite Chunk Index for Zero-Orphaned Vectors (`chunk_index.py`)
* **Date:** 2026-11-26
* **Status:** Implemented & Verified (Phase 3)
* **Context:** When files are edited or deleted, vector databases (like ChromaDB) often lack atomic relational consistency between file paths and generated vector IDs. If a 10-chunk file is updated into an 8-chunk file, 2 orphaned chunks could linger in the vector DB, causing ghost false positives during upload checks.
* **Decision:**
  - Build a lightweight SQLite tracking database (`backend/storage/chunk_index.py`) at `data/chunk_index.sqlite3`.
  - Schema:
    - `files` table: `source_path` (PK), `file_hash` (SHA-256), `chunk_count`, `updated_at`.
    - `chunks` table: `chunk_id` (PK), `source_path` (FK with ON DELETE CASCADE), `chunk_index`, `content_hash`.
  - **Update Policy:**
    - On file modification: query all `chunk_id`s previously mapped to `source_path`, delete them from ChromaDB and SQLite, then insert the new chunks in an atomic transaction.
    - On file deletion: immediately retrieve all `chunk_id`s for `source_path`, execute batch deletion in ChromaDB, and remove SQLite records.
  - This architecture guarantees that **zero orphaned vectors** remain in the vector index.

### [ADR-007] ChromaDB Vector Store Integration & Distance Metric
* **Date:** 2026-11-26
* **Status:** Implemented & Verified (Phase 3)
* **Context:** Similarity comparisons in DLP must reliably reflect semantic overlap without unexpected network egress.
* **Decision:**
  - Use `chromadb.PersistentClient` pointing to `data/chroma`.
  - Collection name: `confidential_chunks` (configured in `config.yaml`).
  - Distance metric: **Cosine similarity** (`metadata={"hnsw:space": "cosine"}`).
  - Disable default ChromaDB embedding functions (`embedding_function=None`) during manual insertion so Chroma never silently triggers an unexpected cloud or HuggingFace download.

### [ADR-008] Filesystem Synchronization Lifecycle (Dual Strategy)
* **Date:** 2026-11-26
* **Status:** Implemented & Verified (Phase 3)
* **Context:** Real-time watchers do not catch modifications made when the application is stopped or restarted.
* **Decision:**
  - **Dual Strategy:**
    1. **Startup Full Sync (`backend/indexing/full_reindex.py`):** On application startup, walk `data/confidential_vault/`. For each file, compute the SHA-256 hash and compare against SQLite. Unchanged files are skipped in milliseconds; new or modified files are indexed; removed files are purged.
    2. **Real-Time Watcher (`backend/indexing/watcher.py`):** Run a background thread using Python's `watchdog` library (`Observer`) listening for `FileSystemEvent`s with debouncing (0.5s window) to handle rapid editor auto-saves.

### [ADR-009] IPv4 Forced Socket Resolution for Ollama Asset Fetching on Dual-Stack Windows
* **Date:** 2026-11-26
* **Status:** Implemented & Documented (Phase 3)
* **Context:** Windows dual-stack network interfaces frequently prioritize unroutable IPv6 routes (`::/0` precedence 40 over `::ffff:0:0/96` precedence 35). Default Go and Python HTTP clients hang indefinitely attempting to connect to Cloudflare R2 / AWS storage endpoints over IPv6 when pulling models.
* **Decision:**
  - Created `scripts/pull_model_ipv4.py` which patches `socket.getaddrinfo` to `socket.AF_INET`.
  - Adds HTTP Range resume headers to allow resilient background downloads directly into Ollama's model blob store (`~/.ollama/models`).

### [ADR-010] Composite Chunk ID Specification to Prevent Cross-File Collision
* **Date:** 2026-11-26
* **Status:** Implemented & Verified (Phase 3)
* **Context:** Initial chunk ID generation hashed only chunk content (`{content_hash[:12]}_{idx:04d}`). If two different files contained identical boilerplate text (e.g. copyright notices, common headers), SQLite raised a `UNIQUE constraint failed: chunks.chunk_id` exception.
* **Decision:**
  - Form composite chunk IDs including source file path hash:
    `chunk_id = f"{path_hash[:12]}_{chunk_index:04d}_{chunk_hash[:8]}"`
  - In SQLite insertion, use `INSERT OR REPLACE` to guarantee idempotent upserts.

---

## Phase 4: Upload Interception: Similarity Search

### [ADR-011] Per-Chunk Upload Scanning & Aggregation Architecture (`upload_scanner.py`)
* **Date:** 2026-11-27
* **Status:** Implemented & Verified (Phase 4)
* **Context:** When a user attempts to upload a file to a browser, external chat, or web form, the DLP system must decide whether the document contains confidential enterprise content. Using a single pooled embedding across the entire uploaded document obscures localized confidential snippets inside large documents (e.g., a confidential paragraph embedded in a 20-page document).
* **Decision:**
  1. Reuse Phase 3's sliding-window chunker (`chunk_file` / `chunk_text`) and local embedder (`get_embeddings`) on the incoming file bytes.
  2. For each chunk of the uploaded file, query the ChromaDB vector store for nearest neighbours (`query_similarity`) above a configurable similarity threshold.
  3. Aggregate matching chunks by `source_path` (the confidential file in the vault).
  4. Standardize on the `Candidate` dataclass:
     ```python
     @dataclass
     class Candidate:
         source_path: str               # Vault document path that matched
         top_score: float                 # Highest cosine similarity score observed
         matched_chunk_ids: list[str]    # Unique IDs of matched chunks
         matched_chunk_texts: list[str]  # Text of matched chunks from vault doc
         query_chunk_indices: list[int]  # Which uploaded chunk indices triggered the hit
     ```
  5. **Fast Path:** If no chunks exceed the similarity threshold, immediately return an empty candidate list `[]`. The file upload pipeline bypasses all expensive LLM checks and completes in milliseconds.

### [ADR-012] Cosine Similarity Thresholding & File Safeguards
* **Date:** 2026-11-27
* **Status:** Implemented & Verified (Phase 4)
* **Context:** If the similarity threshold is too low, common greetings or open-source licenses generate spurious candidates. If too high, minor edits or rephrased confidential text bypasses detection. In addition, massive multi-hundred-megabyte files (e.g. video files, large datasets) could consume substantial CPU if chunked synchronously.
* **Decision:**
  1. Default similarity threshold: **`0.65`** (configured in `config.yaml` under `matching.similarity_threshold`).
  2. Max file size: **`10 MB`** (configured via `matching.max_file_size_mb`). Files larger than this threshold are skipped or flagged for administrative review.
  3. Text extraction handles common document formats: `.txt`, `.md`, `.py`, `.js`, `.ts`, `.json`, `.csv`, `.pdf`, `.yaml`, `.sql`, `.env`, `.log`.
  4. Unsupported binary formats (e.g., compiled `.exe`, `.dll`, audio, video) gracefully return zero chunks and an empty candidate list without raising unhandled exceptions.

---

## Phase 4 Verification & Test Matrix

* **Unit Test Suite:** 57 tests passed (`pytest -v`), including 6 new tests in `tests/unit/test_upload_scanner.py` covering byte extraction, empty/oversized file handling, empty vector store fast path, multi-chunk candidate aggregation, threshold clean miss, and file path input.
* **Live Model Suite:** 3 tests passed (`pytest -m llm -v -s`), including live upload similarity search against `nomic-embed-text`.
* **Live Interactive Demonstration:** `python scripts/demo_phase4.py` verified end-to-end:
  - Exact/near duplicate M&A leak: flagged with **0.890** similarity score.
  - Classified code leak: flagged with **0.850** similarity score.
  - Benign sorting algorithm & lunch chat: clean miss, fast path returns `[]` with **zero LLM calls**.

---

## Phase 5: Semantic Verification via Local LLM

### [ADR-013] Semantic Verification Prompt & JSON Schema Contract (`llm_verifier.py`)
* **Date:** 2026-11-27
* **Status:** Implemented & Verified (Phase 5)
* **Context:** Vector embeddings measure geometric proximity in latent space. Two documents sharing identical boilerplate (such as legal definitions, MIT license headers, or standard corporate email footers) may produce cosine similarity $> 0.70$ despite the uploaded document containing zero actual confidential substance.
* **Decision:**
  1. Build `backend/matching/llm_verifier.py` on top of Phase 2's prompt-agnostic `llm_client.py`.
  2. Enforce strict JSON output schema at the model layer:
     ```json
     {
       "type": "object",
       "properties": {
         "is_match": {"type": "boolean"},
         "confidence": {"type": "number"},
         "reason": {"type": "string"}
       },
       "required": ["is_match", "confidence", "reason"]
     }
     ```
  3. The prompt explicitly instructs the LLM to separate substantive leaks (confidential pricing, code derivation, acquisition plans) from superficial shared boilerplate.
  4. Follow "Fail Safe, Never Fail Open": on client timeout or communication failure, return `is_match=True` with `needs_review=True`.

### [ADR-014] Verification Funneling & Negative Filter ("Similar but Not Confidential")
* **Date:** 2026-11-27
* **Status:** Implemented & Verified (Phase 5)
* **Context:** Sending every file upload to the LLM destroys throughput and introduces multi-second latency.
* **Decision:**
  1. **Strict Funneling:** `verify_match()` is called **only** when Phase 4 produces non-empty candidate documents.
  2. If Phase 4 returns empty candidates (`[]`), `scan_and_verify()` completes on the fast path ($< 20\text{ ms}$) with `matched=False` and zero LLM calls.
  3. The LLM acts as a negative filter for template matches: it discounts matching boilerplate phrases and only confirms matches where intellectual property or proprietary facts are exposed.

### [ADR-015] Unified VectorMatchResult Contract for Risk Fusion
* **Date:** 2026-11-27
* **Status:** Implemented & Verified (Phase 5)
* **Context:** Phase 6 (Risk Fusion Engine) requires an immutable, standardized data contract representing the outcome of the file upload inspection pipeline.
* **Decision:**
  - Standardize on `VectorMatchResult`:
    ```python
    @dataclass(frozen=True)
    class VectorMatchResult:
        matched: bool                   # Final verified verdict
        matched_source_path: str | None # File path in vault that matched
        similarity_score: float         # Cosine similarity from vector retrieval
        llm_verdict: bool | None        # LLM semantic confirmation (None if fast path)
        llm_reason: str | None          # Explainable reason for audit log
        needs_review: bool = False      # Flagged if verifier degraded safely
    ```

---

## Phase 5 Verification & Test Matrix

* **Unit Test Suite:** 63 tests passed (`pytest -v`), including 6 new tests in `tests/unit/test_llm_verifier.py` covering substantive leak verification, boilerplate rejection (crucial negative test), fail-safe timeout degradation, fast-path LLM bypass, and candidate escalation.
* **Live Model Suite:** 4 tests passed (`pytest -m llm -v -s`), validating live Ollama chat verification (`llama3.2:3b`), live embedding retrieval (`nomic-embed-text`), and combined end-to-end matching.
* **Live Interactive Demonstration:** `python scripts/demo_phase5.py` verified end-to-end:
  - Substantive M&A leak: caught and confirmed (`is_match=True`, BLOCKED).
  - Shared legal boilerplate: similarity 0.685 rejected by LLM (`is_match=False`, ALLOWED).
  - Unrelated file: fast path bypasses LLM entirely in < 400ms (`is_match=None`, ALLOWED).

---

## Phase 6: Risk Fusion Engine

### [ADR-016] Risk Fusion Engine Architecture & Critical Short-Circuit Invariant (`fusion.py`)
* **Date:** 2026-11-27
* **Status:** Implemented & Verified (Phase 6)
* **Context:** The system receives signals from distinct channels: deterministic checks (Tier 0), heuristics (Tier 1), contextual text classification (Tier 2), and document vector matching (Phase 5). A unified decision engine must merge these signals into a single, explainable `RiskResult` without allowing subjective scores to dilute algorithmic certainty.
* **Decision:**
  1. **Strict Short-Circuit Invariant:**
     - Any Tier 0 algorithmic hit (Luhn credit card, Verhoeff Aadhaar, PAN, AWS secret, DB URI credentials) short-circuits immediately to **CRITICAL** (`score = 1.0`).
     - Any confirmed confidential vector match (`vector_match.matched is True`) short-circuits immediately to **CRITICAL** (`score = 1.0`), carrying the matched source file and explanation.
  2. Under no circumstance can lower LLM confidence or heuristic weights override a Tier 0 or confirmed vector match.

### [ADR-017] Deterministic Weighted Scoring & Ambiguity Escalation Policy
* **Date:** 2026-11-27
* **Status:** Implemented & Verified (Phase 6)
* **Context:** When neither Tier 0 nor a confirmed file match is present, the engine must handle ambiguous heuristic combinations and evaluate whether to invoke the Tier 2 LLM.
* **Decision:**
  1. **Tier 2 Escalation Policy (`should_escalate_tier2`):**
     - If Tier 0 fired: returns `False` (already Critical; saves CPU/latency).
     - If Tier 1 is empty: returns `False` (clean; fast-path allow).
     - If Tier 1 fired: returns `True` (warrants LLM contextual disambiguation).
  2. **LLM Context Disambiguation:**
     - If Tier 2 confirms sensitive: elevates risk score to `HIGH` / `CRITICAL`.
     - If Tier 2 determines benign (e.g. public commit SHA triggering entropy): actively suppresses the heuristic score to `LOW` / `NONE`, eliminating false positives.
     - If Tier 2 times out: degrades safely to `HIGH` with `needs_review=True`.
  3. **Probabilistic Diminishing Returns for Heuristics:**
     Multi-signal Tier 1 combinations are combined deterministically using independent probabilistic aggregation:
     $$S = 1 - \prod_{i=1}^{n} (1 - w_i \cdot c_i)$$
     mapped to configurable risk bands (`CRITICAL: 0.95`, `HIGH: 0.70`, `MEDIUM: 0.40`, `LOW: 0.15`).

---

## Phase 6 Verification & Test Matrix

* **Unit Test Suite:** 73 tests passed (`pytest -v`), including 10 new tests in `tests/unit/test_fusion.py` validating Tier 0 short-circuit, vector match short-circuit, escalation gating, LLM elevation, LLM false-positive suppression, fail-safe degradation, and deterministic repeatability.
* **Live Interactive Demonstration:** `python scripts/demo_phase6.py` verified end-to-end across 6 multi-signal scenarios.



