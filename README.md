# English Learning CLI Ecosystem

This repository contains the terminal workflow and a cross-platform Python package with an optional PySide6 desktop app.

The two supported workflow layers are deliberately non-destructive:

- Terminal: console scripts, the interactive launcher, and `python -m` entrypoints.
- Desktop: a PySide6 + Qt WebEngine interface backed by the same Python services and SQLite database.
- Existing JSON/TXT caches are imported once and left intact as a non-destructive migration source.

**The core product is the frictionless learning loop, not the individual scripts.** Fast,
one-word commands, keyboard/mouse chapter triage, cached lookups, and spaced recall must
feel more natural than manually editing files or starting a larger application.

## 1. Core Essence and Learning Philosophy

- **English-only immersion:** Glossaries and definitions stay in English by default. Do not translate generated glossaries into Spanish. Learners prefer deducing meaning from definitions, context sentences, or external image lookup.
- **Zero-waste AI routing:** Extract candidates locally first, let the learner select unknown words, and only then call the LLM for the selected subset. Do not generate glossaries for every extracted word upfront.
- **Compound-vocabulary filtering:** `known_words.txt` is a growing personal filter. It may be seeded with CEFR A1-B1 or high-frequency lists and expanded during chapter triage so later chapters surface B2/C1/C2 and domain vocabulary.
- **Non-destructive evolution:** Preserve legacy scripts and import existing cache files without rewriting them; SQLite is the shared live store.

## 2. Installation

