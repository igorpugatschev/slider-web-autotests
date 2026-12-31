"""Bounded read-only runtime intelligence поверх Playwright CDP session.

Playwright остаётся action layer. Helper принимает уже созданную
Chromium CDP-сессию и предоставляет только заранее ограниченные операции
чтения.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Mapping
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit


DEFAULT_MAX_BODY_BYTES = 65_536
DEFAULT_MAX_STRUCTURAL_BODY_BYTES = 1_048_576
LIBRARY_TREE_PATH = "/api/v3/library/tree"
REDACTED = "[REDACTED]"
_SENSITIVE_KEY_PARTS = ("token", "password", "cookie", "authorization")
_FORBIDDEN_PATH_MARKERS = ("auth", "login", "password", "token")
_ATTRIBUTE_NAME_RE = re.compile(r"^[A-Za-z_:][A-Za-z0-9_.:-]{0,127}$")
_LIBRARY_PLACEHOLDER_NAMES = frozenset(
    {"1_bit.png", "default_icon.svg", "exclude_from_library"}
)


@dataclass(frozen=True, slots=True)
class RuntimeScript:
    script_id: str
    url: str
    source_map_url: str | None


@dataclass(frozen=True, slots=True)
class SelectorState:
    selector: str
    exists: bool
    tag_name: str | None
    text: str | None
    attributes: dict[str, str | None]


@dataclass(frozen=True, slots=True)
class CoverageRange:
    start_offset: int
    end_offset: int
    count: int


@dataclass(frozen=True, slots=True)
class CoverageScriptSummary:
    url: str
    ranges: tuple[CoverageRange, ...]


@dataclass(frozen=True, slots=True)
class CoverageSummary:
    scripts: tuple[CoverageScriptSummary, ...]
    total_ranges: int
    covered_ranges: int


@dataclass(frozen=True, slots=True)
class LibraryTreeImageIdentity:
    file_id: str
    name: str
    source: str
    link: str
    folder_segments: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class LibraryTreeSummary:
    path: str
    status: int
    mime_type: str
    encoded_data_length: int
    folder_count: int
    file_count: int
    tree_digest: str
    selected_identity: LibraryTreeImageIdentity

    def __repr__(self) -> str:
        return (
            "<library-tree-summary "
            f"path={self.path!r} status={self.status} "
            f"folders={self.folder_count} files={self.file_count} "
            f"digest={self.tree_digest[:12]}>"
        )


@dataclass(slots=True)
class _ResponseMetadata:
    request_id: str
    path: str
    mime_type: str
    status: int | None = None
    encoded_data_length: int | None = None
    finished: bool = False


def _safe_http_url(value: object, *, base_url: str | None = None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if base_url:
        raw = urljoin(base_url, raw)
    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return ""
        host = parsed.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = host
        if parsed.port is not None:
            netloc = f"{netloc}:{parsed.port}"
        return urlunsplit((parsed.scheme.lower(), netloc, parsed.path, "", ""))
    except ValueError:
        return ""


def _origin(value: object) -> str:
    safe = _safe_http_url(value)
    if not safe:
        return ""
    parsed = urlsplit(safe)
    return f"{parsed.scheme}://{parsed.netloc}"


def _normalize_json_path(path: str) -> str:
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("JSON path должен быть абсолютным same-origin path")
    parsed = urlsplit(path)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        raise ValueError(
            "JSON path не должен содержать origin, query или fragment"
        )
    if unquote(parsed.path) != parsed.path or "\\" in parsed.path:
        raise ValueError("JSON path не должен содержать encoded/backslash segments")
    segments = [segment for segment in parsed.path.split("/") if segment]
    if not segments or any(segment in {".", ".."} for segment in segments):
        raise ValueError("JSON path должен быть нормализован")
    return parsed.path


def _is_forbidden_path(path: str) -> bool:
    segments = {
        segment.lower().replace("-", "_")
        for segment in urlsplit(path).path.split("/")
        if segment
    }
    return any(
        marker in segment
        for segment in segments
        for marker in _FORBIDDEN_PATH_MARKERS
    )


def _is_json_mime(mime_type: str) -> bool:
    normalized = mime_type.split(";", maxsplit=1)[0].strip().lower()
    return normalized == "application/json" or normalized.endswith("+json")


def _normalized_mime(mime_type: str) -> str:
    return mime_type.split(";", maxsplit=1)[0].strip().lower()


def _redact_json(value: object) -> object:
    if isinstance(value, Mapping):
        redacted: dict[str, object] = {}
        for key, item in value.items():
            normalized_key = str(key).lower().replace("-", "_")
            if any(part in normalized_key for part in _SENSITIVE_KEY_PARTS):
                redacted[str(key)] = REDACTED
            else:
                redacted[str(key)] = _redact_json(item)
        return redacted
    if isinstance(value, list):
        return [_redact_json(item) for item in value]
    return value


def _build_library_file_source(cloud_url: str, file_name: str) -> str:
    if file_name.startswith(("http://", "https://")):
        return file_name
    normalized_name = file_name.lstrip("/")
    if not cloud_url:
        return f"/{normalized_name}"

    normalized_cloud = cloud_url if cloud_url.endswith("/") else f"{cloud_url}/"
    parsed_cloud = urlsplit(normalized_cloud)
    cloud_path = parsed_cloud.path.strip("/")
    if cloud_path and normalized_name.startswith(f"{cloud_path}/"):
        if parsed_cloud.scheme and parsed_cloud.netloc:
            return (
                f"{parsed_cloud.scheme}://{parsed_cloud.netloc}/"
                f"{normalized_name}"
            )
        return f"/{normalized_name}"
    if (
        parsed_cloud.scheme
        and parsed_cloud.netloc
        and normalized_name.startswith("static/")
    ):
        return (
            f"{parsed_cloud.scheme}://{parsed_cloud.netloc}/"
            f"{normalized_name}"
        )
    return f"{normalized_cloud}{normalized_name}"


def _resolve_library_file_source(
    *,
    source: str,
    link: str,
    user_cloud: str,
) -> str:
    if link.startswith(("http://", "https://")):
        return link
    if link.lstrip("/").startswith("static/"):
        return _build_library_file_source(user_cloud, link)
    return _build_library_file_source(user_cloud, source)


class ChromiumRuntimeIntelligence:
    """Read-only CDP helper with explicit allowlists and bounded payloads."""

    def __init__(
        self,
        *,
        page: Any,
        session: Any,
        allowed_json_paths: tuple[str, ...] = (),
    ) -> None:
        self._page = page
        self._session = session
        self._allowed_json_paths = frozenset(
            _normalize_json_path(path) for path in allowed_json_paths
        )
        self._scripts: dict[str, RuntimeScript] = {}
        self._responses: dict[str, _ResponseMetadata] = {}
        self._response_ids_by_path: dict[str, str] = {}
        self._started = False
        self._coverage_active = False
        self._closed = False

    def start(self) -> None:
        if self._started:
            return
        if self._closed:
            raise RuntimeError("CDP runtime intelligence уже закрыт")

        self._session.on("Debugger.scriptParsed", self._on_script_parsed)
        self._session.on("Network.responseReceived", self._on_response_received)
        self._session.on("Network.loadingFinished", self._on_loading_finished)
        self._session.on("Network.loadingFailed", self._on_loading_failed)
        self._session.send("Runtime.enable")
        self._session.send("Debugger.enable")
        self._session.send("Network.enable")
        self._started = True

    def source_map_index(self) -> list[RuntimeScript]:
        return list(self._scripts.values())

    def read_selector_state(
        self,
        *,
        selector: str,
        attributes: tuple[str, ...] = (),
    ) -> SelectorState:
        self._require_started()
        if not isinstance(selector, str) or not selector or len(selector) > 4_096:
            raise ValueError(
                "selector должен быть непустой строкой до 4096 символов"
            )
        if len(attributes) > 32 or any(
            not isinstance(name, str) or not _ATTRIBUTE_NAME_RE.fullmatch(name)
            for name in attributes
        ):
            raise ValueError(
                "attributes содержит недопустимое имя или превышает лимит 32"
            )

        selector_json = json.dumps(selector, ensure_ascii=False)
        attributes_json = json.dumps(list(attributes), ensure_ascii=False)
        expression = (
            "(() => {"
            f"const selector = {selector_json};"
            f"const requested = {attributes_json};"
            "const node = document.querySelector(selector);"
            "if (!node) return {exists:false,tagName:null,text:null,attributes:{}};"
            "const values = {};"
            "for (const name of requested) values[name] = node.getAttribute(name);"
            "return {exists:true,tagName:node.tagName,text:node.textContent,"
            "attributes:values};"
            "})()"
        )
        response = self._session.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
                "throwOnSideEffect": True,
            },
        )
        if response.get("exceptionDetails"):
            raise RuntimeError(
                "Runtime.evaluate не смог безопасно прочитать selector"
            )
        value = (response.get("result") or {}).get("value")
        if not isinstance(value, Mapping):
            raise RuntimeError(
                "Runtime.evaluate вернул некорректный selector state"
            )

        raw_attributes = value.get("attributes")
        if not isinstance(raw_attributes, Mapping):
            raw_attributes = {}
        normalized_attributes = {
            name: (
                str(raw_attributes[name])
                if raw_attributes.get(name) is not None
                else None
            )
            for name in attributes
        }
        exists = value.get("exists") is True
        return SelectorState(
            selector=selector,
            exists=exists,
            tag_name=str(value["tagName"]) if exists and value.get("tagName") else None,
            text=str(value["text"]) if exists and value.get("text") is not None else None,
            attributes=normalized_attributes if exists else {},
        )

    def capture_response_json(
        self,
        *,
        path: str,
        max_bytes: int = DEFAULT_MAX_BODY_BYTES,
    ) -> dict[str, object]:
        self._require_started()
        normalized_path = _normalize_json_path(path)
        if normalized_path not in self._allowed_json_paths:
            raise ValueError("JSON path отсутствует в allowlist")
        if _is_forbidden_path(normalized_path):
            raise ValueError("forbidden auth/login/token JSON path")
        if (
            not isinstance(max_bytes, int)
            or isinstance(max_bytes, bool)
            or max_bytes <= 0
            or max_bytes > DEFAULT_MAX_BODY_BYTES
        ):
            raise ValueError(
                f"max_bytes должен быть от 1 до {DEFAULT_MAX_BODY_BYTES}"
            )

        metadata = self._completed_response(normalized_path)
        if not _is_json_mime(metadata.mime_type):
            raise ValueError("response имеет не JSON MIME")
        if (
            metadata.encoded_data_length is None
            or metadata.encoded_data_length > max_bytes
        ):
            raise ValueError(
                "response превышает max_bytes или не имеет bounded length"
            )

        try:
            raw = self._response_body(metadata, max_bytes=max_bytes)
            try:
                payload = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise ValueError(
                    "response body не является валидным JSON"
                ) from error
            if not isinstance(payload, dict):
                raise ValueError("response JSON должен быть object")
            return _redact_json(payload)  # type: ignore[return-value]
        finally:
            self._discard_response(metadata.request_id)

    def capture_library_tree_summary(
        self,
        *,
        path: str = LIBRARY_TREE_PATH,
        max_bytes: int = DEFAULT_MAX_STRUCTURAL_BODY_BYTES,
    ) -> LibraryTreeSummary:
        """Свернуть большой v3 Library tree в bounded structural evidence."""

        self._require_started()
        normalized_path = _normalize_json_path(path)
        if normalized_path != LIBRARY_TREE_PATH:
            raise ValueError(
                "structural summary разрешён только для v3 Library tree"
            )
        if normalized_path not in self._allowed_json_paths:
            raise ValueError("Library tree path отсутствует в allowlist")
        if (
            not isinstance(max_bytes, int)
            or isinstance(max_bytes, bool)
            or max_bytes <= DEFAULT_MAX_BODY_BYTES
            or max_bytes > DEFAULT_MAX_STRUCTURAL_BODY_BYTES
        ):
            raise ValueError(
                "Library structural max_bytes выходит за approved bound"
            )

        metadata = self._completed_response(normalized_path)
        if metadata.status != 200:
            raise ValueError("Library tree response не имеет HTTP 200")
        if not _is_json_mime(metadata.mime_type):
            raise ValueError("Library tree response имеет не JSON MIME")
        if (
            metadata.encoded_data_length is None
            or metadata.encoded_data_length > max_bytes
        ):
            raise ValueError(
                "Library tree response превышает structural max_bytes"
            )

        try:
            raw = self._response_body(metadata, max_bytes=max_bytes)
            try:
                payload = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise ValueError(
                    "Library tree body не является валидным JSON"
                ) from error
            if not isinstance(payload, Mapping) or payload.get("success") is not True:
                raise ValueError(
                    "Library tree JSON не подтвердил semantic success"
                )
            data = payload.get("data")
            if not isinstance(data, Mapping):
                raise ValueError("Library tree JSON не содержит data object")
            tree = data.get("tree")
            if not isinstance(tree, Mapping):
                raise ValueError("Library tree JSON не содержит tree object")
            user_cloud = data.get("user_cloud", "")
            if not isinstance(user_cloud, str):
                raise ValueError(
                    "Library tree JSON содержит некорректный user_cloud"
                )

            folder_count, file_count, selected = self._summarize_library_tree(
                tree,
                user_cloud=user_cloud,
            )
            if selected is None:
                raise ValueError(
                    "Library tree не содержит stable image identity"
                )
            canonical_tree = json.dumps(
                tree,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            return LibraryTreeSummary(
                path=normalized_path,
                status=metadata.status,
                mime_type=_normalized_mime(metadata.mime_type),
                encoded_data_length=metadata.encoded_data_length,
                folder_count=folder_count,
                file_count=file_count,
                tree_digest=hashlib.sha256(canonical_tree).hexdigest(),
                selected_identity=selected,
            )
        finally:
            self._discard_response(metadata.request_id)

    def start_precise_coverage(self) -> None:
        self._require_started()
        if self._coverage_active:
            return
        self._session.send("Profiler.enable")
        try:
            self._session.send(
                "Profiler.startPreciseCoverage",
                {
                    "callCount": True,
                    "detailed": True,
                    "allowTriggeredUpdates": False,
                },
            )
        except Exception:
            self._session.send("Profiler.disable")
            raise
        self._coverage_active = True

    def take_precise_coverage_summary(self) -> CoverageSummary:
        self._require_started()
        if not self._coverage_active:
            raise RuntimeError("precise coverage не запущен")

        try:
            response = self._session.send("Profiler.takePreciseCoverage")
            return self._summarize_coverage(response)
        finally:
            try:
                self._session.send("Profiler.stopPreciseCoverage")
            finally:
                self._session.send("Profiler.disable")
                self._coverage_active = False

    def close(self) -> None:
        if self._closed:
            return
        try:
            if self._coverage_active:
                try:
                    self.take_precise_coverage_summary()
                except Exception:
                    pass
        finally:
            self._session.detach()
            self._closed = True

    def _require_started(self) -> None:
        if not self._started or self._closed:
            raise RuntimeError("CDP runtime intelligence не активен")

    def _on_script_parsed(self, event: Mapping[str, object]) -> None:
        script_id = str(event.get("scriptId") or "")
        if not script_id:
            return
        url = _safe_http_url(event.get("url"))
        raw_source_map_url = event.get("sourceMapURL")
        source_map_url = (
            _safe_http_url(raw_source_map_url, base_url=url)
            if raw_source_map_url and url
            else None
        )
        self._scripts[script_id] = RuntimeScript(
            script_id=script_id,
            url=url,
            source_map_url=source_map_url or None,
        )

    def _on_response_received(self, event: Mapping[str, object]) -> None:
        request_id = str(event.get("requestId") or "")
        response = event.get("response")
        if not request_id or not isinstance(response, Mapping):
            return
        self._discard_response(request_id)
        raw_url = response.get("url")
        safe_url = _safe_http_url(raw_url)
        if not safe_url or _origin(safe_url) != _origin(
            getattr(self._page, "url", "")
        ):
            return
        path = urlsplit(safe_url).path
        if path not in self._allowed_json_paths or _is_forbidden_path(path):
            return
        previous_request_id = self._response_ids_by_path.get(path)
        if previous_request_id is not None:
            self._responses.pop(previous_request_id, None)
        metadata = _ResponseMetadata(
            request_id=request_id,
            path=path,
            mime_type=str(response.get("mimeType") or ""),
            status=(
                int(response["status"])
                if isinstance(response.get("status"), (int, float))
                and not isinstance(response.get("status"), bool)
                else None
            ),
        )
        self._responses[request_id] = metadata
        self._response_ids_by_path[path] = request_id

    def _on_loading_finished(self, event: Mapping[str, object]) -> None:
        request_id = str(event.get("requestId") or "")
        metadata = self._responses.get(request_id)
        if metadata is None:
            return
        encoded_data_length = event.get("encodedDataLength")
        if (
            isinstance(encoded_data_length, (int, float))
            and not isinstance(encoded_data_length, bool)
            and encoded_data_length >= 0
        ):
            metadata.encoded_data_length = int(encoded_data_length)
        metadata.finished = True

    def _on_loading_failed(self, event: Mapping[str, object]) -> None:
        self._discard_response(str(event.get("requestId") or ""))

    def _discard_response(self, request_id: str) -> None:
        metadata = self._responses.pop(request_id, None)
        if (
            metadata is not None
            and self._response_ids_by_path.get(metadata.path) == request_id
        ):
            self._response_ids_by_path.pop(metadata.path, None)

    def _completed_response(self, path: str) -> _ResponseMetadata:
        request_id = self._response_ids_by_path.get(path)
        metadata = self._responses.get(request_id or "")
        if metadata is None or not metadata.finished:
            raise LookupError("same-origin JSON response ещё не завершён")
        return metadata

    def _response_body(
        self,
        metadata: _ResponseMetadata,
        *,
        max_bytes: int,
    ) -> bytes:
        response = self._session.send(
            "Network.getResponseBody",
            {"requestId": metadata.request_id},
        )
        body = response.get("body")
        if not isinstance(body, str):
            raise ValueError("Network body отсутствует")
        try:
            raw = (
                base64.b64decode(body, validate=True)
                if response.get("base64Encoded") is True
                else body.encode("utf-8")
            )
        except (ValueError, UnicodeError) as error:
            raise ValueError(
                "Network body имеет некорректную кодировку"
            ) from error
        if len(raw) > max_bytes:
            raise ValueError("response body превышает max_bytes")
        return raw

    @staticmethod
    def _summarize_library_tree(
        tree: Mapping[str, object],
        *,
        user_cloud: str,
    ) -> tuple[int, int, LibraryTreeImageIdentity | None]:
        folder_count = 0
        file_count = 0
        selected: LibraryTreeImageIdentity | None = None

        def walk(
            node: Mapping[str, object],
            folder_segments: tuple[str, ...],
        ) -> None:
            nonlocal folder_count, file_count, selected
            files = node.get("files", [])
            if not isinstance(files, list):
                raise ValueError("Library tree files должен быть array")
            for item in files:
                if not isinstance(item, Mapping):
                    raise ValueError("Library tree file должен быть object")
                file_count += 1
                file_id = item.get("id")
                name = item.get("name_file")
                source = item.get("src")
                link = item.get("link")
                if (
                    selected is None
                    and file_id is not None
                    and str(file_id).isdigit()
                    and isinstance(name, str)
                    and name
                    and name not in _LIBRARY_PLACEHOLDER_NAMES
                    and isinstance(source, str)
                    and source
                    and isinstance(link, str)
                    and link
                ):
                    selected = LibraryTreeImageIdentity(
                        file_id=str(file_id),
                        name=name,
                        source=_resolve_library_file_source(
                            source=source,
                            link=link,
                            user_cloud=user_cloud,
                        ),
                        link=link,
                        folder_segments=folder_segments,
                    )
            for key in sorted(node):
                child = node[key]
                if key.startswith("dir-"):
                    if not isinstance(child, Mapping):
                        raise ValueError(
                            "Library tree folder должен быть object"
                        )
                    folder_count += 1
                    walk(
                        child,
                        (*folder_segments, key.removeprefix("dir-")),
                    )

        walk(tree, ())
        return folder_count, file_count, selected

    @staticmethod
    def _summarize_coverage(response: Mapping[str, object]) -> CoverageSummary:
        grouped: dict[str, dict[tuple[int, int], int]] = {}
        raw_results = response.get("result")
        if not isinstance(raw_results, list):
            raw_results = []
        for script in raw_results:
            if not isinstance(script, Mapping):
                continue
            url = _safe_http_url(script.get("url"))
            if not url:
                continue
            ranges_by_offset = grouped.setdefault(url, {})
            functions = script.get("functions")
            if not isinstance(functions, list):
                continue
            for function in functions:
                if not isinstance(function, Mapping):
                    continue
                ranges = function.get("ranges")
                if not isinstance(ranges, list):
                    continue
                for item in ranges:
                    if not isinstance(item, Mapping):
                        continue
                    start = item.get("startOffset")
                    end = item.get("endOffset")
                    count = item.get("count")
                    if (
                        not isinstance(start, int)
                        or isinstance(start, bool)
                        or not isinstance(end, int)
                        or isinstance(end, bool)
                        or not isinstance(count, int)
                        or isinstance(count, bool)
                        or start < 0
                        or end < start
                        or count < 0
                    ):
                        continue
                    key = (start, end)
                    ranges_by_offset[key] = max(ranges_by_offset.get(key, 0), count)

        scripts = tuple(
            CoverageScriptSummary(
                url=url,
                ranges=tuple(
                    CoverageRange(start, end, count)
                    for (start, end), count in sorted(ranges.items())
                ),
            )
            for url, ranges in sorted(grouped.items())
        )
        total_ranges = sum(len(script.ranges) for script in scripts)
        covered_ranges = sum(
            item.count > 0 for script in scripts for item in script.ranges
        )
        return CoverageSummary(
            scripts=scripts,
            total_ranges=total_ranges,
            covered_ranges=covered_ranges,
        )
