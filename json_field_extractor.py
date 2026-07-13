from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple


class _PermissiveJSONParser:
    """Small JSON-like parser that accepts unquoted scalar text values."""

    def __init__(self, text: str):
        self.text = text
        self.length = len(text)
        self.position = 0

    def parse(self) -> Any:
        while self.position < self.length and self.text[self.position] not in "{[":
            self.position += 1
        if self.position >= self.length:
            raise ValueError("No JSON-like object or array found.")
        return self._parse_value()

    def _skip_space(self) -> None:
        while self.position < self.length and self.text[self.position].isspace():
            self.position += 1

    def _parse_string(self) -> str:
        quote = self.text[self.position]
        start = self.position
        self.position += 1
        escaped = False
        while self.position < self.length:
            char = self.text[self.position]
            self.position += 1
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
                continue
            if char == quote:
                literal = self.text[start : self.position]
                if quote == '"':
                    try:
                        return json.loads(literal)
                    except Exception:
                        pass
                return literal[1:-1]
        return self.text[start + 1 : self.position]

    def _parse_bare_value(self) -> Any:
        start = self.position
        while self.position < self.length:
            if self.text[self.position] in ",}]\n\r":
                break
            self.position += 1
        token = self.text[start : self.position].strip()
        if token.endswith(('"', "'")) and not token.startswith(token[-1]):
            token = token[:-1].rstrip()
        if token == "true":
            return True
        if token == "false":
            return False
        if token == "null":
            return None
        if re.fullmatch(r"-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", token):
            try:
                return float(token) if any(char in token for char in ".eE") else int(token)
            except Exception:
                pass
        return token

    def _parse_value(self) -> Any:
        self._skip_space()
        if self.position >= self.length:
            return ""
        char = self.text[self.position]
        if char in "\"'":
            return self._parse_string()
        if char == "{":
            return self._parse_object()
        if char == "[":
            return self._parse_array()
        return self._parse_bare_value()

    def _parse_key(self) -> str:
        self._skip_space()
        if self.position < self.length and self.text[self.position] in "\"'":
            return self._parse_string().strip()
        start = self.position
        while self.position < self.length and self.text[self.position] not in ":,}\n\r":
            self.position += 1
        return self.text[start : self.position].strip()

    def _parse_object(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        self.position += 1
        while self.position < self.length:
            self._skip_space()
            while self.position < self.length and self.text[self.position] == ",":
                self.position += 1
                self._skip_space()
            if self.position >= self.length or self.text[self.position] == "}":
                if self.position < self.length:
                    self.position += 1
                return result

            key = self._parse_key()
            self._skip_space()
            if self.position >= self.length or self.text[self.position] != ":":
                while self.position < self.length and self.text[self.position] not in ",}":
                    self.position += 1
                continue
            self.position += 1
            result[key] = self._parse_value()
            self._skip_space()
            if self.position < self.length and self.text[self.position] == ",":
                self.position += 1
        return result

    def _parse_array(self) -> List[Any]:
        result: List[Any] = []
        self.position += 1
        while self.position < self.length:
            self._skip_space()
            while self.position < self.length and self.text[self.position] == ",":
                self.position += 1
                self._skip_space()
            if self.position >= self.length or self.text[self.position] == "]":
                if self.position < self.length:
                    self.position += 1
                return result
            result.append(self._parse_value())
            self._skip_space()
            if self.position < self.length and self.text[self.position] == ",":
                self.position += 1
        return result


def _parse_plain_key_value_text(text: str) -> Dict[str, str]:
    result: Dict[str, str] = {}
    pattern = re.compile(
        r"(?m)^\s*[\"']?([A-Za-z_][\w.-]*)[\"']?\s*[:：=]\s*(.*?)\s*,?\s*$"
    )
    for key, raw_value in pattern.findall(text):
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        result[key] = value
    return result


def _parse_json_input(value: str) -> Any:
    text = str(value or "").strip()
    if not text:
        raise ValueError("JSON input is empty.")

    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    candidates = [text]

    object_start, object_end = text.find("{"), text.rfind("}")
    array_start, array_end = text.find("["), text.rfind("]")
    if (
        object_start >= 0
        and object_end >= object_start
        and (array_start < 0 or object_start < array_start)
    ):
        candidates.append(text[object_start : object_end + 1])
    elif array_start >= 0 and array_end >= array_start:
        candidates.append(text[array_start : array_end + 1])

    errors: List[str] = []
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception as exc:
            errors.append(str(exc))

    for candidate in candidates:
        try:
            parsed = _PermissiveJSONParser(candidate).parse()
            if isinstance(parsed, (dict, list)) and parsed:
                return parsed
        except Exception as exc:
            errors.append(str(exc))

    plain_fields = _parse_plain_key_value_text(text)
    if plain_fields:
        return plain_fields
    raise ValueError(f"JSON parse failed: {errors[-1] if errors else 'invalid input'}")


def _join_path(parent: str, key: str | int) -> str:
    if isinstance(key, int):
        return f"{parent}[{key}]" if parent else f"[{key}]"
    return f"{parent}.{key}" if parent else str(key)


def _walk_values(value: Any, path: str = "") -> List[Tuple[str, Any]]:
    values: List[Tuple[str, Any]] = []
    if isinstance(value, dict):
        if not value and path:
            values.append((path, value))
        for key, child in value.items():
            values.extend(_walk_values(child, _join_path(path, str(key))))
        return values
    if isinstance(value, list):
        if not value and path:
            values.append((path, value))
        for index, child in enumerate(value):
            values.extend(_walk_values(child, _join_path(path, index)))
        return values
    values.append((path or "$", value))
    return values


def _tokenize_path(path: str) -> List[str | int]:
    normalized = str(path or "").strip()
    if normalized.startswith("$."):
        normalized = normalized[2:]
    elif normalized == "$":
        return []
    if normalized.startswith("/"):
        pointer_tokens: List[str | int] = []
        for part in normalized.split("/")[1:]:
            decoded = part.replace("~1", "/").replace("~0", "~")
            pointer_tokens.append(int(decoded) if decoded.isdigit() else decoded)
        return pointer_tokens

    tokens: List[str | int] = []
    position = 0
    pattern = re.compile(r"(?:^|\.)([^.\[\]]+)|\[(\d+)\]")
    for match in pattern.finditer(normalized):
        if match.start() != position:
            raise ValueError(f"Invalid field path near: {normalized[position:]}")
        if match.group(1) is not None:
            tokens.append(match.group(1))
        else:
            tokens.append(int(match.group(2)))
        position = match.end()
    if position != len(normalized):
        raise ValueError(f"Invalid field path near: {normalized[position:]}")
    return tokens


def _resolve_exact(data: Any, path: str) -> Tuple[bool, Any]:
    current = data
    for token in _tokenize_path(path):
        if isinstance(token, int):
            if not isinstance(current, list) or token < 0 or token >= len(current):
                return False, None
            current = current[token]
            continue
        if not isinstance(current, dict) or token not in current:
            return False, None
        current = current[token]
    return True, current


def _leaf_name(path: str) -> str:
    match = re.search(r"(?:^|\.)([^.\[\]]+)(?:\[\d+\])?$", path)
    return match.group(1) if match else path


def _resolve_field(data: Any, requested_path: str) -> Tuple[bool, Any, str]:
    path = str(requested_path or "").strip()
    if not path or path == "$":
        return True, data, "$"

    exact, value = _resolve_exact(data, path)
    if exact:
        normalized = path[2:] if path.startswith("$.") else path
        return True, value, normalized or "$"

    # A simple leaf name such as final_model_prompt is convenient in UI. Only
    # auto-resolve when the key is unique, so ambiguous documents stay safe.
    if "." not in path and "[" not in path and not path.startswith("/"):
        matches = [
            (candidate_path, candidate_value)
            for candidate_path, candidate_value in _walk_values(data)
            if _leaf_name(candidate_path) == path
        ]
        if len(matches) == 1:
            resolved_path, resolved_value = matches[0]
            return True, resolved_value, resolved_path
        if len(matches) > 1:
            paths = ", ".join(item[0] for item in matches[:8])
            raise ValueError(
                f"Field '{path}' is ambiguous. Use a full path. Matches: {paths}"
            )
    return False, None, ""


def _value_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2)


