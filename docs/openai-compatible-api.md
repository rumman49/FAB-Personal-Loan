# OpenAI-compatible API (for Open WebUI, later)

Status: IMPLEMENTED and tested with a fake model (`tests/test_ingest_and_openai.py`). NOT yet tried with Open WebUI itself. See ADR-0005.
The backend stays independent; nothing in the frontend was changed for this.

## Start the backend

```
.venv\Scripts\python.exe -m fab.cli serve          # http://127.0.0.1:8000
set FAB_API_KEY=choose-a-long-random-key            # optional; if set, every /v1 call needs it
```

## Connect Open WebUI (when you are ready)

1. Admin settings -> Connections -> OpenAI API -> add a connection.
2. URL: `http://127.0.0.1:8000/v1` (use `http://host.docker.internal:8000/v1` if Open WebUI runs in Docker).
3. API key: the value of `FAB_API_KEY` (any text if you did not set one).
4. Two models appear: `fab-kfs` and `fab-documents`.
5. In Open WebUI settings turn OFF automatic title, tag and follow-up generation, or set their task model to a different model. Those helper
   prompts start with `### Task:`; this API recognises them and answers with a fixed sentence without calling the model, but they would still
   clutter the chat.

## Models

| model | searches | notes |
|---|---|---|
| `fab-kfs` | the built-in FAB Key Facts Statement | default scope; `document_ids` is rejected |
| `fab-documents` | uploaded documents | all searchable uploaded documents, or only the ids in `document_ids` |

## `GET /v1/models`
Returns `{"object": "list", "data": [{"id": "fab-kfs", "object": "model", ...}, ...]}`.

## `POST /v1/chat/completions`

```json
{
  "model": "fab-documents",
  "messages": [{"role": "user", "content": "What is the annual fee for the Gold card?"}],
  "stream": false,
  "document_ids": ["acme-card-terms-2-0-1a2b3c4d"],
  "version": "2.0",
  "effective_on": "2026-06-01"
}
```

- The last message must be a `user` message. It is the question (max 500 characters). Earlier user/assistant messages (at most the last 6) are only used to understand a follow-up.
- `system` messages from the client are ignored on purpose: the safety rules and prompts cannot be overridden from outside.
- `document_ids`, `version` and `effective_on` are extras (standard clients simply do not send them). `version` searches only that version; `effective_on` (YYYY-MM-DD or YYYY-MM) searches the version in force on that date. Both are HARD filters.
- Standard fields such as `temperature`, `max_tokens`, `user` are accepted and ignored.

Response (JSON):

```json
{
  "id": "chatcmpl-...", "object": "chat.completion", "created": 1764000000, "model": "fab-documents",
  "choices": [{"index": 0, "message": {"role": "assistant", "content": "...answer...\nSource: Acme Card Terms, 2.0, Section 1: Fees, table row 2 (Annual fee)"}, "finish_reason": "stop"}],
  "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
  "x_fab": {"status": "ANSWERED", "refusal_reason": null, "citations": [...], "evidence": [...], "notice": "...", "facts_status": "NO_FACT_TABLE", "seconds": 1.4, "scope": "documents"}
}
```

`usage` is zero because tokens are not counted here. `x_fab.status` is the pipeline status (ANSWERED, NOT_STATED, NOT_COVERED, SAFETY, REFUSED, OUT_OF_SCOPE, GUARDRAIL_BLOCKED, CITATION_BLOCKED, LLM_UNAVAILABLE, ...);
`citations[].locator` is the readable place (page for PDFs; "Sheet Fees, table row 2 (Cheque book)" or "Section 2: Fees" for other formats) and `citations[].quote` the supporting text;
`evidence[]` maps each `[n]` marker in the answer to its page or locator, document, version and whether the text was read by OCR.

### Streaming (`"stream": true`)
Server-sent events in the OpenAI chunk format, ending with `data: [DONE]`. The answer is checked as a whole before release, so the **finished, checked answer** is sent in small pieces; tokens from the model are never streamed unchecked. `x_fab` is on the last chunk.

### Errors (OpenAI shape)
`{"error": {"message": "...", "type": "invalid_request_error", "param": "model", "code": "model_not_found"}}`

| HTTP | code | when |
|---|---|---|
| 401 | `invalid_api_key` | `FAB_API_KEY` is set and the bearer key is missing or wrong |
| 404 | `model_not_found` | unknown model |
| 400 | `invalid_messages` / `invalid_question` / `invalid_request` / `no_documents` | no user question, too long, `document_ids` with `fab-kfs`, no searchable uploaded documents |
| 400/404/409 | library codes | unknown document id, document still processing (`still_processing`), mixed scope |
| 503 | `assistant_not_ready` | the assistant is still starting |

## Not provided on purpose
Multi-turn memory beyond the 6 context turns, tool calls, an embeddings endpoint, token accounting, per-document models.
Keep the server on 127.0.0.1; set `FAB_API_KEY` and add TLS and real authentication before exposing it beyond this machine.