Use a virtual environment on externally managed Python installations:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[pdf,test]'
```

Install and launch the desktop app:

```bash
.venv/bin/python -m pip install -e '.[desktop,pdf]'
.venv/bin/english_cli_gui
```

The desktop app has Home, Read & collect, Dictionary, Review, Statistics, and AI
settings views.
Its HTML/CSS/JavaScript frontend communicates with Python through Qt WebChannel.
The Read & collect view also provides an interactive document reader: known words
and mastered SM-2 cards remain plain, unknown words receive a deterministic CEFR
band highlight, hovering shows WordNet 3.0 meanings from the bundled local corpus,
and clicking asks FreeLLMAPI for the passage-specific sense. Context queries are
stored under `contexts[context_hash]` in the shared dictionary record and can be
exported as a paragraph-by-paragraph Markdown artifact with source provenance.
PDF reading opens with the first selected page, then prefetches page-aligned chunks
targeting 64 KiB of extracted text and at most 10 pages (an individual oversized
page stays intact). The WebView keeps a byte-weighted LRU cache targeting 1 MiB for
nearby chunks while retaining the active chunk; previous/next navigation follows
the original PDF page numbers.
The reader keeps `j` / `k` or arrow navigation, `Space`, `a`, `Enter`, `q` / `Esc`,
and Page Up / Page Down. Review keeps the `1`-`4` ratings. The `desktop` extra
installs PySide6, including Qt WebEngine and WebChannel, plus `keyring` for secure
API-key storage.

AI settings let you configure the current FreeLLMAPI-compatible endpoint and model
without editing code. The API key is requested in a native password dialog and
stored in the operating system keyring; it is not saved in SQLite or sent to the
HTML frontend. On Linux, an unlocked Secret Service keyring must be available.
`FLA_KEY`, `FLA_URL` / `ENGLISH_CLI_ROUTER_URL`, and `FLA_MODEL` from the process
environment or `.env` take precedence over values saved in the app. Remove those
overrides to manage the corresponding values in AI settings. The connection test
sends a small prompt to the configured endpoint.

To build a one-folder desktop bundle for the current operating system:

```bash
.venv/bin/python -m pip install -e '.[desktop,pdf,package]'
.venv/bin/pyinstaller --noconfirm --clean english_cli.spec
```

The bundle is written to `dist/EnglishCLI/`. Build separately on each target OS;
Qt WebEngine bundles platform-specific libraries and is not a cross-OS build.

Install the PDF extra in one of these forms:

```bash
.venv/bin/python -m pip install -e '.[pdf]'        # pypdf
.venv/bin/python -m pip install -e '.[pdf-plumber]' # pdfplumber
```

The standard console entrypoints are:

```bash
english_cli
dict "serendipity" -e
review
review --stats
reader document.pdf
english_cli_gui
```

The bundled WordNet 3.0 corpus is distributed under the Princeton University license
in `src/english_cli/data/WORDNET_LICENSE.txt`.

Python module entrypoints are also available:

```bash
python -m english_cli
python -m english_cli dict "serendipity" -e
python -m english_cli review --stats
python -m english_cli reader document.pdf
```

The legacy scripts remain directly usable:

```bash
python3 scripts/dict.py "serendipity" -e
python3 scripts/review.py --stats
python3 scripts/reader.py document.pdf
```

## Shortcut-First Daily Workflow

The shortest useful sequence is:

```text
reader <document> -> dict <word> -e -> review
```

Every stage should optimize for speed and recall:

1. `reader` extracts candidates without network access.
2. The learner selects unknown words in a low-friction curses checklist.
3. `dict` caches each selected word for immediate and offline lookup.
4. `review` asks the learner to recall meanings before revealing definitions.
5. The local SM-2 engine schedules the next review; AI never owns scheduling.

## Interactive Terminal Launcher

Run:

```bash
english_cli
```

This launches an in-terminal English learning interface. It owns the terminal until
you type `exit`, `quit`, or `q`, and all learning shortcuts work without creating
Fish functions, shell aliases, or profile scripts.

The launcher dispatches commands to the existing scripts as foreground subprocesses.
This keeps dictionary definitions, examples, review prompts, and reader output visible
inside the session instead of running hidden in-process code.

Start the launcher after installing the package:

```bash
.venv/bin/python -m pip install -e .
english_cli
```

Inside the launcher:

```text
english-cli> help
english-cli> d serendipity
english-cli> de ubiquitous
english-cli> dr
english-cli> reader chapter.pdf --save
english-cli> stats
english-cli> exit
```

Built-in shortcuts:

| Shortcut | Action |
| --- | --- |
| `d <word>` | Fast dictionary lookup |
| `de <word>` | Lookup plus English examples |
| `dm <word>` | Speak meanings |
| `ds <word>` | Speak word |
| `dr` | Start due-card review |
| `start` / `today` | Start due-card review |
| `stats` | Show SRS statistics |
| `read <file>` | Start reader workflow |
| `dict <word>` | Full dictionary command |
| `review` | Start due-card review |
| `reader <file>` | Start reader workflow |
| `help` / `?` | Show launcher commands |
| `clear` / `cls` | Clear the terminal |
| `exit` / `quit` / `q` | Leave the launcher |

Examples:

```text
english-cli> d hello
english-cli> de ubiquitous
english-cli> dm resilient
english-cli> start
english-cli> stats
english-cli> read chapter.pdf -f 10 -l 25 --save
english-cli> exit
```

Direct one-shot commands remain available, so the launcher is optional:

```bash
english_cli dict ubiquitous -e
english_cli review --stats
english_cli reader chapter.pdf --save
```

### Chapter Triage

Example:

```fish
reader examples/the-quiet-library.md --save
```

This workflow:

- extracts the Markdown story and ordinary text;
- applies local frequency and vocabulary filters;
- opens the checkbox selector;
- sends only selected words to the AI;
- saves an English-only glossary;
- queues selected words with `dict <word> -e`;
- offers to mark unselected words as known.

### Fast Lookup

Examples:

```fish
dict ubiquitous -e
dict ubiquitous -m
dict ubiquitous -s
dict ubiquitous -e -m -s
```

Keep the lookup vocabulary short:

- `dict <word>`: instant cached or network lookup;
- `dict <word> -e`: include concise AI-generated English examples;
- `dict <word> -m`: speak meanings;
- `dict <word> -s`: speak the word.

Cached entries must win over the network. Repeat lookup of a cached word must be
offline and immediate.

### Recall and Review

Examples:

```fish
review
review --stats
```

The default review is a recall loop:

1. Show the card and wait for the learner to type or say the meaning.
2. Grade the attempt through local self-evaluation and optional AI coaching.
3. Reveal the dictionary definitions and saved examples.
4. Ask the learner to choose `1-4`:
   - `1`: Again / forgot
   - `2`: Hard / remembered with effort
   - `3`: Good / remembered easily
   - `4`: Easy / knew it too quickly
5. Update `srs_cache.json` using deterministic SM-2 math.

AI may clarify, encourage, and identify missing nuances. It must not silently grade
the learner as a replacement for recall, choose the SM-2 interval, or mark a card
mastered.

## AI as Tutor, Not as the Learning Controller

FreeLLMAPI is an optional coaching layer. The local CLI remains fully usable without
an API key.

Permitted AI tasks:

- generate English-only dictionary examples;
- generate concise English-only glossary entries for selected words;
- compare a learner's recalled meaning with reference definitions;
- provide short guidance for partial, incorrect, or overly broad recall;
- suggest context or nuance the learner can verify through the saved definition.

Not permitted:

- generating candidate glossaries before the learner selects words;
- choosing spaced-repetition intervals;
- bypassing active recall;
- translating English definitions into Spanish;
- inventing scheduling or learning state;
- causing a provider `503`, timeout, or malformed response to stop the CLI.

## Shortcut UX Contract

The short-command interface is a required product surface:

- Prefer `dict`, `review`, and `reader` over verbose subcommands.
- Preserve Fish/Linux aliases as optional wrappers, never as a dependency.
- Provide console scripts and `python -m english_cli` equivalents.
- Keep important actions one key away in `reader`:
  - `j` / `k`: move;
  - `Space`: select;
  - `a`: toggle all;
  - `Enter`: confirm;
  - `q` / `Esc`: cancel;
  - mouse click: toggle;
  - Page Up / Page Down: move by screen.
- Make repeated vocabulary lookup feel instant through cache-first behavior.
- Do not introduce prompts that interrupt the lookup-to-review loop unnecessarily.

## 3. Environment and Secrets

Copy `.env.example` to `.env` for local configuration:

```bash
cp .env.example .env
```

Supported variables:

| Variable | Purpose |
| --- | --- |
| `FLA_KEY` | Authentication key for the FreeLLMAPI router. Never commit this value. |
| `FLA_URL` | Preferred chat-completions endpoint; defaults to `http://localhost:3001/v1/chat/completions`. |
| `ENGLISH_CLI_DATA_DIR` | Preferred personal data directory override. |
| `XDG_CACHE_HOME` | Cache base directory; English CLI adds `dict/` beneath it. |
| `ENGLISH_CLI_ROUTER_URL` | Backward-compatible router override. |
| `ENGLISH_CLI_HOME` | Backward-compatible data-directory override. |

