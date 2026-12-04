# Document context and chat pipeline

The local pipeline reads the Slack folders exactly as downloaded, `data/raw/Sample content/` (Czech) and `data/raw/Sample content_EN/` (English), and also `data/raw/CZ/` and `data/raw/EN/` (or `ENG/`), recursively. It writes one derived index per language to `data/processed/CZ/index.json` and `data/processed/EN/index.json`.

Supported formats are TXT, Markdown, HTML, PDF with a text layer, DOCX, PPTX, XLSX, and CSV. Source documents are never modified. Audio and video are listed in the library for playback without text passages (not transcribed). Images, scanned PDFs, and other unsupported formats are reported as warnings; the prototype does not OCR them. Corrupt files are reported and skipped while other files continue to index.

The index contains extracted passages, normalized search text, source path, heading/page metadata, content hashes, and timestamps. Re-running ingestion skips unchanged documents, replaces changed documents, and removes deleted documents. Use `python manage.py ingest_documents --rebuild` to force a full parse.

`aiml_chat.py` provides deterministic BM25-style passage retrieval, extractive answers, source references, question classification, and simple follow-up context. `conversation_rules.json` holds prioritized, language-aware AIML-inspired response patterns. It uses no LLM, external AI service, embeddings, or network connection.

Run ingestion from the project directory with `make ingest`, or use the **Reindex documents** button in Ask Lea. Keep source and generated data local; `.gitignore` excludes their contents.
