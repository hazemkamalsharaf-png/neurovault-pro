# NeuroVault Pro

**A local, offline knowledge vault for code snippets and notes — summarised,
tagged and searchable, with a RAG chat over your own library.**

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
- Import `.txt`, `.md`, `.pdf` and `.docx` files; the text is extracted and
  stored as a snippet named after the file.
- Saving triggers two background AI jobs: a one-paragraph summary and up to
  five tags. Both are written back to the database when they arrive.

**The vault**
- Searchable list (title, summary and content), newest first.
- Detail panel: summary, tags, full content, delete.
- Rows ellipsize to whatever width the window has — no clipped titles.

**AI chat (RAG)**
- Ask a question; meaningful keywords are extracted, matching snippets are
  pulled from the database and injected as context before the model answers.
- Conversation history is persisted locally and trims itself to the configured
  limit.
- The status badge polls the endpoint off the UI thread, so the window never
  freezes when the model is offline.

**Settings**
- Endpoint, temperature, max tokens, timeout and chat-history limit.
- Test Connection and Save Settings run without blocking the interface.
- Shows the exact database and settings paths, with a button to open the
  folder.

## Screenshots

| Vault | Chat |
|---|---|
| ![Vault](screenshots/02-vault.png) | ![Chat](screenshots/03-chat.png) |

| Settings | Dashboard |
|---|---|
| ![Settings](screenshots/04-settings.png) | ![Dashboard](screenshots/01-dashboard.png) |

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
│   ├── worker.py               background queue/thread, prompt templates
│   ├── theme.py                colours, fonts, window metrics
│   ├── widgets.py              UiDispatcher, badges, cards, snippet rows
│   └── ui/
│       ├── app.py              window shell + sidebar navigation
│       ├── dashboard.py        editor + AI analysis
│       ├── vault.py            list, details, import, delete
│       ├── chat.py             RAG chat, context builder, status poll
│       └── settings_page.py    connection and generation settings
├── tests/                      34 unittest cases (no network required)
└── tools/
    ├── capture_screenshots.py  regenerate screenshots from demo data
    └── ui_audit.py             clip/overflow audit at two window sizes
```

### Threading model

Tkinter is single-threaded. All model calls happen on one background worker
thread; results come back through a callback that pushes into a
`queue.Queue`, and `UiDispatcher` drains that queue from an `after()` tick on
the UI thread. Nothing touches a widget from a worker thread.

SQLite writes share a lock, and every connection is closed explicitly —
`with sqlite3.connect(...)` commits but does **not** close, which leaks file
handles on Windows.

## Tests

```bat
python -m unittest discover -s tests
```

Covers the database (ordering, search semantics, tags, cascade deletes, chat
history), settings (clamping, broken JSON, round-trip), the worker (prompt
building, tag parsing, error mapping) and a headless GUI smoke test that
builds the window, visits all four pages, selects a snippet and imports text.

## Build a stand-alone executable

```bat
build.bat
```

Produces `dist\NeuroVault.exe` (one file, no console). The build script keeps
`data/` and `assets/` next to the sources and writes user data to
`%LOCALAPPDATA%\NeuroVault\`.

## License

MIT — see [LICENSE](LICENSE).