Configuration precedence is:

- Environment variables are read first.
- `.env` is loaded locally without overriding variables already set in the environment.
- Secrets remain outside the code repository.

Default locations are:

- Cache: `~/.cache/dict/`
- SQLite database: `~/.local/share/english-cli/english-cli.sqlite3`
- SQLite data directory override: `$XDG_DATA_HOME/english-cli/`
- Portable data directory override: `$ENGLISH_CLI_DATA_DIR/` (or `$ENGLISH_CLI_HOME/`)
- Data cache override: `$XDG_CACHE_HOME/dict/`

On first startup, English CLI imports `dict_cache.json`, `srs_cache.json`,
`known_words.txt`, and Markdown glossaries from the cache directory into SQLite.
The source files are not changed or removed. Import errors are shown and can be
corrected before retrying. The CLI and desktop app then use the same SQLite data.
Cache and personal data must not contain API keys.

## 4. Module Contracts

### `llm_helper.py`

Export:

```python
ask_llm(prompt, system=..., model="auto:fast", timeout=15, max_tokens=250)
```

Contract:

- Send an HTTP POST to the local FreeLLMAPI router.
- Read `FLA_KEY` only from the environment or local `.env`.
- Never hardcode credentials or router endpoints containing secrets.
- Return `None` or an empty result for upstream `503` responses, provider errors, and network timeouts.
- Never let transient provider failure crash the CLI.
- The caller controls the token budget. Use roughly `700-1200` for glossaries and `250` for short lookups.

### `dict.py`

- Supports direct lookup and `dict <word> -e`.
- Normalizes lookup keys to lowercase and stores entries in SQLite.
- Serves cached entries immediately when offline.
- The terminal reader may invoke it as a subprocess for each selected word:

