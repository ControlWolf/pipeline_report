# Report pipeline template: Markdown ⇄ LaTeX → PDF (classic LaTeX)

A reusable setup for writing reports from a folder of input documents. You draft and refine the report through prompts with the LLM of your choice (a coding agent, a web chat, a local model or an API), fine-tune it in LaTeX, and publish versioned PDF releases. The Markdown is kept as the version-controlled source.

The output is a standard LaTeX `report`:
- Computer Modern roman type and a minimal cover page
- Table of contents, numbered chapters and sections, lettered appendices
- BibTeX references and EPS figures

## Workflow

```mermaid
flowchart TB
    YOU(["Author"])

    subgraph S1["1 · Input"]
        SRC["<b>sources/</b><br/>PDF · DOCX · PPTX · notes · images"]
        ING["<b>ingest</b><br/>text extraction"]
        EXT["<b>sources/_extracted/</b><br/>page text + INDEX.md"]
    end

    subgraph S2["2 · Write"]
        CL["<b>Any LLM</b><br/>agent: AGENTS.md<br/>chat: prompt → apply"]
        STY["<b>STYLE.md</b><br/>your voice"]
        MD["<b>content/*.md</b><br/>source of truth"]
        BIB["<b>references.bib</b><br/>BibTeX"]
        FIG["<b>content/figures/</b><br/>PNG · JPEG · WebP · SVG"]
    end

    subgraph S3["3 · Typeset"]
        M2T["<b>md2tex</b><br/>pandoc + Lua filter"]
        SEC["<b>tex/sections/*.tex</b><br/>hand-editable"]
        T2M["<b>tex2md</b><br/>sync back"]
        INK["<b>Inkscape</b>"]
        EPS["<b>tex/eps/*.eps</b>"]
        BLD["<b>pdf</b><br/>latex → bibtex → latex<br/>→ dvips → ps2pdf"]
        PDF["<b>output/*.pdf</b><br/>draft · final"]
    end

    subgraph S4["4 · Version and release"]
        GIT["<b>git commit</b><br/>pre-commit: sync check"]
        GH["<b>GitHub</b>"]
        REL["<b>release X.Y.Z</b><br/>tag vX.Y.Z"]
        CON["<b>Conan package</b><br/>doc/name-X.Y.Z.pdf"]
        REM["<b>Conan remote</b>"]
    end

    SRC --> ING --> EXT --> CL
    ING -. "new entries" .-> BIB
    YOU -- "prompts" --> CL
    STY --> CL
    CL --> MD
    YOU -- "edits" --> MD
    YOU -- "edits" --> SEC
    MD --> M2T --> SEC
    SEC --> T2M --> MD
    FIG --> INK --> EPS --> BLD
    SEC --> BLD
    BIB --> BLD
    BLD --> PDF
    MD --> GIT
    GIT --> GH
    GIT --> REL --> CON --> REM
```

1. **Input:** the documents in `sources/` are extracted to text (`ingest`), and each one gets a BibTeX entry.
2. **Write:** an LLM drafts and refines the Markdown from the sources and your prompts, in your voice (`STYLE.md`) and by the rules in `AGENTS.md`. You can also edit it yourself.
3. **Typeset:** the Markdown is converted to LaTeX (`md2tex`). You may edit the LaTeX directly; `tex2md` brings those edits back into the Markdown. Figures go to EPS via Inkscape, and the classic route latex → bibtex → dvips → ps2pdf produces the PDF.
4. **Version and release:** git versions the sources and Markdown; a commit is refused while LaTeX edits are unsynced. `release X.Y.Z` tags the version and packages the final PDF with Conan.

## Requirements

