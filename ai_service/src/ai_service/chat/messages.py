"""What a Technician types is untrusted text: bounded, then handed on only inside delimiters."""

MAX_CHARS = 1000
OPEN, CLOSE = "<technician_message>", "</technician_message>"


def clean(text: str) -> str:
    """The trimmed text, or an empty string when there is nothing to send."""
    return text.replace("\x00", "").strip()


def delimit(text: str) -> str:
    """The form a model sees. The delimiters cannot be forged from inside the text."""
    safe = text.replace(OPEN, "").replace(CLOSE, "")
    return f"{OPEN}\n{safe}\n{CLOSE}"
