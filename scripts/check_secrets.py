# -*- coding: utf-8 -*-
"""
Скрипт для проверки наличия секретов и хардкоженных credentials в коде.

Использование:
    .venv/bin/python scripts/check_secrets.py [--strict] [--staged]

Аргументы:
    --strict  Выход с кодом ошибки 1 если найдены потенциальные секреты

Возвращает:
    0 - если секретов не найдено (или не в strict режиме)
    1 - если найдены секреты в strict режиме
"""

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple


class StagedBlobReadError(RuntimeError):
    """Git index нельзя безопасно прочитать для staged secret scan."""

# Паттерны для поиска секретов
SECRET_PATTERNS = [
    # Email адреса (кроме примеров и тестовых)
    (r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', 'email', 
     ['example.com', 'example.invalid', 'test.com', ' REPLACE_WITH_', 'dev@dev.com', 'fake@', 'invalid@', 'not-an-email', 'emailemail@email.com',
      '@example.com', '@account.ru', 'in@email.com']),

    # Пароли в явном виде (кроме тестовых)
    (r'["\']password["\']\s*:\s*["\'][^"\']+["\']', 'password', ['wrongpass', '123456', 'wrongpassword', 'wrong', 'test', '***']),
    
    # JWT токены (примеры с fake пропускаем)
    (r'eyJ[a-zA-Z0-9_-]+\.eyJ[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+', 'jwt_token', ['fake', 'test', 'example']),
    
    # API ключи (общие паттерны)
    (r'api[_-]?key\s*=\s*["\'][a-zA-Z0-9_-]{20,}["\']', 'api_key', []),
    (r'["\']api[_-]?key["\']\s*:\s*["\'][^"\']{20,}["\']', 'api_key', ['${']),
    
    # Bearer токены
    (r'Bearer\s+[a-zA-Z0-9_-]{20,}', 'bearer_token', ['fake', 'test', 'example']),
]

# Паттерны для URL серверов (кроме примеров)
SERVER_URL_PATTERN = r'https?://[a-zA-Z0-9.-]+(?:\.[a-zA-Z]{2,})+(?!/localhost|/127\.0\.0\.1|/example\.com|/dev\.example\.internal|/test\.example\.internal|/slider-ai\.ru)[a-zA-Z0-9/_-]*'

# Исключаемые директории
EXCLUDED_DIRS = {
    '.git', '.venv', 'venv', '__pycache__', '.pytest_cache',
    'allure-results', 'allure-report', 'node_modules',
    '.idea', '.vscode', 'wiki',
    'template_json_cache',  # Кэш шаблонов
    'licenses',  # Тексты лицензий шрифтов содержат контактные адреса авторов
}

# Исключаемые файлы
EXCLUDED_FILES = {
    '.env', '.env.example', '.env.local',
    'auth_valid.json', 'auth_invalid.json',  # Эти файлы содержат credentials по назначению
    'check_secrets.py',
    'impact_mapping.json',  # Авто-генерируемый маппинг тестов с тестовыми данными
    'README.md',  # Документация может содержать примеры
    # JSON файлы презентаций содержат email как часть контента
    'create_from_template_1251.json',
    'create_from_template_1765.json',
    'create_from_template_1766.json',
    'create_from_template_1767.json',
    'create_from_template_1768.json',
}

SCANNABLE_SUFFIXES = {'.py', '.json', '.jsonc', '.env', '.md', '.txt', '.yml', '.yaml'}


def is_excluded(path: Path) -> bool:
    """Проверяет, должен ли файл/директория быть исключён из проверки."""
    # Проверяем имя файла
    if path.name in EXCLUDED_FILES:
        return True
    
    # Проверяем родительские директории
    for part in path.parts:
        if part in EXCLUDED_DIRS:
            return True
    
    # Проверяем расширение
    if path.suffix in {'.pyc', '.pyo', '.so', '.dll', '.exe', '.whl'}:
        return True
    
    return False


def check_text(filepath: Path, text: str) -> List[Tuple[int, str, str]]:
    """Проверяет уже прочитанный текст, сохраняя path-based exclusions."""
    findings = []
    is_test_file = 'tests' in filepath.parts

    for line_num, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith('#') or 'nosecrets' in stripped.lower():
            continue

        for pattern, secret_type, exclusions in SECRET_PATTERNS:
            if is_test_file and secret_type == 'password':
                continue
            matches = re.finditer(pattern, line, re.IGNORECASE)
            for match in matches:
                value = match.group()
                if any(exc.lower() in value.lower() for exc in exclusions):
                    continue
                findings.append((line_num, secret_type, value.strip()[:100]))

        if filepath.suffix == '.py':
            url_matches = re.finditer(SERVER_URL_PATTERN, line)
            for match in url_matches:
                value = match.group()
                if any(d in value.lower() for d in ['slider-ai', 'localhost', 'example.com', 'openoffice.org', 'raw.githubusercontent.com']):
                    continue
                findings.append((line_num, 'server_url', value.strip()[:100]))

    return findings


def check_file(filepath: Path) -> List[Tuple[int, str, str]]:
    """
    Проверяет файл на наличие секретов.

    Returns:
        Список кортежей (номер_строки, тип_секрета, найденное_значение)
    """
    try:
        text = filepath.read_text(encoding='utf-8', errors='ignore')
    except (IOError, OSError):
        return []
    return check_text(filepath, text)


