# Manual / measured record: Phase 8 (personal memory)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300 · qwen3:4b-instruct

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M8-01 | Embedding model? | Not downloaded. ADR-009: FTS5 first; the evaluation harness is built, and the decision waits for ≥ 50 owner queries |
| M8-02 | `uv add python-docx` (owner approved) | python-docx 1.2.0 (MIT) and lxml 6.1.3 (BSD) |

## Verified automatically
- **SC-08 (scripted model, real services):**
  - "Remember that I prefer pandas over polars" is saved as a *preference* (source: you) with no approval asked, and the answer carries a card.
  - In a new chat, "What do you remember about me?" puts `[id] I prefer pandas over polars` in the system prompt, and the prompt viewer lists the id.
  - After edit and forget, the memory is no longer in the prompt.
- **Assistant suggestion:** `memory.suggest` creates a *pending* suggestion; nothing is saved until it is accepted (optionally edited).
- **Forget through chat:** `memory.delete` is asked with a preview. Denied: the memory stays. Allowed: it is deleted.
- **Indexing a fixture folder:**
  - indexed: txt, md, py, a real PDF and a Word file (paragraphs and table);
  - skipped: a binary `.txt`;
  - failed with a reason: a damaged PDF and an encrypted PDF;
  - never opened: `.env`, `.jpg` and `node_modules`.
- **Change detection:** a second run re-extracts nothing; one edited file is re-read; a deleted file is removed from the index.
- **Resume:** paused after about 4 of 12 files, with the checkpoint stored. A restart marks the run *paused*; resuming re-reads none of the finished files.
- **Delete-all:**
  - every row and FTS `docsize` row is gone;
  - the deleted words are absent from the FTS data blocks *and* from the raw database and WAL bytes.
- **Latency:** 10,000 memories and 100,000 messages give a worst unified search of 121–186 ms (limit 300 ms) and worst prompt selection of 25–46 ms.
- **Search self-test** (`scripts/eval_memory_search.py --self-test`, synthetic): recall@5 was 0.20 with all-words matching and is 0.85 with the any-word fallback.

## Findings during this phase
1. **Natural questions found nothing:** with AND matching, every word of "which dataframe library do I prefer" had to appear. Search now falls back to any meaningful word, ranked lower.
2. **"memory" alone means RAM** ("how much memory is free?"), so the memory tools need "your/in/from memory", "remember", "forget" or self-description.

## Owner checks
| # | Check | Expected |
|---|---|---|
| M8-03 | In chat: "Remember that I prefer pandas over polars" | A short confirmation and a card "Remembered · Preference: I prefer pandas over polars" with Edit… / Forget |
| M8-04 | New chat: "What do you remember about me?" | It mentions pandas. The prompt viewer (ⓘ) shows the memory with its id |
| M8-05 | Memory page (`Ctrl+8`) → edit the item, then Forget | The changes show at once; the next chat no longer mentions it |
| M8-06 | Permissions → add a folder of your notes; Memory → Documents → Add folder… | Indexing runs in the background (pause/resume work); Search finds words from your PDFs and Word files |
| M8-07 | Memory → Export… | A `.json` and a `.md` file in the folder you chose |
| M8-08 (ADR-009, optional) | Write ≥ 50 real questions with the expected answer word in a JSON file, then run `uv run python scripts/eval_memory_search.py --queries my_queries.json` | A recall@5 figure. Below 0.80, JARVIS will propose a local embedding model (size, RAM and licence first) |
