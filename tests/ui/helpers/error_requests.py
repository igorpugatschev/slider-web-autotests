"""Чистая обработка наблюдений за запросами; не выполняет запросов к продукту."""


def _record_stale_library_tree_request(url: str, ledger: list[str]) -> None:
    if "/api/v2/library/tree" in url:
        ledger.append(url)
