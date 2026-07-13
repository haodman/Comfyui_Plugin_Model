from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Dict, Iterable

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageOps

try:
    from comfy_execution.graph import ExecutionBlocker
except Exception:
    class ExecutionBlocker:  # Test fallback outside a running ComfyUI process.
        def __init__(self, message):
            self.message = message

try:
    import folder_paths
except Exception:
    class _FolderPathsFallback:
        @staticmethod
        def get_input_directory() -> str:
            return str(Path.cwd() / "input")

    folder_paths = _FolderPathsFallback()


SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
PREFERRED_STEMS = ("avatar", "profile", "headshot", "portrait")
DEFAULT_LIBRARY_NAME = "dm_canvas_avatars"
INDEX_FILE_NAME = "avatars.json"


def _normalize_username(value: str) -> str:
    username = str(value or "").strip()
    username = re.sub(r"^@+", "", username).strip()
    username = re.sub(r"^\[\d+\]", "", username).strip()
    if not username:
        raise ValueError("Username is empty. Enter a name such as @zhangyu.")
    if username in {".", ".."} or "/" in username or "\\" in username:
        raise ValueError("Username cannot contain a folder path.")
    return username


def _parse_usernames(value: str) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []

    raw_names: list[str] = []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            raw_names = [str(item) for item in parsed]
    except Exception:
        pass

    if not raw_names:
        # A final prompt can contain normal prose plus explicit @mentions.
        # Extract those mentions before considering chat-context or list forms.
        raw_names = re.findall(r"(?<![\w.])@([\w.-]+)", text, flags=re.UNICODE)

    if not raw_names:
        context_names = re.findall(r"\[\d+\]([^\s]+)\s+\(user\):", text)
        operator_names = re.findall(r"operator=\[\d+\]([^\s|]+)", text)
        raw_names = context_names + operator_names

    if not raw_names:
        candidates = [
            item.strip()
            for item in re.split(r"[\n,;，；]+", text)
            if item.strip()
        ]
        # Keep legacy plain handle lists such as "zhangyu,keyimin", but never
        # reinterpret arbitrary prose without an @mention as a username.
        raw_names = (
            candidates
            if candidates
            and all(re.fullmatch(r"[A-Za-z0-9_.-]+", item) for item in candidates)
            else []
        )

    names: list[str] = []
    seen: set[str] = set()
    for value_item in raw_names:
        clean_name = _normalize_username(value_item)
        key = clean_name.casefold()
        if key not in seen:
            seen.add(key)
            names.append(clean_name)
    return names


def _resolve_library_directory(value: str) -> Path:
    raw_value = os.path.expandvars(os.path.expanduser(str(value or "").strip()))
    if not raw_value:
        raw_value = DEFAULT_LIBRARY_NAME
    path = Path(raw_value)
    if not path.is_absolute():
        path = Path(folder_paths.get_input_directory()) / path
    return path.resolve()


def _image_files(paths: Iterable[Path]) -> list[Path]:
    return sorted(
        (path for path in paths if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS),
        key=lambda path: path.name.casefold(),
    )