```bash
python3 scripts/dict.py <word> -e
```

### `review.py`

- Uses SM-2 scheduling with repetition count, ease factor, interval, next due date, and optional last-reviewed date.
- Default mode runs an active-recall session with AI feedback, word reveal, definitions, examples, and a 1-4 self-rating.
- `--stats` prints SRS statistics without starting a review session.
- Reads entries from SQLite, so words queued by either interface become reviewable.

### `reader.py`

Inputs:

- `.pdf`
- `.txt`
- `.md`
- PDF page ranges through `-f` / `--from-page` and `-l` / `--to-page`
- Optional `-n` / `--limit`
- `--no-ai`
- `--save`

The PDF adapter tries `pdftotext` first and falls back to `pypdf` or `pdfplumber`.

## 5. Reader Candidate Rules

1. Extract text and compute candidates locally before doing any LLM work.
2. Normalize tokens to lowercase for counting.
3. Track capitalization from the original tokens.
4. Exclude `STOPWORDS`.
5. Exclude words already in `dict_cache.json`.
6. Exclude words already in `known_words.txt`.
7. Exclude proper nouns: words whose original token is capitalized in more than 80 percent of occurrences.
8. Use all candidates by default (`limit=None`). Apply `-n` / `--limit` after frequency sorting.

## 6. Reader Reversed Workflow

The reader uses a reversed, zero-waste workflow:

1. Extract text and compute candidates immediately and offline.
2. Open a scrollable `curses` checkbox selector.
3. Keep keyboard navigation first-class:
   - `j` / `k` or `Arrow Up` / `Arrow Down`: move
   - `Space`: toggle
   - `PgUp` / `PgDn`: move by page
   - `a`: toggle all
   - `Enter`: confirm
   - `q` or `Esc`: cancel
4. Support mouse clicks and mouse scrolling where the terminal offers them.
5. Generate an English-only glossary for selected words only, unless `--no-ai` is set.
6. Chunk selected words, normally at up to 30 words per chunk.
7. Prompt the LLM for concise English-only definitions.
8. Optionally save Markdown to `<data_dir>/glossaries/` with `--save`.
9. Invoke `dict.py <word> -e` for each selected word.
10. Offer to add every unselected remaining candidate to `known_words.txt`.

The `curses` UI is primarily POSIX. On Windows, run reader inside WSL2 or use Windows Terminal connected to WSL. The keyboard-only path must remain functional even in terminals with partial mouse support.

## 7. SQLite and Legacy Data Schemas

SQLite is the active store. These legacy files remain supported as a one-time import
format; importing never deletes or rewrites them. The database is located under the
application data directory and can be backed up as a single file while English CLI is
closed.

The database schema is initialized by the application and contains:

- `words`, `definitions`, and `examples` for the dictionary;
- `srs_state` for the current SM-2 schedule;
- `review_log` for rating history (typed recall answers are not stored);
- `known_words` for the local vocabulary filter;
- `documents`, `document_words`, and `glossaries` for reader triage.

The app uses SQLite foreign keys and transactions. The CLI and desktop front end share
the same database; JSON/TXT files below describe supported legacy import formats, not
the live store.

### `known_words.txt`

- UTF-8 text.
- One lowercase word per line.
- Deduplicate entries.
- Fast set membership is preferred.
- Example:

```text
amber
resilient
serendipity
```

### `dict_cache.json`

Object keyed by normalized lowercase word:

```json
{
  "amber": {
    "word": "amber",
    "definitions": [
      {
        "pos": "n",
        "definition": "a hard yellowish-brown substance"
      }
    ],
    "examples": "- Sentence one\n- Sentence two",
    "metadata": {}
  }
}
```

The importer accepts entries without `metadata`. The active database stores word,
definition, example, SRS, known-word, document, glossary, and review-history records
in related tables.

### `srs_cache.json`

Object keyed by normalized lowercase word:

```json
{
  "amber": {
    "repetitions": 2,
    "ease_factor": 2.5,
    "interval": 6,
    "due_date": "2026-12-28",
    "last_reviewed": "2026-12-22"
  }
}
```

Legacy fields remain compatible:

