# Prompts: refining the report

Short prompts that work well once a draft exists. Claude follows `CLAUDE.md`, so they can stay brief.

- **New source:** "I added `<file>` to `sources/`. Ingest it and update chapters <n, m> with what is new. Cite it, and list what changed."
- **Fill a gap:** "Resolve the TODOs in chapter <n> from the sources; leave the ones the sources can't answer and say why."
- **Tighten:** "Shorten chapter <n> by about a third without losing facts, decisions or caveats."
- **Restructure:** "Move the <topic> material from chapter <n> into a new section in chapter <m>."
- **Check:** "Check every number and date in chapter <n> against its cited source and list mismatches. Don't change anything yet."
- **Figure:** "Add `<image>` as a figure in section <x.y> with a one-line caption."
- **After my LaTeX edits:** "I edited the LaTeX; sync it back to the Markdown and rebuild."
- **Release:** "Build the final PDF and make release <X.Y.Z>."