def _read_index(library: Path) -> Dict[str, str]:
    index_path = library / INDEX_FILE_NAME
    if not index_path.is_file():
        return {}
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Failed to read {index_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{index_path} must contain a JSON object of username-to-file mappings.")
    return {str(key).casefold(): str(value) for key, value in data.items()}


def _find_avatar(library: Path, username: str) -> Path | None:
    if not library.is_dir():
        return None

    indexed_path = _read_index(library).get(username.casefold())
    if indexed_path:
        candidate = (library / indexed_path).resolve()
        try:
            candidate.relative_to(library)
        except ValueError as exc:
            raise ValueError(f"Avatar index path must stay inside {library}: {indexed_path}") from exc
        if candidate.is_file() and candidate.suffix.lower() in SUPPORTED_EXTENSIONS:
            return candidate
        raise FileNotFoundError(f"Avatar index entry for @{username} points to a missing image: {candidate}")

    direct_matches = [
        path
        for path in _image_files(library.iterdir())
        if path.stem.casefold() == username.casefold()
    ]
    if direct_matches:
        return direct_matches[0]

    matching_directories = sorted(
        (
            path
            for path in library.iterdir()
            if path.is_dir() and path.name.casefold() == username.casefold()
        ),
        key=lambda path: path.name.casefold(),
    )
    if matching_directories:
        candidates = _image_files(matching_directories[0].iterdir())
        if candidates:
            preferred = (username.casefold(), *PREFERRED_STEMS)
            candidates.sort(
                key=lambda path: (
                    preferred.index(path.stem.casefold())
                    if path.stem.casefold() in preferred
                    else len(preferred),
                    path.name.casefold(),
                )
            )
            return candidates[0]

    recursive_matches = [
        path
        for path in _image_files(library.rglob("*"))
        if path.stem.casefold() == username.casefold()
    ]
    return recursive_matches[0] if recursive_matches else None


def _load_avatar(path: Path) -> torch.Tensor:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        array = np.asarray(image, dtype=np.float32) / 255.0
    return torch.from_numpy(array.copy())[None, ...]


def _batch_avatars(images: list[torch.Tensor]) -> torch.Tensor:
    if not images:
        raise ValueError("No avatar images were found.")
    if len(images) == 1:
        return images[0]

    max_side = 1024
    normalized: list[torch.Tensor] = []
    for source in images:
        image = source[:1].to(device="cpu", dtype=torch.float32).clamp(0.0, 1.0)
        height, width = int(image.shape[1]), int(image.shape[2])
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

    canvas_height = max(int(image.shape[1]) for image in normalized)
    canvas_width = max(int(image.shape[2]) for image in normalized)
    batched: list[torch.Tensor] = []
    for image in normalized:
        height, width = int(image.shape[1]), int(image.shape[2])
        canvas = torch.zeros((1, canvas_height, canvas_width, 3), dtype=torch.float32)
        x = (canvas_width - width) // 2
        y = (canvas_height - height) // 2
        canvas[:, y : y + height, x : x + width, :] = image
        batched.append(canvas)
    return torch.cat(batched, dim=0)


def _empty_image_output() -> ExecutionBlocker:
    return ExecutionBlocker(None)


class DMCanvasAvatarLookup:
    CATEGORY = "DM Canvas"
    DESCRIPTION = (
        "Finds local avatars for explicit @mentions or user-name lists. "
        "No mentions or no matches return empty outputs instead of raising an error."
    )
    RETURN_TYPES = ("IMAGE", "STRING", "STRING", "INT", "IMAGE")
    RETURN_NAMES = (
        "avatars",
        "avatar_names",
        "avatar_map",
        "avatar_count",
        "vlm_avatars",
    )
    OUTPUT_IS_LIST = (True, False, False, False, False)
    FUNCTION = "lookup_avatar"

    @classmethod
    def INPUT_TYPES(cls):
        default_directory = str(Path(folder_paths.get_input_directory()) / DEFAULT_LIBRARY_NAME)
        return {
            "required": {
                "user_names": (
                    "STRING",
                    {"default": "@zhangyu\n@keyimin", "multiline": True},
                ),
                "avatar_directory": (
                    "STRING",
                    {"default": default_directory, "multiline": False},
                ),
            }
        }

    @classmethod
    def IS_CHANGED(cls, user_names: str, avatar_directory: str):
        try:
            library = _resolve_library_directory(avatar_directory)
            signatures: list[str] = []
            for clean_username in _parse_usernames(user_names):
                path = _find_avatar(library, clean_username)
                if path:
                    stat = path.stat()
                    signatures.append(f"{path}:{stat.st_mtime_ns}:{stat.st_size}")
                else:
                    signatures.append(f"missing:{clean_username}")
            directory_mtime = library.stat().st_mtime_ns if library.exists() else 0
            return f"{library}:{directory_mtime}:" + "|".join(signatures)
        except Exception as exc:
            return f"error:{type(exc).__name__}:{exc}"

    def lookup_avatar(self, user_names: str, avatar_directory: str):
        requested_names = _parse_usernames(user_names)
        if not requested_names:
            return ([_empty_image_output()], "", "[]", 0, _empty_image_output())

        library = _resolve_library_directory(avatar_directory)
        if not library.is_dir():
            raise FileNotFoundError(
                f"Avatar library does not exist: {library}. Create it or choose another folder."
            )

        images: list[torch.Tensor] = []
        matched_names: list[str] = []
        avatar_map: list[dict[str, object]] = []
        for clean_username in requested_names:
            avatar_path = _find_avatar(library, clean_username)
            if avatar_path is None:
                avatar_map.append(
                    {
                        "username": f"@{clean_username}",
                        "status": "missing",
                        "batch_index": None,
                        "avatar_path": "",
                    }
                )
                continue

            batch_index = len(images)
            images.append(_load_avatar(avatar_path))
            matched_names.append(f"@{clean_username}")
            avatar_map.append(
                {
                    "username": f"@{clean_username}",
                    "status": "found",
                    "batch_index": batch_index,
                    "avatar_path": str(avatar_path),
                }
            )

        if not images:
            return (
                [_empty_image_output()],
                "",
                json.dumps(avatar_map, ensure_ascii=False, indent=2),
                0,
                _empty_image_output(),
            )

        return (
            images,
            "\n".join(matched_names),
            json.dumps(avatar_map, ensure_ascii=False, indent=2),
            len(images),
            _batch_avatars(images),
        )


NODE_CLASS_MAPPINGS = {
    "DMCanvasAvatarLookup": DMCanvasAvatarLookup,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "DMCanvasAvatarLookup": "DM Canvas · @头像索引",
}
