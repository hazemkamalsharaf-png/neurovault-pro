# NeuroVault Pro

**A local, offline knowledge vault for code snippets and notes — summarised,
tagged and searchable, with a clipboard history and a RAG chat over your own
library.**

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![CustomTkinter](https://img.shields.io/badge/UI-CustomTkinter%206-1f6feb)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6?logo=windows)

Everything runs on your machine. The only network call is to the local
OpenAI-compatible endpoint (LM Studio, llama.cpp, Ollama) you point it at —
no cloud, no telemetry, no account.

![Dashboard](screenshots/01-dashboard.png)

## Features

**Capture**
- Save a snippet with title, language and content in one screen.
- Import `.pdf`, `.docx` (tables included), text and code files (`.py`, `.cs`,
  `.pine`, `.js`, `.sql` …); the text is stored as a snippet named after the file.
- Saving, importing or promoting a clip triggers two background AI jobs: a one-paragraph summary and up to
  five tags. Both are written back to the database when they arrive.

**The vault**
- Searchable list (title, summary and content), newest first.
- Detail panel: summary, tags, full content, edit, re-analyse, delete.
- Rows ellipsize to whatever width the window has — no clipped titles.

**Clips (clipboard history)**
- Watches the Windows clipboard through the Win32 API — polling only, no
  global keyboard hook, and the sequence number means it reads only when
  something actually changed.
- Every entry is searchable; pin the keepers, copy them back, delete them, or
  promote one to a snippet with one click.
- **Off by default.** The history is stored unencrypted in the local database, so
  turning it on is your choice. Content that password managers mark as private is
  skipped; a password copied from anywhere else is not.
- Consecutive duplicates are dropped, oversized payloads are ignored, and the
  history prunes itself to the newest 1,000 unpinned clips.
- Capture can be paused from the page; the choice is saved.

**AI chat (RAG)**
- Ask a question in English or Arabic; the five most relevant snippets (rare words
  and title or tag hits weigh more) are passed to the model, each cut to the part
  that matches.
- Conversation history is persisted locally and trims itself to the configured
  limit.
- The status badge polls the endpoint off the UI thread, so the window never
  freezes when the model is offline.

**Settings**
- Back up the database or export every snippet as JSON.
- Endpoint, model name (optional; needed names are detected for Ollama), temperature, max tokens, timeout and chat-history limit.
- Test Connection and Save Settings run without blocking the interface.
- Shows the exact database and settings paths, with a button to open the
  folder.

## Screenshots

| Vault | Clips |
|---|---|
| ![Vault](screenshots/02-vault.png) | ![Clips](screenshots/03-clips.png) |

| Chat | Settings |
|---|---|
| ![Chat](screenshots/04-chat.png) | ![Settings](screenshots/05-settings.png) |

## Requirements

- Windows 10/11
- Python 3.10+
- [LM Studio](https://lmstudio.ai/) (or any OpenAI-compatible server) with a
  model loaded on `http://127.0.0.1:1234/v1`

## Run

```bat
pip install -r requirements.txt
python main.py
```

Options:

| Flag | Meaning |
|---|---|
| `--debug` | verbose logging |
| `--data-dir PATH` | keep the database and settings in `PATH` |
| `--reset-settings` | delete `settings.json` and exit |

## Where the data lives

| Build | Location |
|---|---|
| From source | `data/` inside the project |
| Frozen `.exe` | `%LOCALAPPDATA%\NeuroVault\` |
| Override | `NEUROVAULT_DATA_DIR` environment variable |

The frozen path matters: PyInstaller's temporary extraction directory is wiped
between launches, so writing the database there would silently lose it.

## Architecture

```text
NeuroVault/
├── main.py                     entry point, logging, crash dialog
├── neurovault/
│   ├── paths.py                source vs frozen data locations
│   ├── settings.py             dataclass + JSON persistence + clamping
│   ├── db.py                   SQLite: snippets, tags, chat history, search
│   ├── llm.py                  OpenAI-compatible HTTP client + LlmError
│   ├── analysis.py             summary + tags jobs shared by every page
│   ├── languages.py            snippet languages and importable extensions
│   ├── worker.py               background queue/thread, prompt templates
│   ├── clipboard.py            Win32 clipboard reader + watcher thread
│   ├── theme.py                colours, fonts, window metrics
│   ├── widgets.py              UiDispatcher, badges, cards, snippet rows
│   └── ui/
│       ├── app.py              window shell + sidebar navigation
│       ├── dashboard.py        editor + AI analysis
│       ├── vault.py            list, details, import, delete
│       ├── clips.py            clipboard history, pin/copy/promote
│       ├── chat.py             RAG chat, context builder, status poll
│       └── settings_page.py    connection and generation settings
├── tests/                      73 unittest cases (no network required)
└── tools/
    ├── capture_screenshots.py  regenerate screenshots from demo data
    └── ui_audit.py             clip/overflow audit at two window sizes
```

### Threading model

Tkinter is single-threaded. All model calls happen on one background worker
thread; results come back through a callback that pushes into a
`queue.Queue`, and `UiDispatcher` drains that queue from an `after()` tick on
the UI thread. Nothing touches a widget from a worker thread.

The clipboard watcher follows the same rule: it polls the Win32 clipboard on
its own thread, but only ever hands the text to the dispatcher — Tk's own
`clipboard_get` is never called off the main thread.

SQLite writes share a lock, and every connection is closed explicitly —
`with sqlite3.connect(...)` commits but does **not** close, which leaks file
handles on Windows.

## Tests

```bat
python -m unittest discover -s tests
```

Covers the database (ordering, search semantics, tags, cascade deletes, chat
history, clipboard dedupe/pruning), settings (clamping, broken JSON,
round-trip), the worker (prompt building, tag parsing, error mapping), the
clipboard watcher (fake reader, repeats, oversized payloads, shutdown) and a
headless GUI smoke test that builds the window, visits all five pages, selects
a snippet, imports text and promotes a clip into the vault.

## Build a stand-alone executable

```bat
build.bat
```

Produces `dist\NeuroVault.exe` (one file, no console). The build script keeps
`data/` and `assets/` next to the sources and writes user data to
`%LOCALAPPDATA%\NeuroVault\`.

## License

MIT — see [LICENSE](LICENSE).
