# ADR-0005: OpenAI-compatible API for Open WebUI

Status: ACCEPTED.

**Decision.** Add `GET /v1/models` and `POST /v1/chat/completions` (JSON and server-sent-events streaming) next to the existing `/api/*` routes, in `fab/openai_api.py`. No frontend work. The backend stays independent: Open WebUI is connected later by pointing its OpenAI connection at `http://127.0.0.1:8000/v1`.

**Models.** `fab-kfs` (the built-in KFS, default) and `fab-documents` (all searchable uploaded documents). A document or version is selected with the optional request fields `document_ids` and `version`; the standard `model` field picks the scope.

**Behaviour.** Only the last user message is the question; client `system` messages are ignored (the safety rules and prompts must not be overridable from outside). Every answer still goes through safety, retrieval, guardrails and citation checks. Because the answer is validated as a whole before release, streaming sends the finished, checked answer in chunks; tokens from the model are never streamed unchecked. Citations are appended as a "Sources" list in the message text and also returned in an `x_fab` extension object (status, refusal reason, evidence map).

**Security.** If `FAB_API_KEY` is set the API requires `Authorization: Bearer <key>`. Errors use the OpenAI error shape. The server binds to 127.0.0.1 by default.

**Not done on purpose.** Multi-turn memory (each question stands alone), tool calls, embeddings endpoint, token accounting (usage fields are zero and say so).
