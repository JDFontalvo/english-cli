from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Callable

try:
    from PySide6.QtCore import QObject, QRunnable, QThreadPool, QUrl, Qt, Signal, Slot
    from PySide6.QtGui import QIcon
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import (
        QApplication,
        QFileDialog,
        QInputDialog,
        QLineEdit,
        QMainWindow,
        QMessageBox,
    )
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith("PySide6"):
        raise SystemExit(
            "The desktop app requires PySide6. Install it with "
            "`python -m pip install -e '.[desktop]'`."
        ) from exc
    raise

from .services import (
    complete_triage,
    due_cards,
    evaluate_recall,
    export_document_markdown,
    extract_candidates,
    deny_review_word,
    export_interactive_markdown,
    get_statistics,
    load_interactive_chunk,
    load_interactive_document,
    lookup_context,
    lookup_word,
    queue_review_word,
    submit_review,
    test_ai_connection,
)
from .ai_config import (
    api_key_status,
    clear_api_key,
    effective_ai_settings,
    save_api_key,
    validate_ai_settings,
)
from .storage import Database


def _icon_path() -> Path:
    return Path(__file__).with_name("assets") / "english-cli.svg"


class WorkerSignals(QObject):
    finished = Signal(str, str, str)


class Worker(QRunnable):
    def __init__(self, event_name: str, operation: Callable[[], Any]) -> None:
        super().__init__()
        self.task_id = str(id(self))
        self.event_name = event_name
        self.operation = operation
        self.signals = WorkerSignals()

    def run(self) -> None:
        try:
            result = self.operation()
            payload = json.dumps(result, ensure_ascii=False)
            self.signals.finished.emit(self.task_id, self.event_name, payload)
        except Exception as exc:
            payload = json.dumps(
                {"message": str(exc), "error_type": type(exc).__name__},
                ensure_ascii=False,
            )
            self.signals.finished.emit(
                self.task_id, f"{self.event_name}.error", payload
            )


