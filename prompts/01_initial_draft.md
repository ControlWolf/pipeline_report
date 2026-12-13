# Prompt: first draft from the sources

Copy this prompt to Claude (in Claude Code, or in a chat that can reach this folder) once the input documents are in `sources/`. Fill in the parts in angle brackets first.

---

Read `CLAUDE.md`, then run `python pipeline.py ingest` and read every source listed in `sources/_extracted/INDEX.md`. For pages without text or with little text, look at the original pages.

Write a first draft of the report:

- **Topic:** <what the report is about>
- **Purpose and reader:** <who reads it and what decision it supports>
- **Scope:** <in / out>
- **Chapters:** <list the chapters you want, or "propose a structure first and wait for my OK">
- **Up to date until:** <date>. <"Use only the sources" / "also research the web for developments since the sources were written, and add BibTeX entries for what you use">

Put each chapter in its own Markdown file and list the files in `[[parts]]` in `project.toml`. Cite every fact with `[@key]`. Mark gaps as TODOs. Build the PDF and tell me what is missing.
