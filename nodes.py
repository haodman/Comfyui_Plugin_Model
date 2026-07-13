from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageOps

try:
    import folder_paths
except Exception:
    class _FolderPathsFallback:
        @staticmethod
        def get_input_directory() -> str:
            return str(Path.cwd() / "input")

    folder_paths = _FolderPathsFallback()


BASE_USER_ID = 10000000000
MAX_DIALOGUE_ROWS = 10
IMAGE_TRIGGER_TYPES = {"long_press_image", "remix_image"}


def _quote_text(value: str) -> str:
    return json.dumps(str(value).strip(), ensure_ascii=False)


def _empty_image() -> torch.Tensor:
    return torch.zeros((1, 1, 1, 3), dtype=torch.float32)


def _load_image(path: str) -> torch.Tensor:
    image = Image.open(path)
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":
        image = image.convert("RGB")
    array = np.array(image).astype(np.float32) / 255.0
    return torch.from_numpy(array)[None, ...]


def _build_vlm_batch(images: List[torch.Tensor]) -> torch.Tensor:
    """Return separate chat images in one IMAGE batch for a single VLM call."""
    valid_images = [image for image in images if image.ndim == 4 and image.shape[0] > 0]
    if not valid_images:
        return _empty_image()
    if len(valid_images) == 1:
        return valid_images[0]

    max_side = 1024
    normalized: List[torch.Tensor] = []
    for source in valid_images:
        image = source[:1].detach().to(device="cpu", dtype=torch.float32).clamp(0.0, 1.0)
        height, width = int(image.shape[1]), int(image.shape[2])
        if height < 1 or width < 1:
            continue

        scale = min(1.0, max_side / max(height, width))
        if scale < 1.0:
            target_height = max(1, round(height * scale))
            target_width = max(1, round(width * scale))
            image = F.interpolate(
                image.permute(0, 3, 1, 2),
                size=(target_height, target_width),
                mode="bilinear",
                align_corners=False,
            ).permute(0, 2, 3, 1)
        normalized.append(image)

    if not normalized:
        return _empty_image()

    canvas_height = max(int(image.shape[1]) for image in normalized)
    canvas_width = max(int(image.shape[2]) for image in normalized)
    batched: List[torch.Tensor] = []
    for image in normalized:
        height, width = int(image.shape[1]), int(image.shape[2])
        canvas = torch.zeros(
            (1, canvas_height, canvas_width, 3),
            dtype=torch.float32,
        )
        x = (canvas_width - width) // 2
        y = (canvas_height - height) // 2
        canvas[:, y : y + height, x : x + width, :] = image
        batched.append(canvas)

    return torch.cat(batched, dim=0)


def _resolve_image_path(image_name: str) -> str:
    if not image_name:
        return ""

    input_dir = folder_paths.get_input_directory()
    candidates: List[str] = []
    if os.path.isabs(image_name):
        candidates.append(image_name)

    normalized = image_name.replace("\\", "/").lstrip("/")
    candidates.append(os.path.join(input_dir, normalized))
    candidates.append(os.path.join(input_dir, os.path.basename(normalized)))

    for path in candidates:
        if path and os.path.exists(path):
            return path
    return ""


