# Prompt: first draft from the sources

Use this once the input documents are in `sources/` and you have run `python pipeline.py ingest`. Fill in the parts in angle brackets first. It works in two ways:

- **Coding agent** (Claude Code, Codex, Cursor, Copilot, Gemini CLI, ...): paste the text below the line. The agent reads `AGENTS.md`, the sources and the files itself.
- **Any chat model** (web chat, local model, API): run `python pipeline.py prompt prompts/01_initial_draft.md`, paste the file it writes into the chat, save the whole reply as a file and run `python pipeline.py apply <reply>`. For a long draft, ask for a few chapters per round.

---

Read `AGENTS.md` and every source listed in `sources/_extracted/INDEX.md`. For pages without text or with little text, look at the original pages if you can; otherwise list them as TODOs.

Write a first draft of the report:

- **Topic:** <what the report is about>
- **Purpose and reader:** <who reads it and what decision it supports>
- **Scope:** <in / out>
- **Chapters:** <list the chapters you want, or "propose a structure first and wait for my OK">
- **Up to date until:** <date>. <"Use only the sources" / "also research the web for developments since the sources were written, and add BibTeX entries for what you use">

Put each chapter in its own Markdown file (and, if you can edit files, list them in `[[parts]]` in `project.toml`). Cite every fact with `[@key]`. Mark gaps as TODOs. If you can run commands, build the PDF. Tell me what is missing.