| Tool | Used for |
|---|---|
| Python 3.11+ | The pipeline (3.8–3.10 also works after `pip install tomli`) |
| [pandoc](https://pandoc.org/installing.html) 3.x | Markdown ⇄ LaTeX conversions |
| TeX distribution: `latex`, `bibtex`, `dvips` | [MiKTeX](https://miktex.org) or TeX Live. MiKTeX installs missing packages on first build |
| Ghostscript | `ps2pdf` (or `gswin64c`, used automatically). On MiKTeX, install [Ghostscript](https://ghostscript.com/releases/gsdnld.html) if `ps2pdf` is missing |
| [Inkscape](https://inkscape.org) 1.x | Figures → EPS. Found on PATH or in `C:\Program Files\Inkscape\bin`; or set `[figures] inkscape` |
| Pillow (`pip install pillow`) | Reading raster figures (WebP, PNG, JPEG, …) |
| PyMuPDF (`pip install pymupdf`) | Extracting text from PDFs (`ingest`, `style`). Falls back to `pdftotext`, then pypdf (`pip install pypdf`, may split words) |
| python-pptx (optional) | Extracting text from PPTX sources |
| [Conan](https://conan.io) 2 (`pip install conan`) | Packaging releases |
| git | Version control |
| latexmk (optional) | latex/bibtex reruns if it runs (needs Perl on Windows). Otherwise a fixed latex–bibtex–latex–latex sequence is used |

## Starting a new project

1. Copy this folder, rename it, and run `git init` in it.
2. Run `git config core.hooksPath .githooks` to enable the pre-commit check.
3. Edit `project.toml`: `[package]` name and version, and `[document]` title, subtitle and author.
4. Put the input documents into `sources/` (PDFs, Word files, notes, images).
5. Delete the example chapters in `content/` and the example entries in `content/references.bib`.
6. Get a first draft with `prompts/01_initial_draft.md`, from a coding agent or any chat model (see *Working with an LLM*).
7. Refine with prompts (`prompts/02_refine.md` has examples) or by editing yourself:

```
python pipeline.py ingest       # sources/ -> extracted text + BibTeX entries
python pipeline.py normalize    # once, for Markdown you wrote by hand: canonical form, generates LaTeX
python pipeline.py build        # LaTeX -> figures -> PDF in output/
```

## Input sources and prompting

- **`sources/`** holds the documents the report is based on: PDF, DOCX, ODT, RTF, HTML, MD/TXT, PPTX and images, in subfolders if you like. They are versioned in git and never changed by the pipeline.
- **`python pipeline.py ingest`** extracts the text of each document, page by page, to `sources/_extracted/<name>.md`, and writes an index in `sources/_extracted/INDEX.md`. Only new or changed files are extracted again; `--force` redoes all of them.
  - The index flags pages *without text* and pages *with little text*: slides, scans and figures whose content is in images. The assistant is told to look at those pages in the original.
  - Each new document gets a BibTeX entry (`@misc` with a `file` field), so the report can cite it as `[@key]`. The key is shown in the index.
- **`AGENTS.md`** holds the rules for any assistant:
  - read the sources and edit only the Markdown
  - cite everything and mark gaps as TODOs
  - write in your voice
  - never overwrite your LaTeX edits
  - build and report back
- **`prompts/`** holds a first-draft prompt and short refinement prompts.

### Working with an LLM

The pipeline does not depend on a particular model or vendor. The rules are the same everywhere, but results depend on the model you choose. There are two ways to work.

**A coding agent that can read files and run commands** (for example Claude Code, OpenAI Codex, Cursor, GitHub Copilot or Gemini CLI). Open the folder and paste a prompt from `prompts/`. The agent reads the sources and chapters itself, edits the Markdown and can run the build.
- Many agents read `AGENTS.md` automatically.
- Claude Code reads `CLAUDE.md`, which only points to `AGENTS.md`.
- For any other tool, start with "Read AGENTS.md first."

**Any chat model** (a web chat, a local model or an API call):

```
python pipeline.py prompt "Resolve the TODOs in chapter 5" --files 05
#   -> prompts/out/<time>-resolve_the_todos....md : paste it into the chat
#   save the model's whole reply as reply.md, then
python pipeline.py apply reply.md --dry-run     # see what would change
python pipeline.py apply reply.md               # write it
python pipeline.py normalize && python pipeline.py build
```

- **What `prompt` packs:** one self-contained file with your request, the rules from `AGENTS.md`, `STYLE.md`, the BibTeX keys, the extracted source text and the current report files. It ends with exact instructions for the reply format.
- **What goes in:** `--files` limits which chapters are included (path, folder or name prefix). `--sources KEY` or `--no-sources` limits the sources. `--max-chars` sets the size budget, and long sources are cut to fit. A prompt file such as `prompts/01_initial_draft.md` works in place of the request text.
- **What `apply` writes:** only Markdown files of the report, `STYLE.md` and new BibTeX entries.
  - It never writes into `tex/`, `sources/` or anything outside the project.
  - It skips a chapter whose LaTeX has edits not yet synced back (run `tex2md` first).
  - It keeps the measured block of `STYLE.md` exactly as measured.
  - It prints the model's closing notes (what changed, what is open).
- **Prompt bundles** go to `prompts/out/`, which is not versioned because the bundles contain the source text. Check with your organization before pasting non-public sources into an external service; a local model avoids the question.

### Writing in your own voice

An LLM can write the report so it reads as if you wrote it:

1. Run `python pipeline.py style ~/thesis.pdf ~/papers/*.pdf`. Use your own writing only; the more text, the better.
2. The command measures your style and writes it to `STYLE.md` (readable) and `style/profile.json`:
   - sentence length
   - I / we / passive voice
   - spelling variant (British, American or Oxford)
   - favourite connectors and sentence openers
   - Latin abbreviations, hedging and recurring phrases
   - a few sample passages
3. Add the qualitative rules, the *Voice in brief* and *Do / don't* sections above the measured block, in one of three ways:
   - write them yourself
   - ask a coding agent: *"Read my samples and STYLE.md and write the Voice in brief and Do / don't sections."*
   - with a chat model: run `python pipeline.py prompt --voice ~/thesis.pdf ~/papers/*.pdf`, paste the result, then `python pipeline.py apply reply.md`
4. Every prompt, from an agent or from `pipeline.py prompt`, then carries `STYLE.md`, so drafts and edits follow your voice.

Reruns, for example with new samples, replace only the measured block, so your hand-written rules are kept. The samples themselves don't need to be in the repo. `STYLE.md` and `style/` are versioned.

## Commands

| Command | What it does |
|---|---|
| `python pipeline.py ingest` | Extracts the input documents in `sources/` to text, flags image-only pages, and adds BibTeX entries |
| `python pipeline.py status` | Shows each section as `in-sync`, `md-changed`, `tex-changed` or `conflict` |
| `python pipeline.py md2tex` | Regenerates `.tex` for sections whose `.md` changed. Never overwrites a hand-edited `.tex` |
| `python pipeline.py tex2md` | Writes hand edits made in `.tex` back to the `.md` files |
| `python pipeline.py figures` | Converts every image under `content/` to `tex/eps/<same path>.eps` (only new or changed images; `--force` redoes all) |
| `python pipeline.py add-figure IMG --into FILE.md [--caption TEXT] [--width 80]` | Copies an image into `content/figures/`, converts it to EPS, and appends a figure block to the Markdown file |
| `python pipeline.py pdf [--final]` | Compiles the draft PDF, or with `--final` the final one (TODO notes removed; leftover inline TODO markers are listed) |
| `python pipeline.py build [--final]` | `md2tex` + `figures` + `pdf` |
| `python pipeline.py normalize` | Rewrites the `.md` files in the form `tex2md` produces, so later round trips give minimal diffs |
| `python pipeline.py style SAMPLE... [--show]` | Measures your writing style from your own texts (PDF, DOCX, MD, TXT) into `STYLE.md`, which the LLM follows; see *Writing in your own voice* |
| `python pipeline.py prompt REQUEST [--files ...] [--sources ...] [--no-sources] [--voice]` | Builds one self-contained prompt for any chat model; see *Working with an LLM* |
| `python pipeline.py apply REPLY.md [--dry-run]` | Writes the files from the model's reply back into the report |
| `python pipeline.py release X.Y.Z` | Makes a release: sets the version, builds the final PDF, commits, tags `vX.Y.Z` and runs `conan create` |
| `md2tex --force` / `tex2md --force` | Overwrites in that direction even if the other side changed |

## Editing workflow and version control

The `.md` files, `content/references.bib`, `content/figures/`, `project.toml` and `tex/preamble.tex` are versioned. Everything else in `tex/` and `output/` is generated (see `.gitignore`).

**Editing in Markdown:** edit `content/*.md`, then run `python pipeline.py build`.

**Editing in LaTeX:**
1. Edit `tex/sections/*.tex` and compile with `python pipeline.py pdf`.
2. Run `python pipeline.py tex2md` to write the changes back to the matching `.md` files.
3. Check with `git diff`, then commit.

The pre-commit hook refuses a commit while LaTeX edits are still unsynced.

**How the sync protects your work:** `tex/.sync-state.json` records a hash of both sides at the last sync.

| Situation | md2tex | tex2md |
|---|---|---|
| Only `.md` changed | regenerates `.tex` | does nothing |
| Only `.tex` changed | **skips** (warns) | writes `.md` |
| Both changed | **skips** (conflict) | **skips** (conflict) |

To resolve a conflict, copy the changes you want to keep into one side, then run `--force` in that direction.

To connect a remote and push:

```
git remote add origin https://github.com/<user>/<repo>.git
git push -u origin main --tags
```

## Releases with Conan

```
python pipeline.py release 1.0.0      # version -> final PDF -> commit -> tag v1.0.0 -> conan create
git push && git push --tags
conan upload <name>/1.0.0 -r <remote> # to your Conan remote (e.g. Artifactory, GitLab, a conan_server)
```

`conanfile.py` takes the name and version from `[package]` in `project.toml`. It rebuilds the PDF **from the Markdown sources** inside the Conan cache, so a release always matches the committed sources, and packages `doc/<output_name>-<version>.pdf`. Add `-o "&:with_draft=True"` to also package the draft.

The build uses the TeX, pandoc and Inkscape installed on the machine.

To fetch a released PDF elsewhere:

```
conan install --requires=<name>/1.0.0 --deployer=direct_deploy --deployer-folder=release
```

The PDF lands in `release/direct_deploy/<name>/doc/`.

## Markdown conventions

| Write in Markdown | Becomes in LaTeX |
|---|---|
| `# Title` / `## Sub` / `### Sub-sub` | `\chapter` / `\section` / `\subsection`, numbered by LaTeX (shifted one level down in parts with a `title`) |
| `# Preface {.unnumbered}` | `\chapter*{Preface}` plus a contents entry |
| `**bold**`, `*italic*`, `` `code` `` | `\textbf`, `\emph`, `\texttt` |
| `[text](https://…)`, bare `https://…` | `\href`, `\url` |
| `[@key]`, `[@a; @b]`, `@key` | `\citep{key}`, `\citep{a,b}`, `\citet{key}`: numbered BibTeX citations |
| `> **TODO:** …` | `todobox` environment: framed note in drafts, removed in final |
| `**TODO:**` inside a table or list | `\TODO{}`: boxed marker. Stays visible in final; `pdf --final` warns |
| Pipe tables | Booktabs `longtable` with column widths from content length |
| `$…$`, `$$…$$` | Inline / display math |
| `![Caption](figures/x.webp){width="80%"}` | Figure with caption, `\includegraphics{figures/x}`, which picks `tex/eps/figures/x.eps` |

Don't type numbers into headings: LaTeX numbers chapters, sections and subsections, and letters the appendices. Mark a heading `{.unnumbered}` to leave it unnumbered (e.g. an executive summary or preface).

## Figures

- Put images anywhere under `content/`, usually `content/figures/`, or use `add-figure`.
- Paths in Markdown are relative to `content/`. Supported formats: PNG, JPEG, WebP, GIF, TIFF, BMP, SVG, PDF.
- **How the conversion works:** raster images are embedded in a small SVG wrapper, which Inkscape exports as EPS. This avoids Inkscape's import dialog and also covers WebP, which Inkscape can't open directly. SVG and PDF are converted directly and stay vector.
- **Print size:** a raster image's DPI metadata sets its natural print size (default `[figures] dpi = 300`). The `width` in Markdown scales it in the document.
- **Hand-made EPS:** an `.eps` placed next to the source image is used as is, with no conversion.
- **Without Inkscape:** raster images fall back to Pillow's EPS writer (with a warning); SVG and PDF then need Inkscape.

## Bibliography

- **Entries:** go in `content/references.bib`; cite them with `[@key]`.
- **Settings:** in `[bibliography]` in `project.toml`:
  - `style`: `unsrtnat` numbers references in order of citation; `plainnat` sorts them alphabetically.
  - `title`: the heading of the bibliography chapter.
  - `cite_all = true`: lists every entry, cited or not.
- **Placement:** the bibliography comes after the main chapters, before the appendices.
- **Encoding:** classic BibTeX is 8-bit, so write accents as LaTeX in the `.bib` file (`{\'e}`, `{\"o}`) and `--` for en dashes.

## What goes where

| File | Owner | Edit? |
|---|---|---|
| `project.toml` | you | Metadata, version, section order, sources, bibliography and figure settings |
| `sources/` | you | Input documents (versioned, never modified) |
| `sources/_extracted/` | pipeline | Extracted text and `INDEX.md` (regenerated, not versioned) |
| `AGENTS.md`, `prompts/` | you | Instructions and prompts for any LLM (`CLAUDE.md` only points to `AGENTS.md`) |
| `STYLE.md`, `style/` | you / `style` | Your writing voice |
| `prompts/out/` | `prompt` | Prompt bundles for chat models (not versioned) |
| `content/**/*.md` | you | Source text (versioned) |
| `content/references.bib` | you | BibTeX database (versioned) |
| `content/figures/` | you | Source images (versioned) |
| `tex/sections/**/*.tex` | pipeline + you | Yes: synced back with `tex2md` (not versioned) |
| `tex/preamble.tex` | you | Packages and style (versioned). Created once from `pipeline/templates/preamble.tex` |
| `tex/main.tex`, `tex/final.tex`, `tex/references.bib`, `tex/eps/` | pipeline | No: regenerated |
| `pipeline/templates/main.tex` | template | Document skeleton: class, cover page, contents |
| `pipeline/md2tex.lua` | template | Conversion rules |
| `conanfile.py` | template | Release packaging |
| `.githooks/pre-commit` | template | Blocks commits with unsynced LaTeX edits |
| `output/*.pdf` | pipeline | No: rebuild instead |

## Editing LaTeX so it syncs back cleanly

`tex2md` uses pandoc's LaTeX reader, so anything with a Markdown equivalent survives:
- text, headings, emphasis, lists and links
- citations, `\src{}` tags and `todobox` notes
- tables in the generated `longtable` form
- math and figures

Things that don't survive:
- Layout-only commands (`\vspace`, `\newpage`, custom macros) are dropped in Markdown. Put layout into `tex/preamble.tex`.
- Keep tables in the generated form (one row per line, `&` separators, `\\` line ends).

Always check `git diff` after `tex2md`.

## Customising the look

- **Packages and style:** `tex/preamble.tex` (per project) or `pipeline/templates/preamble.tex` (default for new projects).
- **Class options, cover page:** `pipeline/templates/main.tex` (e.g. `12pt`, `twoside`, `openright`).
- **Fonts:** Computer Modern roman by default (via `lmodern`). For another classic font, replace `\usepackage{lmodern}` in `tex/preamble.tex`, e.g. `\usepackage{mathptmx}` for Times.
