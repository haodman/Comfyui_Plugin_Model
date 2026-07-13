# ComfyUI DM Canvas

A small ComfyUI node pack for building DM chat context, resolving participant
avatars, editing recommended prompts, and extracting fields from JSON-like VLM
responses.

## Included nodes

- `DM Canvas Chat Input · 简洁版`
- `DM Canvas · @头像索引`
- `DM Canvas · Prompt 选择与编辑`
- `DM Canvas · JSON 字段提取`

## Install

From the `ComfyUI/custom_nodes` directory:

```bash
git clone https://github.com/haodman/Comfyui_Plugin_Model.git dm_canvas_chat_input
cd dm_canvas_chat_input
python -m pip install -r requirements.txt
```

Restart ComfyUI after installation.

## Update and rollback

Update to the latest stable code:

```bash
cd ComfyUI/custom_nodes/dm_canvas_chat_input
git switch main
git pull --ff-only
```

List available versions and temporarily roll back:

```bash
git fetch --tags
git tag --sort=-version:refname
git switch --detach v1.0.0
```

Return to the latest version:

```bash
git switch main
git pull --ff-only
```

For development, create a branch before editing:

```bash
git switch -c feature/my-change
```

## Chat input

- Node: `DM Canvas Chat Input · 简洁版`
- Category: `DM Canvas`
- Visible UI: trigger row, username/content rows, plus button.
- Output text keeps the contract:

```text
trigger: long_press_text | target="真的受不了了"
--------------------------------------------------------
[10000000001]zhangyu (user): "我给你看这个表情包"
[10000000001]zhangyu (user): [image1]
--------------------------------------------------------
```

Outputs:

- `trigger_text`: only the trigger line.
- `context_text`: only the dialogue context block with separators.
- `images`: image list with the real uploaded images.
- `image_count`: number of real uploaded images.
- `image_map`: JSON mapping `image1`, `image2`, etc. to rows and files.
- `vlm_images`: separate chat images carried in one IMAGE batch. Connect this
  single output to a multi-image VLM so it runs once and returns one response.
- `user_names`: unique participant names in first-appearance order. Connect
  this directly to `DM Canvas · @头像索引.user_names`.

## Avatar lookup

Node: `DM Canvas · @头像索引`

Connect `DM Canvas Chat Input.user_names` and choose an avatar-library folder.
The node resolves every participant and returns per-person `avatars`, matched
names, a JSON map, the avatar count, and one non-list `vlm_avatars` IMAGE batch.
Connect `vlm_avatars` to a multi-image VLM so all avatars are analyzed in one
request with one response. A manual list such as `@zhangyu` plus `@keyimin` is
also supported.

If the input contains no `@mention`, the node returns empty names, an empty
mapping, and `avatar_count=0`; its image outputs are silently blocked so image
preview/VLM branches do not receive a fake or zero-sized image. Missing avatar
files are reported as `missing` in `avatar_map` but do not fail the workflow.

The default library is `ComfyUI/input/dm_canvas_avatars`. Supported layouts:

```text
dm_canvas_avatars/
  zhangyu.png
  keyimin/
    avatar.jpg
```

For aliases or custom paths, add an optional `avatars.json`:

```json
{
  "zhangyu": "people/zhangyu-main.png",
  "keyimin": "friends/keyimin/profile.webp"
}
```

## Prompt picker and editor

Node: `DM Canvas · Prompt 选择与编辑`

Connect recommendation content to `recommendations_json`, and connect
the avatar lookup node's `avatar_names` to `user_names`. The node turns
plain text or structured fields into selectable recommendations, supports
editing the selected prompt and inserting available `@username` mentions,
then outputs the final prompt and selected metadata. Selecting a recommendation
uses its default prompt immediately; text edits are committed only after
pressing `确认输出`.

The simplest VLM output is plain text. Separate ideas with a blank line:

```text
💪 强女模式开启
聊天里的好友伸手把开关推到 ON 的位置

🤲 新旧状态对比
左右分屏，左边是昨天的自己，右边是今天充满干劲的自己
```

A single sentence, a one-field JSON object, a list of strings/objects, and the
older numbered `emoji_N/title_N/prompt_N` JSON schema are also accepted.

Outputs: `final_prompt`, `selected_title`, `selected_emoji`, `selected_json`,
and `selected_index`.

## JSON field extractor

Node: `DM Canvas · JSON 字段提取`

Connect any JSON string to `json_text`. Enter either a unique leaf key such as
`final_model_prompt`, or a precise nested path such as
`final_generation_prompt.final_model_prompt`. Array values use bracket indexes,
for example `final_generation_prompt.identity_lock[0].display_name`.

Strict JSON is preferred, but JSON-like VLM text is also accepted. If an
unrelated scalar value is missing quotes, the node treats it as plain text and
continues extracting later valid fields instead of failing the whole workflow.

The node outputs the extracted string value, its resolved full path, whether it
was found, its JSON value type, and a newline-separated list of all available
leaf paths. Objects and arrays are emitted as formatted JSON strings.
