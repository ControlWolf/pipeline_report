# Prompts: refining the report

Short prompts that work well once a draft exists. They work with any assistant, since the rules are in `AGENTS.md`.

- **Coding agent:** paste the prompt as it is.
- **Chat model:** run `python pipeline.py prompt "<the prompt>" --files <the chapters it is about>`, paste the result into the chat, save the reply and run `python pipeline.py apply <reply>`. Only include the sources the task needs (`--sources KEY` or `--no-sources`) to keep the prompt short.

---

- **New source:** "I added `<file>` to `sources/`. Update chapters <n, m> with what is new. Cite it, and list what changed." (Run `python pipeline.py ingest` first.)
- **Fill a gap:** "Resolve the TODOs in chapter <n> from the sources; leave the ones the sources can't answer and say why."
- **Tighten:** "Shorten chapter <n> by about a third without losing facts, decisions or caveats."
- **Restructure:** "Move the <topic> material from chapter <n> into a new section in chapter <m>."
- **Check:** "Check every number and date in chapter <n> against its cited source and list mismatches. Don't change anything yet."
- **Voice:** "Rewrite chapter <n> in the author's voice (STYLE.md). Keep every fact, citation and TODO."
- **Figure (agent):** "Add `<image>` as a figure in section <x.y> with a one-line caption."
- **After my LaTeX edits (agent):** "I edited the LaTeX; sync it back to the Markdown and rebuild." (By hand: `python pipeline.py tex2md`.)
- **Release (agent):** "Build the final PDF and make release <X.Y.Z>." (By hand: `python pipeline.py release X.Y.Z`.)
