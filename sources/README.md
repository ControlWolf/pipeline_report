# Input sources

Put the documents the report is based on here: PDFs (presentations, papers, specs), Word or ODT files, RTF/HTML, notes in Markdown or text, slide decks (PPTX) and images. Subfolders are fine.

```
python pipeline.py ingest
```

The `ingest` command:
- **Extracts the text** of every document, page by page, to `_extracted/<name>.md`.
- **Lists them in `_extracted/INDEX.md`.** Pages without a text layer, or with very little text (slides, scans, figures), are flagged so the assistant knows to look at the original page.
- **Adds a BibTeX entry** for each new document, so the report can cite it as `[@key]`.

The documents here are never changed by the pipeline. `_extracted/` is regenerated and not versioned.

Large binaries: PDFs are tracked by git as they are. For many large files, consider Git LFS: `git lfs track "sources/**/*.pdf"`.
