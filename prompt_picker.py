from __future__ import annotations

import json
import re
from typing import Any, Dict, List


def _clean_input(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("Recommendation input is empty.")

    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _try_parse_json(text: str) -> Any:
    candidates = [text]
    object_start, object_end = text.find("{"), text.rfind("}")
    array_start, array_end = text.find("["), text.rfind("]")
    if object_start >= 0 and object_end >= object_start:
        candidates.append(text[object_start : object_end + 1])
    if array_start >= 0 and array_end >= array_start:
        candidates.append(text[array_start : array_end + 1])

    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception:
            continue
    return None


def _strip_list_marker(value: str) -> str:
    return re.sub(r"^\s*(?:[-*•]|\d+[.)、])\s*", "", value).strip()


def _split_emoji_title(value: str) -> tuple[str, str]:
    text = _strip_list_marker(value)
    match = re.match(r"^([^\w\s\u3400-\u9fff]{1,8})\s*(.+)$", text)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    return "", text


def _plain_text_recommendations(value: str) -> List[Dict[str, Any]]:
    text = _clean_input(value)

    # Also accepts VLM output that looks like JSON fields but omits braces/quotes.
    loose_fields: Dict[int, Dict[str, str]] = {}
    field_pattern = re.compile(
        r"(?ms)^\s*(emoji|title|prompt)_(\d+)\s*[:：=]\s*(.*?)"
        r"(?=^\s*(?:emoji|title|prompt)_\d+\s*[:：=]|\Z)"
    )
    for field, raw_index, raw_value in field_pattern.findall(text):
        loose_fields.setdefault(int(raw_index), {})[field] = raw_value.strip().strip('", ')
    if loose_fields:
        result = []
        for index in sorted(loose_fields):
            item = loose_fields[index]
            prompt = item.get("prompt", "").strip()
            if prompt:
                result.append(
                    {
                        "index": index,
                        "emoji": item.get("emoji", "").strip(),
                        "title": item.get("title", "").strip() or f"推荐 {index}",
                        "prompt": prompt,
                    }
                )
        if result:
            return result

    blocks = [block.strip() for block in re.split(r"\n\s*\n+", text) if block.strip()]
    recommendations: List[Dict[str, Any]] = []
    for position, block in enumerate(blocks, start=1):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue

        labeled: Dict[str, str] = {}
        for line in lines:
            match = re.match(r"^(emoji|title|prompt)\s*[:：=]\s*(.*)$", line, re.I)
            if match:
                labeled[match.group(1).lower()] = match.group(2).strip()
        if labeled.get("prompt"):
            recommendations.append(
                {
                    "index": position,
                    "emoji": labeled.get("emoji", ""),
                    "title": labeled.get("title", "") or f"推荐 {position}",
                    "prompt": labeled["prompt"],
                }
            )
            continue

        if len(lines) == 1:
            recommendations.append(
                {
                    "index": position,
                    "emoji": "",
                    "title": f"推荐 {position}",
                    "prompt": _strip_list_marker(lines[0]),
                }
            )
            continue

        emoji, title = _split_emoji_title(lines[0])
        recommendations.append(
            {
                "index": position,
                "emoji": emoji,
                "title": title or f"推荐 {position}",
                "prompt": "\n".join(lines[1:]).strip(),
            }
        )
    return [item for item in recommendations if item["prompt"]]


def _numbered_dict_recommendations(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    indices: set[int] = set()
    for key in data:
        match = re.match(r"^(?:emoji|title|prompt)_(\d+)$", str(key))
        if match:
            indices.add(int(match.group(1)))

    recommendations: List[Dict[str, Any]] = []
    for index in sorted(indices):
        prompt = str(data.get(f"prompt_{index}") or "").strip()
        if not prompt:
            continue
        recommendations.append(
            {
                "index": index,
                "emoji": str(data.get(f"emoji_{index}") or "").strip(),
                "title": str(data.get(f"title_{index}") or f"推荐 {index}").strip(),
                "prompt": prompt,
            }
        )
    return recommendations


def _recommendations_from_json(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, str):
        return _plain_text_recommendations(data)

    if isinstance(data, list):
        collected: List[Dict[str, Any]] = []
        for value in data:
            if isinstance(value, dict):
                prompt = str(
                    value.get("prompt")
                    or value.get("content")
                    or value.get("text")
                    or ""
                ).strip()
                if prompt:
                    collected.append(
                        {
                            "index": len(collected) + 1,
                            "emoji": str(value.get("emoji") or "").strip(),
                            "title": str(
                                value.get("title")
                                or value.get("name")
                                or f"推荐 {len(collected) + 1}"
                            ).strip(),
                            "prompt": prompt,
                        }
                    )
            elif str(value or "").strip():
                parsed = _plain_text_recommendations(str(value))
                for item in parsed:
                    item["index"] = len(collected) + 1
                    collected.append(item)
        return collected

    if not isinstance(data, dict) or data.get("has_recommendation") is False:
        return []

    numbered = _numbered_dict_recommendations(data)
    if numbered:
        return numbered

    for container_key in ("recommendations", "items", "options", "suggestions", "results"):
        if container_key in data:
            nested = _recommendations_from_json(data[container_key])
            if nested:
                return nested

    direct_prompt = str(
        data.get("prompt") or data.get("content") or data.get("text") or ""
    ).strip()
    if direct_prompt:
        return [
            {
                "index": 1,
                "emoji": str(data.get("emoji") or "").strip(),
                "title": str(data.get("title") or data.get("name") or "推荐 1").strip(),
                "prompt": direct_prompt,
            }
        ]

    # Any remaining text field is useful: its key becomes the card title. If a
    # field already contains multiple blank-line-separated ideas, expand them.
    ignored = {"has_recommendation", "is_fallback", "status", "success"}
    collected: List[Dict[str, Any]] = []
    for key, value in data.items():
        if key in ignored or not isinstance(value, (str, int, float)):
            continue
        text = str(value).strip()
        if not text:
            continue
        parsed = _plain_text_recommendations(text)
        if len(parsed) > 1:
            for item in parsed:
                item["index"] = len(collected) + 1
                collected.append(item)
            continue
        collected.append(
            {
                "index": len(collected) + 1,
                "emoji": "",
                "title": str(key).replace("_", " ").strip() or f"推荐 {len(collected) + 1}",
                "prompt": text,
            }
        )
    return collected


def _parse_recommendations(value: str) -> List[Dict[str, Any]]:
    text = _clean_input(value)
    parsed_json = _try_parse_json(text)
    if parsed_json is not None:
        return _recommendations_from_json(parsed_json)
    else:
        recommendations = _plain_text_recommendations(text)
    if not recommendations:
        raise ValueError("No usable recommendation content was found.")
    return recommendations


def _parse_user_names(value: str) -> List[str]:
    text = str(value or "").strip()
    if not text:
        return []

    candidates: List[str] = []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            candidates = [str(item) for item in parsed]
    except Exception:
        pass

    if not candidates:
        candidates = re.findall(r"@[\w.\-\u0080-\uffff]+", text)
    if not candidates:
        candidates = re.split(r"[\n,;，；]+", text)

    names: List[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        name = str(candidate or "").strip()
        name = re.sub(r"^@+", "", name).strip()
        name = re.sub(r"^\[\d+\]", "", name).strip()
        if not name or name in {".", ".."}:
            continue
        token = f"@{name}"
        key = token.casefold()
        if key not in seen:
            seen.add(key)
            names.append(token)
    return names


def _recommendation_signature(recommendations: List[Dict[str, Any]]) -> str:
    return json.dumps(recommendations, ensure_ascii=False, separators=(",", ":"))


class DMCanvasPromptPicker:
    CATEGORY = "DM Canvas"
    DESCRIPTION = (
        "Accepts plain recommendation text, a single field, arrays, or structured JSON; "
        "then provides selection, editing, confirmation, and @mention support."
    )
    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "INT")
    RETURN_NAMES = (
        "final_prompt",
        "selected_title",
        "selected_emoji",
        "selected_json",
        "selected_index",
    )
    FUNCTION = "select_prompt"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "recommendations_json": (
                    "STRING",
                    {
                        "forceInput": True,
                        "tooltip": "支持普通文本、单字段、列表或 JSON，无需固定 schema。",
                    },
                ),
                "selected_index": (
                    "INT",
                    {"default": 1, "min": 1, "max": 99, "hidden": True},
                ),
                "edited_prompt": (
                    "STRING",
                    {"default": "", "multiline": True, "hidden": True},
                ),
                "recommendation_cache": (
                    "STRING",
                    {"default": "", "multiline": True, "hidden": True},
                ),
                "mention_cache": (
                    "STRING",
                    {"default": "", "multiline": True, "hidden": True},
                ),
            },
            "optional": {
                "user_names": ("STRING", {"forceInput": True}),
            },
        }

    @classmethod
    def IS_CHANGED(
        cls,
        recommendations_json: str,
        selected_index: int,
        edited_prompt: str,
        recommendation_cache: str,
        mention_cache: str,
        user_names: str = "",
    ):
        return json.dumps(
            {
                "source": recommendations_json,
                "selected": selected_index,
                "edited": edited_prompt,
                "mentions": user_names,
            },
            ensure_ascii=False,
            sort_keys=True,
        )

    def select_prompt(
        self,
        recommendations_json: str,
        selected_index: int,
        edited_prompt: str,
        recommendation_cache: str,
        mention_cache: str,
        user_names: str = "",
    ):
        recommendations = _parse_recommendations(recommendations_json)
        mention_names = _parse_user_names(user_names or mention_cache)
        signature = _recommendation_signature(recommendations)

        if not recommendations:
            result = ("", "", "", "{}", 0)
            return {
                "ui": {
                    "recommendations": [[]],
                    "mention_names": [mention_names],
                    "recommendation_cache": [signature],
                    "selected_index": [0],
                    "final_prompt": [""],
                },
                "result": result,
            }

        source_changed = str(recommendation_cache or "") != signature
        available_indices = {item["index"] for item in recommendations}
        active_index = int(selected_index or recommendations[0]["index"])
        if source_changed or active_index not in available_indices:
            active_index = recommendations[0]["index"]

        selected = next(item for item in recommendations if item["index"] == active_index)
        edited_value = str(edited_prompt or "").strip()
        final_prompt = selected["prompt"] if source_changed or not edited_value else edited_value
        selected_payload = {
            **selected,
            "prompt": final_prompt,
            "original_prompt": selected["prompt"],
            "is_edited": final_prompt != selected["prompt"],
            "mentions": mention_names,
        }
        selected_json = json.dumps(selected_payload, ensure_ascii=False, indent=2)

        return {
            "ui": {
                "recommendations": [recommendations],
                "mention_names": [mention_names],
                "recommendation_cache": [signature],
                "selected_index": [active_index],
                "final_prompt": [final_prompt],
            },
            "result": (
                final_prompt,
                selected["title"],
                selected["emoji"],
                selected_json,
                active_index,
            ),
        }


NODE_CLASS_MAPPINGS = {
    "DMCanvasPromptPicker": DMCanvasPromptPicker,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "DMCanvasPromptPicker": "DM Canvas · Prompt 选择与编辑",
}