class Backend(QObject):
    event = Signal(str, str)

    def __init__(self, database: Database, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.database = database
        self.pool = QThreadPool.globalInstance()
        self._active_workers: dict[str, Worker] = {}

    def _submit(self, name: str, operation: Callable[[], Any]) -> None:
        worker = Worker(name, operation)
        worker.signals.finished.connect(self._worker_finished)
        self._active_workers[worker.task_id] = worker
        self.pool.start(worker)

    @Slot(str, str, str)
    def _worker_finished(self, task_id: str, name: str, payload: str) -> None:
        self.event.emit(name, payload)
        self._active_workers.pop(task_id, None)

    def _invalid_payload(self, name: str, exc: Exception) -> None:
        self.event.emit(
            f"{name}.error",
            json.dumps(
                {"message": str(exc), "error_type": type(exc).__name__},
                ensure_ascii=False,
            ),
        )

    @Slot(str)
    def lookupWord(self, lookup_json: str) -> None:
        try:
            request = json.loads(lookup_json)
            if isinstance(request, dict):
                word = request.get("word", "")
                if not isinstance(word, str):
                    raise ValueError("Word must be text")
                include_examples = request.get("include_examples", False)
                if not isinstance(include_examples, bool):
                    raise ValueError("include_examples must be a boolean")
            else:
                word = request
                if not isinstance(word, str):
                    raise ValueError("Word must be text")
                include_examples = False
            self._submit(
                "lookup",
                lambda: lookup_word(
                    word,
                    include_examples=include_examples,
                    database=self.database,
                ),
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("lookup", exc)

    @Slot(str)
    def extractDocument(self, options_json: str) -> None:
        try:
            options = json.loads(options_json)
            if not isinstance(options, dict) or not isinstance(
                options.get("path"), str
            ) or not options["path"].strip():
                raise ValueError("Choose a document first")
            for key in ("page_from", "page_to", "limit"):
                value = options.get(key)
                if value is not None and type(value) is not int:
                    label = key.replace("_", " ").capitalize()
                    raise ValueError(f"{label} must be a whole number")
            self._submit(
                "document",
                lambda: extract_candidates(
                    str(options["path"]),
                    page_from=options.get("page_from"),
                    page_to=options.get("page_to"),
                    limit=options.get("limit"),
                    database=self.database,
                ),
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("document", exc)

    @Slot(str)
    def loadInteractiveDocument(self, options_json: str) -> None:
        try:
            options = json.loads(options_json)
            if not isinstance(options, dict) or not isinstance(options.get("path"), str):
                raise ValueError("Choose a document first")
            for key in ("page_from", "page_to"):
                value = options.get(key)
                if value is not None and type(value) is not int:
                    raise ValueError(f"{key.replace('_', ' ')} must be a whole number")
            session_id = options.get("session_id")
            if not isinstance(session_id, str) or not session_id:
                raise ValueError("Reader session id is required")
            self._submit(
                "interactive-document",
                lambda: {
                    **load_interactive_document(
                        options["path"],
                        page_from=options.get("page_from"),
                        page_to=options.get("page_to"),
                        database=self.database,
                    ),
                    "session_id": session_id,
                },
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("interactive-document", exc)

    @Slot(str)
    def loadInteractiveChunk(self, options_json: str) -> None:
        self._load_interactive_chunk(options_json, "interactive-chunk")

    @Slot(str)
    def prefetchInteractiveChunk(self, options_json: str) -> None:
        self._load_interactive_chunk(options_json, "interactive-chunk-prefetch")

    def _load_interactive_chunk(self, options_json: str, event_name: str) -> None:
        try:
            options = json.loads(options_json)
            if not isinstance(options, dict) or not isinstance(options.get("path"), str):
                raise ValueError("Choose a PDF first")
            for key in (
                "range_start",
                "range_end",
                "start_page",
                "page_bytes_hint",
            ):
                if type(options.get(key)) is not int:
                    raise ValueError(f"{key.replace('_', ' ')} must be a whole number")
            session_id = options.get("session_id")
            if not isinstance(session_id, str) or not session_id:
                raise ValueError("Reader session id is required")
            self._submit(
                event_name,
                lambda: {
                    **load_interactive_chunk(
                        options["path"],
                        options["range_start"],
                        options["range_end"],
                        options["start_page"],
                        options["page_bytes_hint"],
                        database=self.database,
                    ),
                    "session_id": session_id,
                },
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload(event_name, exc)

    @Slot(str)
    def lookupContext(self, options_json: str) -> None:
        try:
            options = json.loads(options_json)
            if not isinstance(options, dict):
                raise ValueError("Invalid context request")
            for key in ("word", "sentence", "source_path"):
                if not isinstance(options.get(key), str):
                    raise ValueError(f"{key.replace('_', ' ')} must be text")
            baseline_meanings = options.get("baseline_meanings", [])
            if not isinstance(baseline_meanings, list) or not all(
                isinstance(meaning, str) for meaning in baseline_meanings
            ):
                raise ValueError("Baseline meanings must be a list of text")
            self._submit(
                "context",
                lambda: lookup_context(
                    options["word"],
                    options["sentence"],
                    options["source_path"],
                    options.get("source_reference", ""),
                    database=self.database,
                    baseline_meanings=baseline_meanings,
                ),
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("context", exc)

    @Slot(str)
    def queueReviewWord(self, options_json: str) -> None:
        try:
            options = json.loads(options_json)
            if not isinstance(options, dict) or not isinstance(options.get("word"), str):
                raise ValueError("Word must be text")
            self._submit(
                "queue",
                lambda: queue_review_word(options["word"], database=self.database),
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("queue", exc)

    @Slot(str)
    def denyReviewWord(self, options_json: str) -> None:
        try:
            options = json.loads(options_json)
            if not isinstance(options, dict) or not isinstance(options.get("word"), str):
                raise ValueError("Word must be text")
            self._submit(
                "deny",
                lambda: deny_review_word(options["word"], database=self.database),
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("deny", exc)

    @Slot(str)
    def exportInteractiveMarkdown(self, options_json: str) -> None:
        try:
            options = json.loads(options_json)
            if not isinstance(options, dict):
                raise ValueError("Invalid export request")
            bands = options.get("bands")
            if not isinstance(bands, list) or not all(
                isinstance(band, str) for band in bands
            ):
                raise ValueError("Export needs CEFR bands")
            if isinstance(options.get("paragraphs"), list):
                self._submit(
                    "interactive-export",
                    lambda: export_interactive_markdown(
                        str(options.get("source_path", "")),
                        str(options.get("label", "Reading Export")),
                        options["paragraphs"],
                        bands,
                        database=self.database,
                    ),
                )
            else:
                source_path = options.get("source_path")
                if not isinstance(source_path, str) or not source_path:
                    raise ValueError("Export needs a document path")
                for key in ("page_from", "page_to"):
                    value = options.get(key)
                    if value is not None and type(value) is not int:
                        raise ValueError(f"{key.replace('_', ' ')} must be a whole number")
                self._submit(
                    "interactive-export",
                    lambda: export_document_markdown(
                        source_path,
                        options.get("page_from"),
                        options.get("page_to"),
                        bands,
                        self.database,
                    ),
                )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("interactive-export", exc)

    @Slot(str, result=str)
    def saveExport(self, markdown_json: str) -> str:
        try:
            payload = json.loads(markdown_json)
            markdown = payload.get("markdown") if isinstance(payload, dict) else None
            if not isinstance(markdown, str):
                raise ValueError("Invalid Markdown export")
            file_path, _ = QFileDialog.getSaveFileName(
                None,
                "Save annotated reading",
                "",
                "Markdown (*.md);;Text (*.txt)",
            )
            if not file_path:
                return ""
            Path(file_path).write_text(markdown, encoding="utf-8")
            return file_path
        except (json.JSONDecodeError, TypeError, ValueError, OSError) as exc:
            self._invalid_payload("export-save", exc)
            return ""

    @Slot(str)
    def completeTriage(self, options_json: str) -> None:
        try:
            options = json.loads(options_json)
            if not isinstance(options, dict):
                raise ValueError("Invalid vocabulary selection")
            selected = options.get("selected_words")
            if not isinstance(selected, list) or not all(
                isinstance(word, str) for word in selected
            ):
                raise ValueError("Selected words must be a list of words")
            if type(options.get("document_id")) is not int:
                raise ValueError("Document id must be an integer")
            for key in ("mark_remaining_known", "generate_glossary", "save_glossary_file"):
                if key in options and not isinstance(options[key], bool):
                    raise ValueError(f"{key.replace('_', ' ')} must be a boolean")
            self._submit(
                "triage",
                lambda: complete_triage(
                    options["document_id"],
                    selected,
                    mark_remaining_known=bool(options.get("mark_remaining_known")),
                    generate_glossary=bool(options.get("generate_glossary", True)),
                    save_glossary_file=bool(options.get("save_glossary_file")),
                    database=self.database,
                ),
            )
        except (KeyError, json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("triage", exc)

    @Slot()
    def loadDueCards(self) -> None:
        self._submit("due", lambda: due_cards(self.database))

    @Slot(str)
    def evaluateRecall(self, recall_json: str) -> None:
        try:
            recall = json.loads(recall_json)
            if not isinstance(recall, dict):
                raise ValueError("Invalid recall response")
            if not isinstance(recall.get("word"), str) or not isinstance(
                recall.get("guess", ""), str
            ):
                raise ValueError("Recall word and answer must be text")
            self._submit(
                "recall",
                lambda: {
                    "feedback": evaluate_recall(
                        recall["word"],
                        recall.get("guess", ""),
                        database=self.database,
                    )
                },
            )
        except (KeyError, json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("recall", exc)

    @Slot(str)
    def submitReview(self, review_json: str) -> None:
        try:
            review = json.loads(review_json)
            if not isinstance(review, dict):
                raise ValueError("Invalid review submission")
            if not isinstance(review.get("word"), str) or type(review.get("rating")) is not int:
                raise ValueError("Review needs a word and a rating from 1 to 4")
            self._submit(
                "review",
                lambda: submit_review(
                    review["word"],
                    review["rating"],
                    database=self.database,
                ),
            )
        except (KeyError, json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("review", exc)

    @Slot()
    def loadStats(self) -> None:
        self._submit("stats", lambda: get_statistics(self.database))

    @Slot()
    def loadAISettings(self) -> None:
        self._submit(
            "ai-settings",
            lambda: effective_ai_settings(self.database),
        )

    @Slot(str)
    def saveAISettings(self, settings_json: str) -> None:
        try:
            settings = validate_ai_settings(json.loads(settings_json))

            def save() -> dict[str, Any]:
                self.database.save_ai_settings(**settings)
                return effective_ai_settings(self.database)

            self._submit("ai-settings-saved", save)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("ai-settings", exc)

    @Slot(str)
    def testAIConnection(self, settings_json: str) -> None:
        try:
            settings = validate_ai_settings(json.loads(settings_json))
            self._submit(
                "ai-test",
                lambda: test_ai_connection(
                    settings["endpoint"],
                    settings["model"],
                ),
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._invalid_payload("ai-test", exc)

    @Slot()
    def setAPIKey(self) -> None:
        key, accepted = QInputDialog.getText(
            self.parent(),
            "Set AI API key",
            "API key (saved in the system keyring):",
            QLineEdit.EchoMode.Password,
        )
        if not accepted:
            return
        try:
            save_api_key(key)
            self.event.emit(
                "ai-key-saved",
                json.dumps(effective_ai_settings(self.database), ensure_ascii=False),
            )
        except (RuntimeError, ValueError) as exc:
            self._invalid_payload("ai-key", exc)

    @Slot()
    def clearAPIKey(self) -> None:
        try:
            clear_api_key()
            self.event.emit(
                "ai-key-cleared",
                json.dumps(effective_ai_settings(self.database), ensure_ascii=False),
            )
        except (RuntimeError, ValueError) as exc:
            self._invalid_payload("ai-key", exc)

    @Slot(result=str)
    def chooseDocument(self) -> str:
        file_path, _ = QFileDialog.getOpenFileName(
            None,
            "Choose a reading document",
            "",
            "Reading documents (*.pdf *.txt *.md);;All files (*)",
        )
        return file_path


class LocalPage(QWebEnginePage):
    def acceptNavigationRequest(
        self, url: QUrl, navigation_type: QWebEnginePage.NavigationType, is_main_frame: bool
    ) -> bool:
        if url.scheme() in {"file", "qrc"}:
            return True
        return False


class MainWindow(QMainWindow):
    def __init__(self, database: Database) -> None:
        super().__init__()
        self.setWindowTitle("English CLI")
        self.setWindowIcon(QIcon(str(_icon_path())))
        self.resize(1120, 780)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.view = QWebEngineView(self)
        self.view.setPage(LocalPage(self.view))
        self.setCentralWidget(self.view)

        self.backend = Backend(database, self)
        self.channel = QWebChannel(self.view.page())
        self.channel.registerObject("backend", self.backend)
        self.view.page().setWebChannel(self.channel)
        self.view.loadFinished.connect(self._handle_page_load)
        frontend = Path(__file__).with_name("web") / "index.html"
        self.view.load(QUrl.fromLocalFile(str(frontend.resolve())))

    def _handle_page_load(self, successful: bool) -> None:
        if not successful:
            QMessageBox.critical(
                self,
                "English CLI",
                "The local app interface could not be loaded.",
            )


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("English CLI")
    app.setWindowIcon(QIcon(str(_icon_path())))
    try:
        database = Database()
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        QMessageBox.critical(
            None,
            "English CLI",
            f"Could not initialize English CLI data:\n{exc}",
        )
        return
    window = MainWindow(database)
    window.show()
    raise SystemExit(app.exec())
