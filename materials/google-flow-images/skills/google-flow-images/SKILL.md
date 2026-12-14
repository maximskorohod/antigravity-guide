---
name: google-flow-images
description: Generate, iterate, and download still images via the Google Flow MCP server (Nano Banana 2.1 / Nano Banana Pro) at 0 credits. Use whenever the user asks to generate images through Google Flow, create consistent image series or character portraits in Flow, run parallel image batches with Flow Agent mode, or download/upscale existing Flow images to 2K. Image-only workflow — never generates video unless explicitly requested.
---

# Google Flow Images

Generate still images directly through the connected `google-flow` MCP server. Image generation in Google Flow costs **0 credits** (including 2K upscales).

## 1. Preflight Check

Before queueing any generation, verify the Flow session:

1. Call `call_mcp_tool` on `google-flow` → `flow_status` (`{"detailed": false}` for a fast check, or `{"detailed": true}` if you need plan/credits info).
2. If the user is not signed in or Chrome/Flow needs attention, tell the user exactly what `flow_status` reported and stop until they fix it.
3. If no project is open — or the user wants a clean workspace — call `flow_new_project` with a short descriptive `title`.

## 2. Choose the Right Tool

Always stay in **image-only** mode. Never set `type: "video"` or pass video-only fields (`duration`, `resolution`, `on_screen_text`, `chain_previous`, `first_frame`, `last_frame`, `first_frame_at`).

| Need | MCP Tool (`google-flow`) | Key Parameters |
| :--- | :--- | :--- |
| **1–3 exact images**, precise prompt control, variants, or `reference_previous` | `flow_generate` | `type: "image"`, `project`, `scenes: [...]` |
| **4–50 images in parallel** (storyboard, carousel, batch) | `flow_agent_images` | `project`, `scenes: [...]`, `aspect_ratio`, optional `references` + `scene_references` |
| **Reusable character / product / mascot** across scenes | `flow_character` | `name`, `describe` (or `image` + `look`), optional `aspect_ratio` |
| **List existing images in the Flow project** | `flow_assets` | `kind: "image"` |
| **Download / 2K upscale existing images** (no regeneration) | `flow_download` | `project`, `assets: [...]` or `collection`, `quality: "original" \| "upscaled"` |

## 3. Parameters Reference (`flow_generate`, `type: "image"`)

- **`project`**: Short local folder name for downloaded images (e.g. `CoffeeShopPosters`).
- **`scenes[].type`**: Always `"image"`.
- **`scenes[].prompt`**: Full **English** prompt. Translate from Russian or any other language into clear, descriptive English: subject, composition/framing, lighting, style/medium, palette, mood, and background details.
- **`scenes[].model`**: Omit to use Flow's default newest Nano Banana (`Nano Banana 2.1`), or pass `"Nano Banana Pro"` if requested.
- **`scenes[].aspect_ratio`**: One of `21:9`, `16:9`, `4:3`, `3:2`, `5:4`, `4:1`, `8:1`, `9:16`, `3:4`, `2:3`, `4:5`, `1:4`, `1:8`, `1:1`.
  - Note: ratios other than `16:9`, `9:16`, `4:3`, `3:4`, `1:1` work only on **Nano Banana 2.1** (the default).
- **`scenes[].variants`**: `1`–`4` outputs per prompt (default `1`).
- **`scenes[].download_quality`**: `"original"` (default, faster) or `"upscaled"` (2K image, free, slower).
- **`scenes[].reference_images`**: Up to 3 items — absolute local file paths or `"asset:<title>"` (from `flow_assets` or `flow_character`).
- **`scenes[].reference_previous`**: `true` on scenes 2+ to inherit the previous scene's exact style, characters, and palette.
- **`scenes[].outfit`**: Override a referenced character's clothing for that scene (max 300 chars) while keeping face, hair, and build locked.
- **`scenes[].max_credits`**: `0` (images are free; setting `0` also guarantees no accidental paid generation).

## 4. Parallel Batches (`flow_agent_images`)

Use `flow_agent_images` when the user wants 4–50 images quickly:
- Pass `references` (`[{ name, image }]`, up to 10) and `scene_references` (one array of reference names per scene) to keep characters/places/objects consistent across the batch.
- Results are saved into a Flow collection `<project>-<job_id>` and downloaded as one ZIP.
- If the ZIP download is interrupted, do **not** regenerate — call `flow_download` with `collection: "<project>-<job_id>"` and `project`.

## 5. Waiting & Delivery

1. `flow_generate` and `flow_agent_images` return `job_ids` immediately.
2. Call `flow_wait` with `{"job_ids": [...]}` repeatedly (each call returns within ~40s) until `finished` is `true`.
3. When finished, present the downloaded local file paths as clickable `file:///` links, plus a brief summary of the generated images (model, aspect ratio, quality).
4. If a user asks to save outputs into a specific workspace folder (e.g. `результаты/`), copy the downloaded files there and link both or the final destination.
