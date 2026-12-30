from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .paths import cache_dir, english_cli_home, glossary_dir


def _normalize_word(word: str) -> str:
    normalized = word.strip().lower()
    if not normalized:
        raise ValueError("word must not be empty")
    return normalized


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """SQLite persistence and one-time, non-destructive legacy cache import."""

    schema_version = 2

    def __init__(
        self,
        path: str | Path | None = None,
        legacy_cache: str | Path | None = None,
        legacy_glossaries: str | Path | None = None,
    ) -> None:
        self.path = Path(path) if path is not None else english_cli_home() / "english-cli.sqlite3"
        self.path = self.path.expanduser()
        self.legacy_cache = Path(legacy_cache) if legacy_cache is not None else cache_dir()
        self.legacy_glossaries = (
            Path(legacy_glossaries) if legacy_glossaries is not None else glossary_dir()
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()
        self._import_legacy_data()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > self.schema_version:
                raise RuntimeError(
                    f"Database schema version {version} is newer than supported "
                    f"version {self.schema_version}"
                )
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS words (
                    word TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS definitions (
                    id INTEGER PRIMARY KEY,
                    word TEXT NOT NULL REFERENCES words(word) ON DELETE CASCADE,
                    position INTEGER NOT NULL,
                    part_of_speech TEXT NOT NULL DEFAULT '',
                    definition TEXT NOT NULL,
                    UNIQUE(word, position)
                );
                CREATE TABLE IF NOT EXISTS examples (
                    word TEXT PRIMARY KEY REFERENCES words(word) ON DELETE CASCADE,
                    content TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS srs_state (
                    word TEXT PRIMARY KEY REFERENCES words(word) ON DELETE CASCADE,
                    repetitions INTEGER NOT NULL DEFAULT 0,
                    ease_factor REAL NOT NULL DEFAULT 2.5,
                    interval INTEGER NOT NULL DEFAULT 0,
                    due_date TEXT NOT NULL,
                    last_reviewed TEXT
                );
                CREATE TABLE IF NOT EXISTS known_words (
                    word TEXT PRIMARY KEY,
                    added_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY,
                    source_path TEXT NOT NULL,
                    label TEXT NOT NULL,
                    page_from INTEGER,
                    page_to INTEGER,
                    created_at TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_document_source_range
                    ON documents(source_path, COALESCE(page_from, -1), COALESCE(page_to, -1));
                CREATE TABLE IF NOT EXISTS document_words (
                    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    word TEXT NOT NULL,
                    occurrences INTEGER NOT NULL,
                    selected INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(document_id, word)
                );
                CREATE TABLE IF NOT EXISTS glossaries (
                    id INTEGER PRIMARY KEY,
                    document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
                    source_path TEXT UNIQUE,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS word_contexts (
                    word TEXT NOT NULL REFERENCES words(word) ON DELETE CASCADE,
                    context_hash TEXT NOT NULL,
                    definition TEXT NOT NULL,
                    example TEXT NOT NULL DEFAULT '',
                    sentence TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    source_reference TEXT NOT NULL DEFAULT '',
                    timestamp TEXT NOT NULL,
                    PRIMARY KEY(word, context_hash)
                );
                CREATE TABLE IF NOT EXISTS review_log (
                    id INTEGER PRIMARY KEY,
                    word TEXT NOT NULL REFERENCES words(word) ON DELETE CASCADE,
                    rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 4),
                    reviewed_at TEXT NOT NULL,
                    interval INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS app_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_srs_due_date ON srs_state(due_date);
                CREATE INDEX IF NOT EXISTS idx_review_word_date
                    ON review_log(word, reviewed_at);
                """
            )
            connection.execute(f"PRAGMA user_version = {self.schema_version}")

    def _import_legacy_data(self) -> None:
        with self._connect() as connection:
            imported = connection.execute(
                "SELECT value FROM metadata WHERE key = 'legacy_import_v1'"
            ).fetchone()
            if imported:
                return

            dict_path = self.legacy_cache / "dict_cache.json"
            srs_path = self.legacy_cache / "srs_cache.json"
            known_path = self.legacy_cache / "known_words.txt"

            dict_data = self._read_json_object(dict_path)
            srs_data = self._read_json_object(srs_path)
            for raw_word, entry in dict_data.items():
                if not isinstance(entry, dict):
                    raise ValueError(f"Invalid dictionary cache entry for {raw_word!r}")
                word = _normalize_word(raw_word)
                self._save_word(connection, word, entry)
            for raw_word, state in srs_data.items():
                if not isinstance(state, dict):
                    raise ValueError(f"Invalid SRS cache entry for {raw_word!r}")
                word = _normalize_word(raw_word)
                if connection.execute(
                    "SELECT 1 FROM words WHERE word = ?", (word,)
                ).fetchone():
                    self._save_srs(connection, word, state)

            if known_path.is_file():
                for line in known_path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        connection.execute(
                            "INSERT OR IGNORE INTO known_words(word, added_at) VALUES (?, ?)",
                            (_normalize_word(line), _now()),
                        )

            if self.legacy_glossaries.is_dir():
                for file_path in sorted(self.legacy_glossaries.glob("*.md")):
                    content = file_path.read_text(encoding="utf-8")
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO glossaries(source_path, content, created_at)
                        VALUES (?, ?, ?)
                        """,
                        (str(file_path.resolve()), content, _now()),
                    )

            connection.execute(
                "INSERT INTO metadata(key, value) VALUES ('legacy_import_v1', ?)",
                (_now(),),
            )

    @staticmethod
    def _read_json_object(path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Cannot import invalid JSON from {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"Cannot import {path}: expected a JSON object")
        return data

    @staticmethod
    def _save_word(
        connection: sqlite3.Connection, word: str, entry: dict[str, Any]
    ) -> None:
        connection.execute(
            "INSERT OR IGNORE INTO words(word, created_at) VALUES (?, ?)",
            (word, _now()),
        )
        definitions = entry.get("definitions", [])
        if not isinstance(definitions, list):
            raise ValueError(f"Definitions for {word!r} must be a list")
        connection.execute("DELETE FROM definitions WHERE word = ?", (word,))
        for position, item in enumerate(definitions):
            if isinstance(item, str):
                part_of_speech, definition = "", item
            elif isinstance(item, dict):
                part_of_speech = str(item.get("pos", ""))
                definition = str(item.get("definition", ""))
            else:
                raise ValueError(f"Invalid definition for {word!r}")
            if definition:
                connection.execute(
                    """
                    INSERT INTO definitions(word, position, part_of_speech, definition)
                    VALUES (?, ?, ?, ?)
                    """,
                    (word, position, part_of_speech, definition),
                )
        examples = entry.get("examples")
        if examples is not None and not isinstance(examples, str):
            raise ValueError(f"Examples for {word!r} must be text")
        if isinstance(examples, str) and examples:
            connection.execute(
                """
                INSERT INTO examples(word, content) VALUES (?, ?)
                ON CONFLICT(word) DO UPDATE SET content = excluded.content
                """,
                (word, examples),
            )
        elif "examples" in entry:
            connection.execute("DELETE FROM examples WHERE word = ?", (word,))
        contexts = entry.get("contexts")
        if contexts is not None:
            if not isinstance(contexts, dict):
                raise ValueError(f"Contexts for {word!r} must be an object")
            for context_hash, context in contexts.items():
                if not isinstance(context_hash, str) or not isinstance(context, dict):
                    raise ValueError(f"Invalid context for {word!r}")
                source = context.get("source", {})
                if not isinstance(source, dict):
                    source = {}
                connection.execute(
                    """
                    INSERT INTO word_contexts(
                        word, context_hash, definition, example, sentence,
                        source_path, source_reference, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(word, context_hash) DO UPDATE SET
                        definition = excluded.definition,
                        example = excluded.example,
                        sentence = excluded.sentence,
                        source_path = excluded.source_path,
                        source_reference = excluded.source_reference,
                        timestamp = excluded.timestamp
                    """,
                    (
                        word,
                        context_hash,
                        str(context.get("definition", "")),
                        str(context.get("example", "")),
                        str(context.get("sentence", "")),
                        str(source.get("path", "")),
                        str(source.get("reference", "")),
                        str(context.get("timestamp", _now())),
                    ),
                )

    @staticmethod
    def _save_srs(
        connection: sqlite3.Connection, word: str, state: dict[str, Any]
    ) -> None:
        repetitions = int(state.get("repetitions", state.get("reps", 0)))
        ease_factor = float(state.get("ease_factor", state.get("ease", 2.5)))
        interval = int(state.get("interval", 0))
        due = state.get("due_date", state.get("next_review")) or date.today().isoformat()
        last_reviewed = state.get("last_reviewed")
        try:
            date.fromisoformat(str(due))
            if last_reviewed is not None:
                date.fromisoformat(str(last_reviewed))
        except ValueError as exc:
            raise ValueError(f"Invalid SRS date for {word!r}") from exc
        connection.execute(
            """
            INSERT INTO srs_state(
                word, repetitions, ease_factor, interval, due_date, last_reviewed
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(word) DO UPDATE SET
                repetitions = excluded.repetitions,
                ease_factor = excluded.ease_factor,
                interval = excluded.interval,
                due_date = excluded.due_date,
                last_reviewed = excluded.last_reviewed
            """,
            (word, repetitions, ease_factor, interval, str(due), last_reviewed),
        )

    def _word_connection(self, connection: sqlite3.Connection, word: str) -> dict[str, Any] | None:
        row = connection.execute("SELECT word FROM words WHERE word = ?", (word,)).fetchone()
        if row is None:
            return None
        definitions = connection.execute(
            """
            SELECT part_of_speech, definition FROM definitions
            WHERE word = ? ORDER BY position
            """,
            (word,),
        ).fetchall()
        example = connection.execute(
            "SELECT content FROM examples WHERE word = ?", (word,)
        ).fetchone()
        contexts = connection.execute(
            """
            SELECT context_hash, definition, example, sentence, source_path,
                   source_reference, timestamp
            FROM word_contexts WHERE word = ? ORDER BY timestamp
            """,
            (word,),
        ).fetchall()
        result: dict[str, Any] = {
            "word": word,
            "definitions": [
                {"pos": item["part_of_speech"], "definition": item["definition"]}
                for item in definitions
            ],
        }
        if example:
            result["examples"] = example["content"]
        if contexts:
            result["contexts"] = {
                item["context_hash"]: {
                    "definition": item["definition"],
                    "example": item["example"],
                    "sentence": item["sentence"],
                    "source": {
                        "path": item["source_path"],
                        "reference": item["source_reference"],
                        "context_hash": item["context_hash"],
                    },
                    "timestamp": item["timestamp"],
                }
                for item in contexts
            }
        return result

    def get_word(self, word: str) -> dict[str, Any] | None:
        normalized = _normalize_word(word)
        with self._connect() as connection:
            return self._word_connection(connection, normalized)

    def get_all_words(self) -> dict[str, dict[str, Any]]:
        with self._connect() as connection:
            words = connection.execute("SELECT word FROM words ORDER BY word").fetchall()
            return {
                row["word"]: self._word_connection(connection, row["word"]) or {}
                for row in words
            }

    def save_word(
        self,
        word: str,
        definitions: list[dict[str, str]],
        examples: str | None = None,
    ) -> None:
        normalized = _normalize_word(word)
        with self._connect() as connection:
            entry: dict[str, Any] = {"definitions": definitions}
            if examples is not None:
                entry["examples"] = examples
            self._save_word(connection, normalized, entry)

    def save_context(
        self,
        word: str,
        context_hash: str,
        definition: str,
        example: str,
        sentence: str,
        source_path: str,
        source_reference: str = "",
    ) -> dict[str, Any]:
        normalized = _normalize_word(word)
        timestamp = _now()
        with self._connect() as connection:
            if not connection.execute(
                "SELECT 1 FROM words WHERE word = ?", (normalized,)
            ).fetchone():
                connection.execute(
                    "INSERT INTO words(word, created_at) VALUES (?, ?)",
                    (normalized, timestamp),
                )
            connection.execute(
                """
                INSERT INTO word_contexts(
                    word, context_hash, definition, example, sentence,
                    source_path, source_reference, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(word, context_hash) DO UPDATE SET
                    definition = excluded.definition,
                    example = excluded.example,
                    sentence = excluded.sentence,
                    source_path = excluded.source_path,
                    source_reference = excluded.source_reference,
                    timestamp = excluded.timestamp
                """,
                (
                    normalized,
                    context_hash,
                    definition,
                    example,
                    sentence,
                    source_path,
                    source_reference,
                    timestamp,
                ),
            )
        return {
            "context_hash": context_hash,
            "definition": definition,
            "example": example,
            "sentence": sentence,
            "source": {
                "path": source_path,
                "reference": source_reference,
                "context_hash": context_hash,
            },
            "timestamp": timestamp,
        }

    def word_keys(self) -> set[str]:
        with self._connect() as connection:
            return {row["word"] for row in connection.execute("SELECT word FROM words")}

    def known_words(self) -> set[str]:
        with self._connect() as connection:
            return {
                row["word"] for row in connection.execute("SELECT word FROM known_words")
            }

    def mark_known(self, words: list[str] | set[str]) -> None:
        with self._connect() as connection:
            for word in words:
                connection.execute(
                    "INSERT OR IGNORE INTO known_words(word, added_at) VALUES (?, ?)",
                    (_normalize_word(word), _now()),
                )

    def get_srs_state(self, word: str) -> dict[str, Any] | None:
        normalized = _normalize_word(word)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT repetitions, ease_factor, interval, due_date, last_reviewed
                FROM srs_state WHERE word = ?
                """,
                (normalized,),
            ).fetchone()
        if row is None:
            return None
        return dict(row)

    def save_srs_state(self, word: str, state: dict[str, Any]) -> None:
        normalized = _normalize_word(word)
        with self._connect() as connection:
            self._save_srs(connection, normalized, state)

    def remove_srs_state(self, word: str) -> bool:
        normalized = _normalize_word(word)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT repetitions, interval FROM srs_state WHERE word = ?
                """,
                (normalized,),
            ).fetchone()
            if row is None:
                return False
            if int(row["repetitions"]) != 0 or int(row["interval"]) != 0:
                return False
            connection.execute(
                "DELETE FROM srs_state WHERE word = ?",
                (normalized,),
            )
            return True

    def get_srs_cache(self) -> dict[str, dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT word, repetitions, ease_factor, interval, due_date, last_reviewed
                FROM srs_state ORDER BY word
                """
            ).fetchall()
        return {
            row["word"]: {
                "reps": row["repetitions"],
                "ease": row["ease_factor"],
                "interval": row["interval"],
                "next_review": row["due_date"],
                "last_reviewed": row["last_reviewed"],
            }
            for row in rows
        }

    def save_srs_cache(self, values: dict[str, dict[str, Any]]) -> None:
        with self._connect() as connection:
            for word, state in values.items():
                normalized = _normalize_word(word)
                if connection.execute(
                    "SELECT 1 FROM words WHERE word = ?", (normalized,)
                ).fetchone():
                    self._save_srs(connection, normalized, state)

    def due_words(self, today: str | None = None) -> list[str]:
        due = today or date.today().isoformat()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT words.word FROM words
                LEFT JOIN srs_state ON srs_state.word = words.word
                WHERE srs_state.word IS NULL OR srs_state.due_date <= ?
                ORDER BY words.word
                """,
                (due,),
            ).fetchall()
        return [row["word"] for row in rows]

    def record_review(self, word: str, rating: int, state: dict[str, Any]) -> None:
        if rating not in (1, 2, 3, 4):
            raise ValueError("rating must be between 1 and 4")
        normalized = _normalize_word(word)
        reviewed_at = _now()
        with self._connect() as connection:
            if not connection.execute(
                "SELECT 1 FROM words WHERE word = ?", (normalized,)
            ).fetchone():
                raise KeyError(f"Word is not in the dictionary: {normalized}")
            self._save_srs(connection, normalized, state)
            connection.execute(
                """
                INSERT INTO review_log(word, rating, reviewed_at, interval)
                VALUES (?, ?, ?, ?)
                """,
                (normalized, rating, reviewed_at, int(state["interval"])),
            )

    def get_stats(self, today: str | None = None) -> dict[str, Any]:
        due = today or date.today().isoformat()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT words.word, srs_state.repetitions, srs_state.interval,
                       srs_state.due_date, srs_state.last_reviewed
                FROM words LEFT JOIN srs_state ON srs_state.word = words.word
                """
            ).fetchall()
        due_count = 0
        reviewed = 0
        learning = 0
        mastered = 0
        upcoming: dict[str, int] = {}
        for row in rows:
            if row["due_date"] is None:
                due_count += 1
                continue
            if row["due_date"] <= due:
                due_count += 1
            else:
                upcoming[row["due_date"]] = upcoming.get(row["due_date"], 0) + 1
            has_review = row["last_reviewed"] is not None or row["repetitions"] > 0
            if has_review:
                reviewed += 1
                if row["interval"] >= 7:
                    mastered += 1
                else:
                    learning += 1
        return {
            "total_words": len(rows),
            "reviewed": reviewed,
            "due_today": due_count,
            "learning": learning,
            "mastered": mastered,
            "upcoming": dict(sorted(upcoming.items())[:5]),
        }

    def add_document(
        self,
        source_path: str,
        label: str,
        candidates: list[tuple[str, int]],
        page_from: int | None = None,
        page_to: int | None = None,
        selected_words: set[str] | None = None,
    ) -> int:
        normalized_path = str(Path(source_path).expanduser().resolve())
        selected = {_normalize_word(word) for word in (selected_words or set())}
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id FROM documents
                WHERE source_path = ? AND page_from IS ? AND page_to IS ?
                """,
                (normalized_path, page_from, page_to),
            ).fetchone()
            if row:
                document_id = row["id"]
                connection.execute(
                    "UPDATE documents SET label = ?, created_at = ? WHERE id = ?",
                    (label, _now(), document_id),
                )
            else:
                cursor = connection.execute(
                    """
                    INSERT INTO documents(source_path, label, page_from, page_to, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (normalized_path, label, page_from, page_to, _now()),
                )
                document_id = cursor.lastrowid
            connection.execute(
                "DELETE FROM document_words WHERE document_id = ?", (document_id,)
            )
            connection.executemany(
                """
                INSERT INTO document_words(document_id, word, occurrences, selected)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (document_id, _normalize_word(word), int(count), int(word.lower() in selected))
                    for word, count in candidates
                ],
            )
            return int(document_id)

    def get_document(self, document_id: int) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, source_path, label, page_from, page_to
                FROM documents WHERE id = ?
                """,
                (document_id,),
            ).fetchone()
            if row is None:
                return None
            result = dict(row)
            result["candidates"] = [
                dict(candidate)
                for candidate in connection.execute(
                    """
                    SELECT word, occurrences, selected FROM document_words
                    WHERE document_id = ? ORDER BY occurrences DESC, word
                    """,
                    (document_id,),
                )
            ]
            return result

    def select_document_words(self, document_id: int, selected_words: set[str]) -> None:
        selected = {_normalize_word(word) for word in selected_words}
        with self._connect() as connection:
            if not connection.execute(
                "SELECT 1 FROM documents WHERE id = ?", (document_id,)
            ).fetchone():
                raise KeyError(f"Unknown document id: {document_id}")
            connection.execute(
                "UPDATE document_words SET selected = 0 WHERE document_id = ?",
                (document_id,),
            )
            for word in selected:
                connection.execute(
                    """
                    UPDATE document_words SET selected = 1
                    WHERE document_id = ? AND word = ?
                    """,
                    (document_id, word),
                )

    def save_glossary(
        self, content: str, source_path: str | None = None, document_id: int | None = None
    ) -> None:
        unique_source = source_path
        if unique_source is None and document_id is not None:
            unique_source = f"document:{document_id}"
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO glossaries(document_id, source_path, content, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(source_path) DO UPDATE SET
                    document_id = excluded.document_id,
                    content = excluded.content,
                    created_at = excluded.created_at
                """,
                (document_id, unique_source, content, _now()),
            )

    def get_ai_settings(self) -> dict[str, str]:
        defaults = {
            "provider": "freellmapi",
            "endpoint": "http://localhost:3001/v1/chat/completions",
            "model": "auto:fast",
        }
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT setting_key, setting_value FROM app_settings
                WHERE setting_key IN ('ai_provider', 'ai_endpoint', 'ai_model')
                """
            ).fetchall()
        stored = {row["setting_key"]: row["setting_value"] for row in rows}
        return {
            "provider": stored.get("ai_provider", defaults["provider"]),
            "endpoint": stored.get("ai_endpoint", defaults["endpoint"]),
            "model": stored.get("ai_model", defaults["model"]),
        }

    def save_ai_settings(
        self, provider: str, endpoint: str, model: str
    ) -> None:
        values = {
            "ai_provider": provider,
            "ai_endpoint": endpoint,
            "ai_model": model,
        }
        with self._connect() as connection:
            connection.executemany(
                """
                INSERT INTO app_settings(setting_key, setting_value)
                VALUES (?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    setting_value = excluded.setting_value
                """,
                values.items(),
            )


def default_database() -> Database:
    return Database()
