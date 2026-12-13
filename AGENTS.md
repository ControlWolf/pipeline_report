# Working on this report (instructions for AI assistants)

This repository is a report written in Markdown and published as a classic-LaTeX PDF. The author refines it with prompts, using whichever LLM or coding agent they prefer. Read this file before changing anything.

These rules apply to every assistant. A coding agent that can read files and run commands follows the whole file. A chat model without file access gets the rules, the style guide, the sources and the report files inside a prompt built by `python pipeline.py prompt`, and answers in the format given at the end of that prompt.

## Where things are

| Path | What it is |
|---|---|
| `project.toml` | Metadata, chapter order (`[[parts]]`), bibliography and figure settings |
| `sources/` | **Input documents**, the initial context (PDF, DOCX, notes, images). Never edit or delete them |
| `sources/_extracted/` | Text extracted from the sources by `python pipeline.py ingest`; `INDEX.md` lists them |
| Markdown files listed in `[[parts]]` | **The report text: the source of truth.** Edit these |
| BibTeX file in `[bibliography] file` | All references; cite as `[@key]` |
| `figures/` (inside the content root) | Source images for the report |
| `tex/sections/` | Generated LaTeX. The author may hand-edit it; never overwrite their edits |
| `tex/preamble.tex` | Style; change it only when asked |
| `output/` | Built PDFs |

## Workflow

1. **New or changed sources:** run `python pipeline.py ingest`, then read `sources/_extracted/INDEX.md` and the extracted text files.
   - For pages listed as *without text* or *with little text* (slides, scans, figures), open the original file and look at those pages. The extracted text alone misses what is in the images.
2. **Before editing:** run `python pipeline.py status`. If any section is `tex-changed` or `conflict`, the author edited the LaTeX. Run `python pipeline.py tex2md` first (for a conflict, ask the author), so their edits are in the Markdown before you change it.
3. **Edit the Markdown**, never the generated LaTeX, unless the author asks for a LaTeX-only change.
4. **Build and check:** run `python pipeline.py build`. Fix any LaTeX or BibTeX error you caused. Look at the PDF if layout matters.
5. **Report back briefly:** what changed, in which files, and what is still open (TODOs, gaps, unverified claims).
6. **Do not commit, tag, release or upload** unless the author asks. A release is `python pipeline.py release X.Y.Z`.

## Writing rules

- **Ground every fact in a source:** cite it as `[@key]`. Keys are listed in `sources/_extracted/INDEX.md` (input documents) and the BibTeX file.
  - For a new web source, add a BibTeX entry: `@misc` with `author`, `title`, `year`, `month`, and `howpublished = {\url{...}}`.
  - Don't put an at-sign in a BibTeX comment; BibTeX reads it as an entry.
- **Don't invent facts, numbers, names or dates.** Mark your own reading as *(inferred)*. Where something is missing, write a TODO: `> **TODO:** what is missing and where to get it`.
- **Headings:** `#` = chapter, `##` = section, `###` = subsection. No hand-typed numbers; LaTeX numbers them. Use `{.unnumbered}` for a preface or executive summary.
- **Supported Markdown only:** paragraphs, lists, pipe tables, `**bold**`, `*italic*`, `` `code` ``, links, `$math$`, citations, and figures as `![Caption](figures/name.ext){width="70%"}`. No raw HTML, no grid tables.
- **Figures:** put the image file in `figures/` and reference it. The build converts it to EPS with Inkscape. Never reference images in `sources/` directly: copy the ones you need into `figures/`, or use `python pipeline.py add-figure`.
- **Style:** write in the author's voice. If `STYLE.md` exists, read it before writing and follow it: the
  "Voice in brief" and "Do / don't" sections are the rules, and the measured profile (sentence length, person,
  connectors, spelling) is the target. Imitate the voice, never copy sentences from the samples. If there is no
  `STYLE.md`: plain, precise technical English, short paragraphs, tables for comparisons, no marketing language.
- **Setting up the style:** when the author asks, run `python pipeline.py style <their own writing>` (thesis,
  papers, reports: PDF, DOCX, MD, TXT). It writes the measured profile into `STYLE.md` and `style/profile.json`.
  Then read samples of their text and write or update the "Voice in brief" and "Do / don't" sections above the
  profile. Reruns replace only the measured block; the sections you wrote are kept. Keep the sample files out of
  the repo unless the author wants them in.
- **Keep the author's structure and wording** unless asked to change them. Make the smallest edit that does the job.

## Commands

```
python pipeline.py ingest            # sources/ -> sources/_extracted/*.md (+ BibTeX entries)
python pipeline.py status            # sync state Markdown <-> LaTeX
python pipeline.py tex2md            # bring the author's LaTeX edits into the Markdown
python pipeline.py build [--final]   # Markdown -> LaTeX -> figures (EPS) -> PDF
python pipeline.py add-figure IMG --into FILE.md --caption "..."
python pipeline.py style SAMPLE...  # measure the author's style into STYLE.md (--show prints it)
python pipeline.py prompt "REQUEST"  # one self-contained prompt for a chat model -> prompts/out/
python pipeline.py apply REPLY.md    # write that model's reply back into the report
```
