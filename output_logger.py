from datetime import datetime
import os
from pathlib import Path
import sys


LOG_DIR = Path(os.getenv("OUTPUT_LOG_DIR", "logs"))
LATEST_OUTPUT_FILE = Path(os.getenv("LATEST_OUTPUT_FILE", "latest_output.txt"))


def record_output(label: str, text: str) -> Path:
    timestamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"scan_{timestamp}.txt"
    content = f"[{label}]\n{text.rstrip()}\n"
    log_path.write_text(content, encoding="utf-8")
    LATEST_OUTPUT_FILE.write_text(content, encoding="utf-8")
    try:
        print(content, end="")
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "utf-8"
        printable = content.encode(encoding, errors="backslashreplace").decode(encoding)
        print(printable, end="")
    return log_path
