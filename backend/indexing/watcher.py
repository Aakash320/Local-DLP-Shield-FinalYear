"""Real-time filesystem watcher for the confidential documents vault.

Uses watchdog to listen for file additions, edits, renames, and deletions.
Automatically triggers vector indexing and SQLite updates with debouncing.
"""

import logging
from pathlib import Path
import threading
import time
from typing import Callable

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from .full_reindex import SUPPORTED_EXTENSIONS, VaultIndexer

logger = logging.getLogger(__name__)

DEFAULT_DEBOUNCE_SECONDS = 0.5


class VaultEventHandler(FileSystemEventHandler):
    """Handles watchdog filesystem events with debouncing for editor saves."""

    def __init__(
        self,
        indexer: VaultIndexer,
        debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
        on_event_callback: Callable[[str, str], None] | None = None,
    ):
        super().__init__()
        self.indexer = indexer
        self.debounce_seconds = debounce_seconds
        self.on_event_callback = on_event_callback
        self._last_event_time: dict[str, float] = {}
        self._lock = threading.Lock()

    def _should_process(self, path_str: str) -> bool:
        path = Path(path_str)
        if path.name.startswith((".", "~")) or path.name.endswith(".tmp"):
            return False
        return path.suffix.lower() in SUPPORTED_EXTENSIONS

    def _debounce(self, path_str: str) -> bool:
        now = time.time()
        with self._lock:
            last = self._last_event_time.get(path_str, 0.0)
            if now - last < self.debounce_seconds:
                return False
            self._last_event_time[path_str] = now
            return True

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory or not self._should_process(event.src_path):
            return
        if self._debounce(event.src_path):
            logger.info("Watchdog detected file creation: %s", event.src_path)
            res = self.indexer.sync_file(event.src_path)
            if self.on_event_callback:
                self.on_event_callback("created", event.src_path)

    def on_modified(self, event: FileSystemEvent) -> None:
        if event.is_directory or not self._should_process(event.src_path):
            return
        if self._debounce(event.src_path):
            logger.info("Watchdog detected file modification: %s", event.src_path)
            res = self.indexer.sync_file(event.src_path)
            if self.on_event_callback:
                self.on_event_callback("modified", event.src_path)

    def on_deleted(self, event: FileSystemEvent) -> None:
        if event.is_directory or not self._should_process(event.src_path):
            return
        with self._lock:
            self._last_event_time.pop(event.src_path, None)
        logger.info("Watchdog detected file deletion: %s", event.src_path)
        self.indexer.remove_file(event.src_path)
        if self.on_event_callback:
            self.on_event_callback("deleted", event.src_path)

    def on_moved(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        logger.info(
            "Watchdog detected file move: %s -> %s",
            event.src_path,
            event.dest_path,
        )
        # Purge old path, sync new destination path
        self.indexer.remove_file(event.src_path)
        if self._should_process(event.dest_path):
            self.indexer.sync_file(event.dest_path)
        if self.on_event_callback:
            self.on_event_callback("moved", event.dest_path)


class VaultWatcher:
    """Manages the background watchdog observer thread."""

    def __init__(
        self,
        vault_path: Path | str | None = None,
        indexer: VaultIndexer | None = None,
        on_event_callback: Callable[[str, str], None] | None = None,
    ):
        self.indexer = indexer or VaultIndexer(vault_path=vault_path)
        self.vault_path = Path(self.indexer.vault_path)
        self.vault_path.mkdir(parents=True, exist_ok=True)

        self.handler = VaultEventHandler(
            indexer=self.indexer,
            on_event_callback=on_event_callback,
        )
        self.observer = Observer()
        self._is_running = False

    def start(self) -> None:
        """Start monitoring the vault directory in the background."""
        if self._is_running:
            return
        self.observer.schedule(
            self.handler, str(self.vault_path), recursive=True
        )
        self.observer.start()
        self._is_running = True
        logger.info("VaultWatcher active on %s", self.vault_path)

    def stop(self) -> None:
        """Stop the background watcher."""
        if not self._is_running:
            return
        self.observer.stop()
        self.observer.join(timeout=5.0)
        self._is_running = False
        logger.info("VaultWatcher stopped.")

    @property
    def is_running(self) -> bool:
        return self._is_running
