# utils/payload_loader.py
from typing import List
from config.settings import DATA_DIR


def load_payloads(file_name: str) -> List[str]:
    """Загружает пейлоады из файла, игнорируя комментарии (строки с #) и пустые строки."""
    with open(DATA_DIR / file_name, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip() and not line.strip().startswith('#')]