def _repository_files(root_dir: Path) -> "set[str] | None":
    """Файлы репозитория: отслеживаемые и неигнорируемые.

    `None` означает, что каталог не является Git-репозиторием: в этом случае
    игнорируемые артефакты отфильтровать нечем и проверяется всё дерево.
    """
    listed = _run_git(
        root_dir,
        "ls-files",
        "-z",
        "--cached",
        "--others",
        "--exclude-standard",
    )
    if listed.returncode != 0:
        return None
    return {os.fsdecode(raw) for raw in listed.stdout.split(b"\0") if raw}


def scan_directory(root_dir: Path) -> List[Tuple[Path, int, str, str]]:
    """
    Сканирует рабочее дерево на наличие секретов.

    Игнорируемые каталоги доказательств (`.reports/`, `reports/` и подобные) не
    являются содержимым репозитория и не проверяются: иначе локальные evidence с
    фиктивными значениями навсегда держат строгий режим красным.

    Returns:
        Список кортежей (файл, номер_строки, тип_секрета, значение)
    """
    all_findings = []
    repository_files = _repository_files(root_dir)

    for filepath in root_dir.rglob('*'):
        if not (filepath.is_file() and filepath.suffix in SCANNABLE_SUFFIXES):
            continue
        if is_excluded(filepath):
            continue
        if repository_files is not None:
            relative = filepath.relative_to(root_dir).as_posix()
            if relative not in repository_files:
                continue
        for line_num, secret_type, value in check_file(filepath):
            all_findings.append((filepath, line_num, secret_type, value))

    return all_findings


def _run_git(root_dir: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", *args],
        cwd=root_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def scan_staged(root_dir: Path) -> List[Tuple[Path, int, str, str]]:
    """Сканирует только содержимое ACMR blobs из текущего Git index."""
    listed = _run_git(
        root_dir,
        "diff",
        "--cached",
        "--name-only",
        "--diff-filter=ACMR",
        "-z",
    )
    if listed.returncode != 0:
        raise StagedBlobReadError("не удалось получить staged path list")

    findings = []
    for raw_path in listed.stdout.split(b"\0"):
        if not raw_path:
            continue
        relative = Path(os.fsdecode(raw_path))
        if relative.suffix not in SCANNABLE_SUFFIXES or is_excluded(relative):
            continue
        blob = _run_git(root_dir, "show", f":{relative.as_posix()}")
        if blob.returncode != 0:
            raise StagedBlobReadError(
                f"не удалось прочитать staged blob: {relative.as_posix()}"
            )
        text = blob.stdout.decode("utf-8", errors="ignore")
        for line_num, secret_type, value in check_text(relative, text):
            findings.append((root_dir / relative, line_num, secret_type, value))
    return findings


def format_findings(findings: List[Tuple[Path, int, str, str]]) -> str:
    """Форматирует результаты проверки для вывода."""
    if not findings:
        return "✅ Секреты не найдены"
    
    output = []
    output.append(f"⚠️  Найдено потенциальных секретов: {len(findings)}\n")
    
    # Группируем по типам
    by_type = {}
    for filepath, line_num, secret_type, value in findings:
        if secret_type not in by_type:
            by_type[secret_type] = []
        by_type[secret_type].append((filepath, line_num, value))
    
    for secret_type, items in by_type.items():
        output.append(f"\n📁 {secret_type.upper()} ({len(items)} находок):")
        for filepath, line_num, value in items[:10]:  # Показываем первые 10
            rel_path = filepath.relative_to(Path(__file__).parent.parent)
            output.append(f"  {rel_path}:{line_num}")
            output.append(f"    {value[:80]}...")
        
        if len(items) > 10:
            output.append(f"  ... и ещё {len(items) - 10}")
    
    return '\n'.join(output)


def main():
    """Основная функция."""
    # Включаем поддержку UTF-8 для Windows консоли
    if sys.platform == 'win32':
        import codecs
        sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')
        sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'strict')
    
    strict_mode = '--strict' in sys.argv
    staged_mode = '--staged' in sys.argv
    
    # Корневая директория проекта
    root_dir = Path(__file__).parent.parent
    
    print(f"🔍 Сканирование проекта: {root_dir}")
    print(f"Режим: {'STRICT' if strict_mode else 'NORMAL'}\n")
    
    # Сканирование
    try:
        findings = scan_staged(root_dir) if staged_mode else scan_directory(root_dir)
    except StagedBlobReadError as error:
        print(f"❌ STAGED SCAN ERROR: {error.__class__.__name__}")
        return 1
    
    # Вывод результатов
    print(format_findings(findings))
    
    # Вывод в зависимости от режима
    if findings:
        print("\n" + "="*60)
        print("РЕКОМЕНДАЦИИ:")
        print("  1. Переместите секреты в .env файл")
        print("  2. Добавьте .env в .gitignore")
        print("  3. Используйте os.getenv() для доступа к секретам")
        print("  4. Используйте .env.example для документации переменных")
        print("="*60)
        
        if strict_mode:
            print("\n❌ STRICT MODE: Обнаружены секреты в коде!")
            return 1
        else:
            print("\n⚠️  WARNING: Обнаружены потенциальные секреты (не strict режим)")
            return 0
    else:
        print("\n✅ Все чисто! Секреты не найдены.")
        return 0


if __name__ == '__main__':
    sys.exit(main())