- `reps` corresponds to `repetitions`
- `ease` corresponds to `ease_factor`
- `next_review` corresponds to `due_date`

Review history updates are mergeable rather than destructive.

### `glossaries/*.md`

- One Markdown file per source document and optional page range.
- Filename is sanitized from the source label.
- File format:

```markdown
# Glossary: document.pdf (pages 10-20)

- **amber**: brief English definition
- **resilient**: brief English definition
```

Generated definitions and examples must remain English-only.

## 8. Multi-Machine Sync and Security

Keep code and personal data in separate repositories:

- Code repository: scripts, package, tests, `.env.example`, `.gitignore`, and documentation.
- Private data backup: the SQLite database.

Synchronization rules:

- Do not sync the active SQLite file while the app is running or overwrite a newer copy blindly.
- For multi-device use, export and reconcile records by normalized word, then import them;
  a future sync feature should merge records rather than copy a live database file.
- Never sync `.env`, API keys, virtual environments, build output, or OS artifacts.
- Keep personal data in a private repository or encrypted storage.

Gitignore at minimum:

```gitignore
__pycache__/
*.py[cod]
.env
.venv/
venv/
*.egg-info/
.pytest_cache/
dist/
build/
.DS_Store
Thumbs.db
```

## 9. Cross-Platform Generalization

- Do not require Fish aliases or `funcsave`.
- Provide standard Python console scripts through `[project.scripts]`.
- Provide `python -m english_cli` subcommands.
- Resolve paths with `pathlib.Path`.
- Never hardcode `/home/<user>/` paths.
- Support Linux, macOS, WSL2, and Windows terminals that run the project through WSL.
- Treat external binaries as optional adapters:
  - PDF: `pdftotext`, then `pypdf`, then `pdfplumber`
  - Audio: platform-specific or optional player binaries
  - Clipboard: optional platform adapter
- Keep the core lookup, filtering, and cache behavior usable offline.

## 10. Troubleshooting

### `english_cli: command not found`

Install the package into the active virtual environment:

```bash
.venv/bin/python -m pip install -e .
```

Then run either:

```bash
.venv/bin/english_cli
```

or, after the virtual environment is activated:

```bash
english_cli
```

No Fish alias or `funcsave` entry is required.

### `dict`, `review`, or `reader` points to an old path

The portable entrypoints use files inside the repository package. Reinstall the editable
package to refresh them:

```bash
.venv/bin/python -m pip install -e .
hash -r
```

You can also bypass shell wrapper state by running the launcher directly:

```bash
.venv/bin/english_cli
```

### The interactive review prompts appear out of sequence

Run `review` or `start` inside `english_cli` and respond at the terminal prompt. Review
input is intentionally interactive; piped or non-interactive input may produce an
`EOFError` or a cancelled card session.

## 11. Testing

The package uses pytest:

```bash
python3 -m pip install -e '.[test]'
python3 -m pytest -q
```

Required coverage areas:

- SM-2 repetition, ease-factor, interval, and due-date math
- Proper-noun and STOPWORD filtering
- Lowercase normalization
- Cache set-union merging
- JSON cache reconciliation
- Legacy and canonical SRS field compatibility
- Glossary chunk boundaries
- PDF fallback behavior
- Graceful LLM `503`, timeout, malformed-response, and missing-key behavior

## 12. Deferred Enhancements

Optional backlog items:

- Add shell completion for launcher and console-script commands.
- Add richer Fish, Bash, Zsh, and PowerShell wrapper scripts while keeping them optional.
- Add a shell completion menu for recent and cached words.
- Save the exact source sentence and source label alongside each queued word.
- Open the cached card directly from `reader` without a second lookup.
- Add lightweight stemming or lemmatization so plurals and conjugations do not duplicate known lemmas.
- Add cloze/fill-in-the-blank mode to `review.py`.
- Build cloze prompts from saved examples and source sentences.
- Promote cards to `known_words.txt` after a 30+ day interval or a different configurable mastery threshold.
- Add clipboard input mode with `--clip` for short articles and selected terminal text.
- Add optional desktop notifications or a terminal due-card summary.
- Add a single private-data sync command with set unions and merge-safe record reconciliation.
