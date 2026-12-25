"""Snippet languages and the file extensions that map to them."""

from __future__ import annotations

LANGUAGES = [
    "python", "csharp", "pinescript", "javascript", "typescript", "html", "css",
    "sql", "bash", "powershell", "java", "cpp", "go", "rust", "php", "json",
    "yaml", "xml", "markdown", "plaintext",
]

TEXT_EXTENSIONS = {
    ".txt": "plaintext", ".log": "plaintext", ".ini": "plaintext", ".csv": "plaintext",
    ".toml": "plaintext", ".md": "markdown", ".py": "python", ".pyw": "python",
    ".cs": "csharp", ".pine": "pinescript", ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".html": "html", ".htm": "html",
    ".css": "css", ".sql": "sql", ".sh": "bash", ".bat": "plaintext",
    ".ps1": "powershell", ".java": "java", ".c": "cpp", ".h": "cpp", ".cpp": "cpp",
    ".hpp": "cpp", ".go": "go", ".rs": "rust", ".php": "php", ".json": "json",
    ".yaml": "yaml", ".yml": "yaml", ".xml": "xml",
}


def language_for(suffix: str) -> str:
    """Language of an imported file; documents such as PDF count as plain text."""
    return TEXT_EXTENSIONS.get(suffix.lower(), "plaintext")