class DMCanvasJSONFieldExtractor:
    CATEGORY = "DM Canvas"
    DESCRIPTION = (
        "Extracts fields from strict JSON or loose JSON-like text using a leaf "
        "name, dot path, array index, or JSON Pointer path."
    )
    RETURN_TYPES = ("STRING", "STRING", "BOOLEAN", "STRING", "STRING")
    RETURN_NAMES = (
        "value",
        "resolved_path",
        "found",
        "value_type",
        "available_paths",
    )
    FUNCTION = "extract_field"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "json_text": (
                    "STRING",
                    {
                        "forceInput": True,
                        "tooltip": (
                            "连接 JSON 或类似 JSON 的普通文本。支持 markdown 代码块，"
                            "也容忍部分文字值缺少引号。"
                        ),
                    },
                ),
                "field_path": (
                    "STRING",
                    {
                        "default": "final_model_prompt",
                        "multiline": False,
                        "tooltip": (
                            "可写 final_model_prompt，或完整路径 "
                            "final_generation_prompt.final_model_prompt。"
                        ),
                    },
                ),
                "fallback_value": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "tooltip": "字段不存在时输出的默认文本。",
                    },
                ),
            }
        }

    @classmethod
    def IS_CHANGED(cls, json_text: str, field_path: str, fallback_value: str):
        return json.dumps(
            {
                "json_text": json_text,
                "field_path": field_path,
                "fallback_value": fallback_value,
            },
            ensure_ascii=False,
            sort_keys=True,
        )

    def extract_field(
        self,
        json_text: str,
        field_path: str,
        fallback_value: str,
    ):
        data = _parse_json_input(json_text)
        available = _walk_values(data)
        available_paths = "\n".join(path for path, _ in available)
        found, value, resolved_path = _resolve_field(data, field_path)
        if not found:
            return (
                str(fallback_value or ""),
                "",
                False,
                "missing",
                available_paths,
            )
        return (
            _stringify(value),
            resolved_path,
            True,
            _value_type(value),
            available_paths,
        )


NODE_CLASS_MAPPINGS = {
    "DMCanvasJSONFieldExtractor": DMCanvasJSONFieldExtractor,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "DMCanvasJSONFieldExtractor": "DM Canvas · JSON 字段提取",
}
