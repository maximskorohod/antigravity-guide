# Google Flow Images Rules

- When the user asks to generate images via Google Flow (e.g. «через Google Flow», «из Flow», «картинку в Flow», «Nano Banana в Flow»), use the `google-flow-images` skill and the `google-flow` MCP server directly.
- Always generate **images only** (`type: "image"`, `max_credits: 0`) unless the user explicitly asks for video.
- Translate non-English image prompts into detailed English before passing them to `flow_generate` or `flow_agent_images`.
- Always check session readiness with `flow_status` before queueing, and poll `flow_wait` until `finished: true`.
- Do not redirect Google Flow image requests to ChatCut or other image generators when the user asked for Google Flow.
