# LUNA Desktop Memory Architecture

## Runtime behavior

- The default backend is local `SemanticMemory` (JSON, Arabic-aware BM25/trigram retrieval). It needs no extra package or model download.
- Chat recall is injected into the system context as **untrusted reference data**, not instructions.
- Automatic learning stores only explicit remember phrases and recognized personal slots. It does not persist the raw chat transcript in the semantic store.
- Daily adaptation stores aggregate message/correction counters and broad style signals, not message text.
- The existing SQLite KnowledgeBase remains the primary explicit fact store and is searched alongside semantic memory.
- Incognito blocks saved-memory recall, new semantic writes, daily signals, and chat-history persistence.

## Optional backends

No optional backend is enabled automatically. Set one variable before launching LUNA:

| `LOKY_MEMORY_BACKEND` | Behavior |
|---|---|
| unset / `default` / `local` | Local semantic memory (recommended default) |
| `vector` | Local FastEmbed + sqlite-vec; requires a manually provisioned ONNX model directory |
| `mem0` | Optional Mem0 adapter; must be configured for a local model/embedder |
| `graphiti` | Optional temporal graph; requires explicit Neo4j configuration |

For vector memory, set `LOKY_VECTOR_EMBED_MODEL_PATH` to an existing local ONNX model directory. No Hugging Face model ID is downloaded automatically. Install optional dependencies only when deliberately enabling an engine:

```powershell
py -m pip install -r requirements-memory-optional.txt
```

The optional backends are not needed on an 8 GB laptop for normal LUNA use. The semantic default remains light and offline.

## User data controls

The Memory Center provides semantic memory search/add/delete, daily adaptation controls, explicit correction learning, export, and a two-step deletion flow. Deletion requires the exact phrase `DELETE <plan-id>`; the preview does not mutate data.

Exports are local JSON files and can contain personal information. Keep them private. This port does not encrypt the new JSON memory stores; do not treat them as encrypted vaults. The existing SQLite KnowledgeBase retains its own current storage behavior.

## Verification status

Automated regression tests are in `tests/test_memory_architecture.py`. They were added but have not been run in a Windows environment in this work session. A Windows smoke test is still required for startup, incognito, Arabic retrieval, export, and deletion.