def _parse_rows(rows_json: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    try:
        rows = json.loads(rows_json or "[]")
    except Exception as exc:
        return [], [f"rows_json parse failed: {exc}"]

    if not isinstance(rows, list):
        return [], ["rows_json should be a list"]

    normalized: List[Dict[str, Any]] = []
    warnings: List[str] = []
    for index, row in enumerate(rows, start=1):
        if isinstance(row, dict):
            normalized.append(row)
        else:
            warnings.append(f"row {index}: skipped because it is not an object")
    return normalized, warnings


def _row_ref_index(value: str) -> int:
    text = str(value or "").strip()
    if not text.startswith("row:"):
        return 0
    try:
        return int(text.split(":", 1)[1])
    except Exception:
        return 0


class DMCanvasChatInput:
    CATEGORY = "DM Canvas"
    RETURN_TYPES = ("STRING", "STRING", "IMAGE", "INT", "STRING", "IMAGE", "STRING")
    RETURN_NAMES = (
        "trigger_text",
        "context_text",
        "images",
        "image_count",
        "image_map",
        "vlm_images",
        "user_names",
    )
    OUTPUT_IS_LIST = (False, False, True, False, False, False, False)
    FUNCTION = "build_chat"

    @classmethod
    def INPUT_TYPES(cls):
        default_rows = [
            {"user": "zhangyu", "type": "text", "text": "我给你看这个表情包", "image": ""},
            {"user": "zhangyu", "type": "image", "text": "", "image": ""},
            {"user": "zhangyu", "type": "text", "text": "像不像你昨天的心情", "image": ""},
            {"user": "keyimin", "type": "text", "text": "哈哈哈哈", "image": ""},
            {"user": "keyimin", "type": "text", "text": "像！这个表情就是昨天我的表情", "image": ""},
        ]
        return {
            "required": {
                "rows_json": (
                    "STRING",
                    {
                        "default": json.dumps(default_rows, ensure_ascii=False),
                        "multiline": True,
                        "hidden": True,
                    },
                ),
                "trigger_type": (
                    [
                        "typing",
                        "long_press_text",
                        "long_press_image",
                        "remix_image",
                        "none",
                    ],
                    {"default": "typing", "hidden": True},
                ),
                "trigger_operator": (
                    "STRING",
                    {"default": "keyimin", "hidden": True},
                ),
                "trigger_target": (
                    "STRING",
                    {
                        "default": "我好像真的需要改想法了，我要变成 strong girl",
                        "multiline": True,
                        "hidden": True,
                    },
                ),
                "trigger_image": ("STRING", {"default": "", "hidden": True}),
            }
        }

    def build_chat(
        self,
        rows_json: str,
        trigger_type: str,
        trigger_operator: str,
        trigger_target: str,
        trigger_image: str = "",
        **_legacy_inputs,
    ):
        rows, warnings = _parse_rows(rows_json)
        user_ids: Dict[str, int] = {}
        dialogue_lines: List[str] = []
        image_outputs: List[torch.Tensor] = []
        image_map: List[Dict[str, Any]] = []
        row_image_refs: Dict[int, str] = {}
        trigger_type = str(trigger_type or "typing")
        trigger_image = str(trigger_image or "").strip()
        trigger_image_ref = ""
        trigger_row_index = _row_ref_index(trigger_image)

        def user_token(username: str) -> str:
            clean_name = str(username or "").strip() or "unknown"
            if clean_name not in user_ids:
                user_ids[clean_name] = BASE_USER_ID + len(user_ids) + 1
            return f"[{user_ids[clean_name]}]{clean_name}"

        def append_image(
            image_name: str,
            source: str,
            row_index: int = 0,
            username: str = "",
        ) -> str:
            image_ref = f"image{len(image_outputs) + 1}"
            image_path = _resolve_image_path(image_name)
            warning_label = f"row {row_index}" if row_index else source
            if image_path:
                try:
                    image_outputs.append(_load_image(image_path))
                except Exception as exc:
                    warnings.append(f"{warning_label}: failed to load image: {exc}")
                    image_outputs.append(_empty_image())
            else:
                image_outputs.append(_empty_image())
                if image_name:
                    warnings.append(f"{warning_label}: image not found: {image_name}")
                elif source == "trigger":
                    warnings.append("trigger: image target is empty")

            record: Dict[str, Any] = {
                "source": source,
                "ref": image_ref,
                "user": username or "unknown",
                "image_name": image_name,
                "image_path": image_path,
            }
            if row_index:
                record["row"] = row_index
            image_map.append(record)
            return image_ref

        if trigger_type in IMAGE_TRIGGER_TYPES and not trigger_row_index:
            trigger_image_ref = append_image(trigger_image, "trigger")

        for raw_index, row in enumerate(rows[:MAX_DIALOGUE_ROWS], start=1):
            username = str(row.get("user") or row.get("speaker") or "").strip()
            row_type = str(row.get("type") or row.get("content_type") or "text").lower()
            text = str(row.get("text") or "").strip()
            image_name = str(row.get("image") or "").strip()

            if row_type in {"image", "img", "picture"}:
                image_ref = append_image(
                    image_name,
                    "context",
                    row_index=raw_index,
                    username=username or "unknown",
                )
                row_image_refs[raw_index] = image_ref
                dialogue_lines.append(f"{user_token(username)} (user): [{image_ref}]")
                continue

            if text:
                dialogue_lines.append(f"{user_token(username)} (user): {_quote_text(text)}")

        if trigger_type in IMAGE_TRIGGER_TYPES and trigger_row_index:
            trigger_image_ref = row_image_refs.get(trigger_row_index, "")
            if not trigger_image_ref:
                warnings.append(f"trigger: row {trigger_row_index} is not an image row")
                trigger_image_ref = append_image("", "trigger")

        trigger_line = self._build_trigger_line(
            trigger_type,
            trigger_operator,
            trigger_target,
            trigger_image_ref,
            user_token,
        )

        context_blocks = ["--------------------------------------------------------"]
        context_blocks.extend(dialogue_lines)
        context_blocks.append("--------------------------------------------------------")
        if warnings:
            context_blocks.append("# warnings")
            context_blocks.extend(f"- {warning}" for warning in warnings)

        images = image_outputs if image_outputs else [_empty_image()]
        vlm_images = _build_vlm_batch(image_outputs)
        participant_names = "\n".join(
            f"@{username}" for username in user_ids if username != "unknown"
        )

        return (
            trigger_line,
            "\n".join(context_blocks),
            images,
            len(image_outputs),
            json.dumps(image_map, ensure_ascii=False, indent=2),
            vlm_images,
            participant_names,
        )

    def _build_trigger_line(
        self,
        trigger_type: str,
        trigger_operator: str,
        trigger_target: str,
        trigger_image_ref: str,
        user_token,
    ) -> str:
        if trigger_type == "none":
            return ""
        if trigger_type == "typing":
            operator = user_token(trigger_operator)
            return f"trigger: typing | operator={operator} | target={_quote_text(trigger_target)}"
        if trigger_type in IMAGE_TRIGGER_TYPES:
            image_ref = trigger_image_ref or "image1"
            return f"trigger: {trigger_type} | target=[{image_ref}]"
        return f"trigger: long_press_text | target={_quote_text(trigger_target)}"


NODE_CLASS_MAPPINGS = {
    "DMCanvasChatInput": DMCanvasChatInput,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "DMCanvasChatInput": "DM Canvas Chat Input · 简洁版",
}
