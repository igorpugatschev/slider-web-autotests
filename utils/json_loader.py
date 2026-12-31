# utils/json_loader.py
import json
from pathlib import Path
from typing import Any

def load_json(filepath: Path) -> Any:
    """Универсальная функция для загрузки любого JSON-файла."""
    with open(filepath, encoding="utf-8") as f:
        return json.load(f)