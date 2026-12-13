#!/usr/bin/env python3
"""
pipeline.py — Markdown <-> LaTeX -> PDF report pipeline (classic LaTeX, BibTeX, EPS figures).

    Markdown (.md)  ── md2tex ──►  LaTeX (tex/sections/*.tex)  ── pdf ──►  PDF (output/)
          ▲                                  │
          └──────────────── tex2md ◄─────────┘   (hand edits made in .tex flow back to .md)

    pdf (engine = "latex"):  latex -> .dvi -> bibtex -> latex -> dvips -> .ps -> ps2pdf -> .pdf
    figures:                 PNG / JPEG / WebP / GIF / TIFF / BMP / SVG / PDF  ── Inkscape ──►  EPS

The .md files are the version-controlled source of truth. The .tex files are for
editing and fine-tuning. A sync state file (tex/.sync-state.json) records the hash
of both sides at the last sync, so the pipeline never silently overwrites edits:

    md changed, tex untouched   -> md2tex regenerates the .tex
    tex changed, md untouched   -> tex2md rewrites the .md from the .tex
    both changed                -> CONFLICT: nothing is overwritten; resolve by hand
                                   (or use --force in the direction you want)

Commands
    python pipeline.py ingest [--force]   extract the input documents in sources/ (PDF, DOCX, ...)
                                          to text for the LLM, list image-only pages, add a BibTeX
                                          entry per document
    python pipeline.py status [--check]   sync state of every section (--check: exit 1 if
                                          LaTeX edits are not yet synced back to Markdown)
    python pipeline.py md2tex [--force]   Markdown -> LaTeX (skips hand-edited .tex)
    python pipeline.py tex2md [--force]   LaTeX -> Markdown (only sections edited in .tex)
    python pipeline.py figures [--force]  convert images in the figures folder to EPS
    python pipeline.py add-figure IMAGE --into FILE.md [--caption TEXT] [--width 80]
                                          copy an image into the figures folder, convert it
                                          to EPS and append a figure block to FILE.md
    python pipeline.py pdf [--final]      compile tex/ -> output/<name>.pdf
    python pipeline.py build [--final]    md2tex + figures + pdf
    python pipeline.py normalize          rewrite .md files in the canonical form tex2md
                                          produces (once, on new content)
    python pipeline.py style SAMPLE...    measure the author's writing style from their own texts
                                          (PDF, DOCX, MD, ...) into STYLE.md, which the LLM follows
    python pipeline.py prompt "REQUEST"   pack instructions, style, sources and report files into one
                                          prompt for any LLM (chat, local model, API) -> prompts/out/
    python pipeline.py apply REPLY.md     write the files from the LLM's reply back into the report
    python pipeline.py release X.Y.Z      set the version, build the final PDF, commit,
                                          tag vX.Y.Z and create the Conan package

Requirements: Python 3.11+ (or 3.8+ with `pip install tomli`), pandoc 3.x, a TeX
distribution (MiKTeX or TeX Live) with latex, bibtex and dvips, Ghostscript (ps2pdf),
Inkscape 1.x and Pillow (`pip install pillow`) for figures, pypdf (`pip install pypdf`)
for ingesting PDFs
(PyMuPDF, `pip install pymupdf`, extracts cleaner text and is used first), Conan 2 for releases.
Configuration: project.toml next to this script.
"""
import argparse, base64, datetime, glob, hashlib, io, json, os, re, shutil, subprocess, sys, tempfile
try:
    import tomllib                      # Python 3.11+
except ModuleNotFoundError:             # Python 3.8-3.10: pip install tomli
    import tomli as tomllib

ROOT = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.join(ROOT, "pipeline")
FILTER = os.path.join(PIPE, "md2tex.lua")
TPL_MAIN = os.path.join(PIPE, "templates", "main.tex")
TPL_PREAMBLE = os.path.join(PIPE, "templates", "preamble.tex")

MD_READ = "markdown-auto_identifiers"
MD_WRITE = "markdown-grid_tables-multiline_tables-simple_tables-raw_attribute-fenced_divs-bracketed_spans"
SRC_OPEN, SRC_CLOSE = "\u27e6", "\u27e7"   # placeholder brackets for \src{} during tex2md

RASTER_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff", ".bmp")
VECTOR_EXTS = (".svg", ".pdf")
FIG_EXTS = RASTER_EXTS + VECTOR_EXTS + (".eps",)


# ----------------------------------------------------------------- config
def load_config():
    path = os.path.join(ROOT, "project.toml")
    if not os.path.exists(path):
        sys.exit("project.toml not found next to pipeline.py")
    with open(path, "rb") as fh:
        cfg = tomllib.load(fh)
    doc = cfg.setdefault("document", {})
    pkg = cfg.setdefault("package", {})
    paths = cfg.setdefault("paths", {})
    figs = cfg.setdefault("figures", {})
    paths.setdefault("content", ".")
    paths.setdefault("tex", "tex")
    paths.setdefault("output", "output")
    srcs = cfg.setdefault("sources", {})
    srcs.setdefault("folder", "sources")
    srcs.setdefault("extract_to", "sources/_extracted")
    srcs.setdefault("add_to_bibliography", True)
    figs.setdefault("folder", "figures")
    figs.setdefault("inkscape", "")
    figs.setdefault("dpi", 300)
    pkg.setdefault("name", "report")
    pkg.setdefault("version", "0.0.0")
    doc.setdefault("output_name", "report")
    doc.setdefault("engine", "latex")
    if doc["engine"] not in ("latex", "pdflatex"):
        sys.exit('project.toml: engine must be "latex" (DVI -> dvips -> ps2pdf) or "pdflatex"')
    if not cfg.get("parts"):
        sys.exit("project.toml: define at least one [[parts]] block")
    return cfg


def p_content(cfg, *a): return os.path.join(ROOT, cfg["paths"]["content"], *a)
def p_tex(cfg, *a): return os.path.join(ROOT, cfg["paths"]["tex"], *a)
def p_out(cfg, *a): return os.path.join(ROOT, cfg["paths"]["output"], *a)


def sections(cfg):
    """Yield (part_index, part, md_rel, tex_rel, demote) in document order."""
    seen = set()
    for i, part in enumerate(cfg["parts"]):
        demote = part.get("demote", 1 if part.get("title") else 0)
        for pattern in part["files"]:
            for md in sorted(glob.glob(p_content(cfg, pattern))):
                rel = os.path.relpath(md, p_content(cfg)).replace(os.sep, "/")
                if rel in seen:
                    continue
                seen.add(rel)
                tex_rel = "sections/" + rel[:-3] + ".tex"
                yield i, part, rel, tex_rel, demote


def bib_file(cfg):
    b = cfg.get("bibliography", {}).get("file")
    return p_content(cfg, b) if b and os.path.exists(p_content(cfg, b)) else None


# ----------------------------------------------------------------- helpers
def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read().replace("\r\n", "\n")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def digest(path):
    return hashlib.sha256(read(path).encode("utf-8")).hexdigest() if os.path.exists(path) else None


def run(cmd, cwd=ROOT, env=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, errors="replace",
                          env=None if env is None else {**os.environ, **env})


def pandoc(args, text):
    exe = shutil.which("pandoc")
    if not exe:
        sys.exit("pandoc not found on PATH (https://pandoc.org/installing.html)")
    r = subprocess.run([exe] + args, input=text.encode("utf-8"), capture_output=True)
    if r.returncode:
        sys.exit("pandoc failed:\n" + r.stderr.decode("utf-8", "replace"))
    return r.stdout.decode("utf-8").replace("\r\n", "\n")


def state_path(cfg): return p_tex(cfg, ".sync-state.json")


def load_state(cfg):
    p = state_path(cfg)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def save_state(cfg, st):
    write(state_path(cfg), json.dumps(st, indent=2, sort_keys=True) + "\n")


TEX_HEADER = "%% Source: {md}  (synced by pipeline.py — edit freely, then run: python pipeline.py tex2md)\n"


# ----------------------------------------------------------------- conversions
def md_to_tex(md_text, md_rel, demote):
    args = ["-f", MD_READ, "-t", "latex", "--top-level-division=chapter", "--natbib",
            "--wrap=preserve", "--lua-filter", FILTER]
    if demote:
        args.append(f"--shift-heading-level-by={demote}")
    body = pandoc(args, md_text)
    # headings: drop pandoc's \texorpdfstring wrapper (preamble makes \src/\citep PDF-safe)
    body = re.sub(r"^(\\(?:chapter|section|subsection|subsubsection)\*?)\{\\texorpdfstring\{(.*?)\}\{.*\}\}[ \t]*$",
                  r"\1{\2}", body, flags=re.M)
    body = body.replace(",height=\\textheight]", "]")          # pandoc image default; keepaspectratio is set in preamble
    return TEX_HEADER.format(md=md_rel) + "\n" + body.strip() + "\n"


def tex_to_md(tex_text, cfg=None):
    t = re.sub(r"^%%.*\n", "", tex_text)                        # our header line
    t = t.replace("\\begin{todobox}", "\\begin{quote}").replace("\\end{todobox}", "\\end{quote}")
    t = re.sub(r"\\src\{([^}]*)\}", lambda m: SRC_OPEN + m.group(1) + SRC_CLOSE, t)
    t = t.replace("\\TODO{}", "\\textbf{TODO:}")
    t = t.replace(",height=\\textheight]", "]")
    t = t.replace(">{\\raggedright\\arraybackslash}", "")       # pandoc's reader drops leading digits otherwise
    md = pandoc(["-f", "latex", "-t", MD_WRITE, "--wrap=none"], t)
    md = re.sub(SRC_OPEN + r"(.*?)" + SRC_CLOSE, r"[\1]", md)
    md = re.sub(r"<(https?://[^>\s]+)>", r"\1", md)              # \url{} -> bare URL as in source
    md = re.sub(r"(?m)^(#+ .*?) \{#[^\s}]+\}$", r"\1", md)       # drop auto heading ids
    md = re.sub(r"(?m)^(#+ .*?) \{#[^\s}]+ (\.unnumbered)\}$", r"\1 {\2}", md)
    tighten = [r"(?m)^([ \t]*)(-[ \t]+.*)\n\n(?=\1-[ \t]+)",               # LaTeX reader makes lists
               r"(?m)^([ \t]*)(\d+\.[ \t]+.*)\n\n(?=\1\d+\.[ \t]+)"]       # loose: re-tighten them
    for pat in tighten:
        while True:
            new = re.sub(pat, r"\1\2\n", md)
            if new == md:
                break
            md = new
    if cfg is not None:                                            # restore image file extensions
        def ext(m):
            path = m.group(2)
            if not os.path.splitext(path)[1]:
                for e in FIG_EXTS + tuple(x.upper() for x in FIG_EXTS):
                    if os.path.exists(p_content(cfg, path + e)):
                        path += e
                        break
            return m.group(1) + path + m.group(3)
        md = re.sub(r"(!\[[^\]]*\]\()([^)\s]+)(\))", ext, md)
    return md.strip() + "\n"


# ----------------------------------------------------------------- figures -> EPS
def find_inkscape(cfg):
    cand = [cfg["figures"]["inkscape"]] if cfg["figures"]["inkscape"] else []
    cand += [shutil.which("inkscape.com"), shutil.which("inkscape"),
             r"C:\Program Files\Inkscape\bin\inkscape.com", r"C:\Program Files\Inkscape\bin\inkscape.exe",
             "/Applications/Inkscape.app/Contents/MacOS/inkscape"]
    return next((c for c in cand if c and os.path.exists(c)), None)


def figure_sources(cfg):
    """All images anywhere in the content folder (outside tex/ and output/)."""
    skip = (p_tex(cfg), p_out(cfg), os.path.join(ROOT, ".git"), os.path.join(ROOT, cfg["sources"]["folder"]))
    out = []
    for dirpath, dirs, files in os.walk(p_content(cfg)):
        if any(os.path.abspath(dirpath).startswith(os.path.abspath(s)) for s in skip):
            continue
        for f in files:
            if os.path.splitext(f)[1].lower() in RASTER_EXTS + VECTOR_EXTS:
                out.append(os.path.join(dirpath, f))
    return sorted(out)


def raster_to_svg(src, dpi):
    """Wrap a raster image in an SVG so Inkscape can export it without a GUI import dialog."""
    try:
        from PIL import Image
    except ImportError:
        sys.exit("Raster figures need Pillow: pip install pillow")
    im = Image.open(src)
    w, h = im.size
    d = im.info.get("dpi", (dpi, dpi))[0] or dpi
    buf, mime = io.BytesIO(), "image/png"
    if im.format == "JPEG":
        buf.write(open(src, "rb").read()); mime = "image/jpeg"     # keep JPEG data as is
    else:
        if im.mode not in ("RGB", "RGBA", "L", "LA"):
            im = im.convert("RGBA")
        im.save(buf, "PNG")
    data = base64.b64encode(buf.getvalue()).decode()
    wpt, hpt = w * 72.0 / d, h * 72.0 / d
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{wpt:.2f}pt" height="{hpt:.2f}pt" viewBox="0 0 {w} {h}">'
            f'<image width="{w}" height="{h}" preserveAspectRatio="none" '
            f'xlink:href="data:{mime};base64,{data}"/></svg>')


def to_eps(cfg, src, dst, ink):
    ext = os.path.splitext(src)[1].lower()
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if ink:
        tmp = None
        try:
            if ext in RASTER_EXTS:
                fd, tmp = tempfile.mkstemp(suffix=".svg"); os.close(fd)
                write(tmp, raster_to_svg(src, cfg["figures"]["dpi"]))
                inp = tmp
            else:
                inp = src
            r = run([ink, inp, "--export-type=eps", "--export-text-to-path",
                     f"--export-filename={dst}"])
            if r.returncode or not os.path.exists(dst):
                sys.exit(f"Inkscape could not convert {src}:\n{(r.stderr or r.stdout)[-1500:]}")
        finally:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
        return "inkscape"
    if ext in VECTOR_EXTS:
        sys.exit(f"{os.path.basename(src)}: SVG/PDF figures need Inkscape (https://inkscape.org)")
    from PIL import Image                                          # fallback without Inkscape
    im = Image.open(src)
    if im.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", im.size, "white"); im = im.convert("RGBA")
        bg.paste(im, mask=im.split()[-1]); im = bg
    im.convert("RGB").save(dst, "EPS")
    return "pillow"


def cmd_figures(cfg, a, quiet=False):
    """Convert every image under the content folder to tex/eps/<same path>.eps."""
    srcs = figure_sources(cfg)
    todo = []
    for f in srcs:
        if os.path.exists(os.path.splitext(f)[0] + ".eps"):
            continue                                               # a hand-made EPS sits next to it
        rel = os.path.relpath(f, p_content(cfg))
        dst = p_tex(cfg, "eps", os.path.splitext(rel)[0] + ".eps")
        if getattr(a, "force", False) or not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(f):
            todo.append((f, dst))
    if not todo:
        if not quiet:
            print(f"figures: {len(srcs)} image(s), all EPS files up to date.")
        return
    ink = find_inkscape(cfg)
    if not ink:
        print("  warning: Inkscape not found; using Pillow for raster images (set [figures] inkscape in project.toml)")
    for src, dst in todo:
        how = to_eps(cfg, src, dst, ink)
        print(f"  eps  {os.path.relpath(src, ROOT)} -> {os.path.relpath(dst, ROOT)}  ({how})")
    print(f"figures: {len(todo)} converted.")


def cmd_add_figure(cfg, a):
    src = os.path.abspath(a.image)
    if not os.path.exists(src):
        sys.exit(f"{a.image} not found")
    if os.path.splitext(src)[1].lower() not in RASTER_EXTS + VECTOR_EXTS + (".eps",):
        sys.exit("Supported: " + ", ".join(RASTER_EXTS + VECTOR_EXTS + (".eps",)))
    target = p_content(cfg, a.into)
    if not os.path.exists(target):
        sys.exit(f"{a.into} not found (path relative to the content folder)")
    figdir = p_content(cfg, cfg["figures"]["folder"])
    os.makedirs(figdir, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(src))
    dst = os.path.join(figdir, name)
    if os.path.abspath(dst) != src:
        shutil.copy2(src, dst)
        print(f"  copied  {os.path.relpath(dst, ROOT)}")
    rel = os.path.relpath(dst, p_content(cfg)).replace(os.sep, "/")
    caption = a.caption or os.path.splitext(name)[0].replace("_", " ")
    block = f"\n![{caption}]({rel}){{width=\"{a.width}%\"}}\n"
    text = read(target).rstrip("\n") + "\n" + block
    write(target, text)
    print(f"  added   figure block to {a.into}")
    cmd_figures(cfg, argparse.Namespace(force=False))


# ----------------------------------------------------------------- input sources -> text
DOC_PANDOC = (".docx", ".odt", ".rtf", ".epub", ".html", ".htm", ".tex", ".rst", ".org")
DOC_TEXT = (".md", ".txt", ".csv")
DOC_IMAGE = RASTER_EXTS + (".svg",)


def slug(s, n=40):
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    return s[:n].rstrip("_") or "source"


def bib_escape(s):
    return re.sub(r"([#&%$_])", r"\\\1", s.replace("\\", "/")).replace("{", "(").replace("}", ")")


def extract_pdf(path):
    """Return ([page texts], method, metadata dict). PyMuPDF > pdftotext > pypdf (pypdf may split words)."""
    try:
        import pymupdf
        d = pymupdf.open(path)
        meta = d.metadata or {}
        return ([pg.get_text() for pg in d], "pymupdf",
                {"title": (meta.get("title") or "").strip(), "author": (meta.get("author") or "").strip(),
                 "date": meta.get("creationDate") or ""})
    except ImportError:
        pass
    if shutil.which("pdftotext"):
        r = run(["pdftotext", "-enc", "UTF-8", "-layout", path, "-"])
        if r.returncode == 0:
            return r.stdout.split("\f"), "pdftotext", {"title": "", "author": "", "date": ""}
    try:
        from pypdf import PdfReader
        r = PdfReader(path)
        pages = []
        for pg in r.pages:
            try:
                pages.append(pg.extract_text() or "")
            except Exception:
                pages.append("")
        meta = r.metadata or {}
        info = {"title": (meta.get("/Title") or "").strip(), "author": (meta.get("/Author") or "").strip(),
                "date": str(meta.get("/CreationDate") or "")}
        return pages, "pypdf", info
    except ImportError:
        sys.exit("Reading PDFs needs PyMuPDF (best) or pypdf: pip install pymupdf")


def cmd_ingest(cfg, a):
    sc = cfg["sources"]
    src_dir, out_dir = os.path.join(ROOT, sc["folder"]), os.path.join(ROOT, sc["extract_to"])
    if not os.path.isdir(src_dir):
        os.makedirs(src_dir)
        print(f"ingest: created {sc['folder']}/ - put the input documents (PDF, DOCX, notes, images) there.")
        return
    statef = os.path.join(out_dir, ".ingest.json")
    state = json.load(open(statef, encoding="utf-8")) if os.path.exists(statef) else {}
    files = []
    for dirpath, dirs, fs in os.walk(src_dir):
        if os.path.abspath(dirpath).startswith(os.path.abspath(out_dir)):
            continue
        dirs[:] = [d for d in dirs if not d.startswith((".", "_"))]
        files += [os.path.join(dirpath, f) for f in fs if not f.startswith((".", "_")) and f != "README.md"]
    bibp = bib_file(cfg) or (p_content(cfg, cfg["bibliography"]["file"]) if cfg.get("bibliography", {}).get("file") else None)
    bibtext = read(bibp) if bibp and os.path.exists(bibp) else ""
    keys = set(re.findall(r"@\w+\s*\{\s*([^,\s]+)\s*,", bibtext))
    new_bib, rows, n = [], [], 0
    for f in sorted(files):
        rel = os.path.relpath(f, ROOT).replace(os.sep, "/")
        stem = os.path.splitext(os.path.basename(f))[0]
        ext = os.path.splitext(f)[1].lower()
        h = hashlib.sha256(open(f, "rb").read()).hexdigest()
        out = os.path.join(out_dir, slug(stem, 80) + ".md")
        # citation key: existing entry pointing at this file, else a new one
        m = re.search(r"@\w+\s*\{\s*([^,\s]+)\s*,[^@]*?file\s*=\s*\{" + re.escape(rel) + r"\}", bibtext)
        key = m.group(1) if m else None
        rec = state.get(rel, {})
        info = rec.get("info", {})
        if a.force or rec.get("sha") != h or (rec.get("extract") and not os.path.exists(out)):
            pages, method, empty, sparse, kind = [], "", [], [], ""
            if ext == ".pdf":
                pages, method, info = extract_pdf(f)
                kind = f"PDF, {len(pages)} pages"
                empty = [i + 1 for i, p in enumerate(pages) if len(p.strip()) < 25]
                sparse = [i + 1 for i, p in enumerate(pages) if 25 <= len(p.strip()) < 150]
            elif ext in DOC_PANDOC:
                pages, method, kind = [pandoc(["-f", {".htm": "html"}.get(ext, ext[1:]), "-t", "gfm", "--wrap=none", f], "")], "pandoc", ext[1:].upper()
            elif ext in DOC_TEXT:
                pages, method, kind = [read(f)], "copy", ext[1:].upper()
            elif ext == ".pptx":
                try:
                    from pptx import Presentation
                    prs = Presentation(f)
                    pages = ["\n".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in prs.slides]
                    method, kind = "python-pptx", f"PPTX, {len(pages)} slides"
                    empty = [i + 1 for i, p in enumerate(pages) if len(p.strip()) < 25]
                except ImportError:
                    method, kind = "", "PPTX (pip install python-pptx to extract)"
            elif ext in DOC_IMAGE:
                method, kind = "", "image (view it directly)"
            else:
                method, kind = "", f"{ext or 'file'} (not extracted)"
            chars = sum(len(p) for p in pages)
            lines = [f"# {os.path.basename(f)}", "",
                     f"- Source: `{rel}`", f"- Type: {kind}; {chars} characters of text ({method or 'none'})"]
            if info.get("title"):
                lines.append(f"- Document title: {info['title']}")
            if empty:
                lines.append(f"- Pages without a text layer (scans, slides as images): {compress(empty)} "
                             "- read these pages from the original file")
            if sparse:
                lines.append(f"- Pages with very little text (probably figures or image slides): {compress(sparse)} "
                             "- check the original for content in images")
            lines.append("")
            for i, p in enumerate(pages):
                if len(pages) > 1:
                    lines += [f"## {'Slide' if ext == '.pptx' else 'Page'} {i + 1}", ""]
                lines += [p.strip() or "*(no text on this page)*", ""]
            if pages:
                write(out, "\n".join(lines) + "\n")
            state[rel] = {"sha": h, "kind": kind, "chars": chars, "empty": empty, "sparse": sparse, "info": info,
                          "extract": os.path.relpath(out, ROOT).replace(os.sep, "/") if pages else ""}
            n += 1
            print(f"  ingest  {rel}  ({kind})")
        rec = state[rel]
        if not key and sc["add_to_bibliography"] and bibp:
            key = slug(stem, 30)
            while key in keys:
                key += "_"
            keys.add(key)
            title = rec.get("info", {}).get("title") or re.sub(r"[_]+", " ", stem)
            if title.lower() in ("powerpoint presentation", "untitled", "microsoft word - " + stem.lower()):
                title = re.sub(r"[_]+", " ", stem)
            year = re.search(r"(19|20)\d\d", rec.get("info", {}).get("date", "") or "")
            author = rec.get("info", {}).get("author", "")
            new_bib.append("@misc{" + key + ",\n"
                           + (f"  author       = {{{{{bib_escape(author)}}}}},\n" if author else "")
                           + f"  title        = {{{bib_escape(title)}}},\n"
                           + f"  howpublished = {{Input document}},\n"
                           + f"  year         = {{{year.group(0) if year else 'n.d.'}}},\n"
                           + f"  note         = {{Source file: {bib_escape(os.path.basename(f))}}},\n"
                           + f"  file         = {{{rel}}}\n}}\n")
        rows.append((rel, rec.get("kind", ""), rec.get("chars", 0), compress(rec.get("empty", [])), key or "",
                     rec.get("extract", ""), compress(rec.get("sparse", []))))
    for rel in list(state):
        if rel not in {r[0] for r in rows}:
            state.pop(rel)
    if new_bib:
        sep = "" if bibtext.endswith("\n\n") or not bibtext else "\n"
        write(bibp, bibtext + sep + "% ---------------------------------------------------------------- added by pipeline.py ingest\n"
              + "\n".join(new_bib))
        print(f"  bib     {len(new_bib)} new entr{'y' if len(new_bib) == 1 else 'ies'} in {os.path.relpath(bibp, ROOT)}")
    idx = ["# Input sources", "",
           f"Generated by `python pipeline.py ingest` on {datetime.date.today().isoformat()}. "
           "Read the extracted text files; for pages listed as having no text layer, look at the original file.", "",
           "| Source | Type | Text chars | Pages without text | Pages with little text | Cite as | Extracted text |",
           "|---|---|---|---|---|---|---|"]
    idx += [f"| `{r[0]}` | {r[1]} | {r[2]} | {r[3] or '-'} | {r[6] or '-'} | {('[@' + r[4] + ']') if r[4] else '-'} | "
            f"{('`' + r[5] + '`') if r[5] else '-'} |" for r in rows]
    write(os.path.join(out_dir, "INDEX.md"), "\n".join(idx) + "\n")
    write(statef, json.dumps(state, indent=2, sort_keys=True) + "\n")
    print(f"ingest: {len(rows)} source(s), {n} (re)extracted -> {os.path.relpath(os.path.join(out_dir, 'INDEX.md'), ROOT)}")


def compress(nums):
    """[1,2,3,7,9,10] -> '1-3, 7, 9-10'"""
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ", ".join(out)


# ----------------------------------------------------------------- author style profile
STYLE_BEGIN = "<!-- BEGIN MEASURED PROFILE: generated by `python pipeline.py style`; do not edit inside -->"
STYLE_END = "<!-- END MEASURED PROFILE -->"
CONNECTORS = ["thus", "hence", "therefore", "however", "moreover", "furthermore", "in particular", "in contrast",
              "on the other hand", "in fact", "to this end", "note that", "consequently", "as a result",
              "for instance", "for example", "in addition", "additionally", "similarly", "nevertheless",
              "at the same time", "this means that", "in other words", "accordingly", "finally", "firstly",
              "the former", "the latter", "aforementioned", "by virtue of", "in this way", "namely"]
HEDGES = ["may", "might", "could", "likely", "possibly", "typically", "often", "generally", "usually",
          "arguably", "approximately", "roughly", "seems", "appears", "suggests", "potentially"]
LATIN = {"e.g.": r"\be\.g\.", "i.e.": r"\bi\.e\.", "w.r.t.": r"\bw\.r\.t\.", "etc.": r"\betc\.",
         "cf.": r"\bcf\.", "viz.": r"\bviz\.", "et al.": r"\bet al\.", "vs.": r"\bvs\.?\b"}
SPELL = {  # (British, American)
    "our/or": [("behaviour", "behavior"), ("endeavour", "endeavor"), ("colour", "color"), ("favour", "favor"),
               ("honour", "honor"), ("labour", "labor"), ("neighbour", "neighbor"), ("modelling", "modeling"),
               ("modelled", "modeled"), ("travelling", "traveling"), ("labelled", "labeled")],
    "ise/ize": [("realise", "realize"), ("characterise", "characterize"), ("stabilise", "stabilize"),
                ("optimise", "optimize"), ("minimise", "minimize"), ("generalise", "generalize"),
                ("utilise", "utilize"), ("organise", "organize"), ("recognise", "recognize"),
                ("synthesise", "synthesize"), ("parametrise", "parametrize"), ("summarise", "summarize")],
    "yse/yze": [("analyse", "analyze"), ("analysed", "analyzed"), ("analysing", "analyzing")],
    "re/er": [("centre", "center"), ("metre", "meter"), ("fibre", "fiber")],
    "ence/ense": [("defence", "defense"), ("licence", "license")],
}


def sample_text(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        pages, method, _ = extract_pdf(path)
        return "\n".join(pages), method
    if ext in DOC_PANDOC:
        return pandoc(["-f", {".htm": "html"}.get(ext, ext[1:]), "-t", "plain", "--wrap=none", path], ""), "pandoc"
    return read(path), "text"


def prose(text):
    """Keep running prose: fix ligatures and hyphenation, drop equations, figure labels, headings, references."""
    import unicodedata
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    ref = re.compile(r"\b(vol\.|pp\.|no\.\s*\d|IEEE|Proc\.|Conference|Journal|Transactions|arXiv|doi|ISBN)\b|“|”|\(\d{4}\)")
    keep = []
    for line in text.splitlines():
        s = line.strip()
        words = re.findall(r"[A-Za-z][A-Za-z'-]*", s)
        if len(words) < 6 or len(words) < 0.6 * len(s.split()) or ref.search(s):
            keep.append("\n")                                  # paragraph-ish break
            continue
        keep.append(s)
    out = re.sub(r"\((?:\d+\.\d+|[A-Z]?\d+)\)", "", " ".join(keep))   # equation refs
    return re.sub(r"[ \t]+", " ", out)


def split_sentences(text):
    t = text
    for k in ["e.g.", "i.e.", "w.r.t.", "et al.", "etc.", "cf.", "viz.", "vs.", "Fig.", "Figs.", "Eq.", "Sec.",
              "Ch.", "Dr.", "Prof.", "Mr.", "Mrs.", "No.", "pp.", "vol."]:
        t = t.replace(k, k.replace(".", "․"))
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", t)
    return [p.replace("․", ".").strip() for p in parts if len(p.split()) >= 4]


def style_profile(texts):
    full = "\n".join(texts)
    sents = [s for s in split_sentences(full) if 4 <= len(s.split()) <= 120]
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", full)
    lw = [w.lower() for w in words]
    n = max(len(lw), 1)
    per_k = lambda c: round(1000.0 * c / n, 2)
    lens = sorted(len(s.split()) for s in sents) or [0]
    def pct(p): return lens[min(len(lens) - 1, int(p * len(lens)))]
    low = full.lower()
    prof = {
        "words": len(lw), "sentences": len(sents),
        "sentence_length": {"mean": round(sum(lens) / len(lens), 1), "median": pct(0.5), "p10": pct(0.1), "p90": pct(0.9),
                            "share_short_lt12": round(sum(l < 12 for l in lens) / len(lens), 2),
                            "share_long_gt35": round(sum(l > 35 for l in lens) / len(lens), 2)},
        "person_per_1000_words": {"I/me/my": per_k(sum(w in ("i", "me", "my", "mine") for w in lw)),
                                  "we/us/our": per_k(sum(w in ("we", "us", "our", "ours") for w in lw)),
                                  "you/your": per_k(sum(w in ("you", "your") for w in lw))},
        "passive_share_of_sentences": round(sum(bool(re.search(r"\b(is|are|was|were|be|been|being)\s+(\w+ly\s+)?\w+(ed|en)\b", s))
                                                for s in sents) / max(len(sents), 1), 2),
        "contractions_per_1000_words": per_k(len(re.findall(r"\b\w+'(t|s|re|ve|ll|d)\b", low)) - low.count("'s ")),
        "connectors_per_1000_words": {c: per_k(len(re.findall(r"\b" + re.escape(c) + r"\b", low))) for c in CONNECTORS},
        "sentence_openers": {},
        "hedges_per_1000_words": {h: per_k(lw.count(h)) for h in HEDGES},
        "latin_abbreviations_per_1000_words": {k: per_k(len(re.findall(v, full))) for k, v in LATIN.items()},
        "spelling": {},
        "frequent_phrases": [],
        "semicolons_per_1000_words": per_k(full.count(";")),
        "parentheses_per_1000_words": per_k(full.count("(")),
    }
    prof["connectors_per_1000_words"] = {k: v for k, v in sorted(prof["connectors_per_1000_words"].items(),
                                                                  key=lambda x: -x[1]) if v > 0}
    prof["hedges_per_1000_words"] = {k: v for k, v in sorted(prof["hedges_per_1000_words"].items(),
                                                              key=lambda x: -x[1]) if v > 0}
    openers = {}
    for s in sents:
        m = re.match(r"^((?:[A-Z][a-z]+)(?: [a-z]+){0,3}),", s)
        if m:
            openers[m.group(1)] = openers.get(m.group(1), 0) + 1
    def proper(w):    # capitalised mid-sentence and never lower-case: a name, not a connector
        mid = len(re.findall(r"[a-z,] " + re.escape(w) + r"\b", full))
        return mid > 0 and not re.search(r"\b" + re.escape(w.lower()) + r"\b", full)
    openers = {k: v for k, v in openers.items() if " " in k or not proper(k)}
    prof["sentence_openers"] = dict(sorted(openers.items(), key=lambda x: -x[1])[:15])
    for group, pairs in SPELL.items():
        b = sum(len(re.findall(r"\b" + br + r"\w*", low)) for br, _ in pairs)
        a = sum(len(re.findall(r"\b" + am + r"\w*", low)) for _, am in pairs)
        prof["spelling"][group] = {"british": b, "american": a}
    stop = set("the a an of to in and or for is are was were be been by with on as at that this it its from which "
               "these those such than then can also not into we i our".split())
    grams = {}
    for s in sents:
        ws = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]+", s)]
        for k in (3, 4):
            for i in range(len(ws) - k + 1):
                g = ws[i:i + k]
                if g[0] in stop or g[-1] in stop or sum(w in stop for w in g) > k - 2:
                    continue
                grams[" ".join(g)] = grams.get(" ".join(g), 0) + 1
    prof["frequent_phrases"] = [g for g, c in sorted(grams.items(), key=lambda x: -x[1]) if c >= 3][:25]
    # sample passages: 3 consecutive sentences of typical length, no digits or symbols
    med = prof["sentence_length"]["median"]
    samples = []
    for i in range(0, len(sents) - 3, max(1, len(sents) // 40)):
        chunk = sents[i:i + 3]
        txt = " ".join(chunk)
        if "\n" in txt:
            continue
        if (all(abs(len(c.split()) - med) <= 12 for c in chunk) and not re.search(r"[\d=<>^_\\{}|]", txt)
                and all(ord(ch) < 0x250 or ch in "–—’‘“”" for ch in txt)):
            samples.append(txt)
        if len(samples) >= 6:
            break
    prof["sample_passages"] = samples
    return prof


def spelling_verdict(sp):
    tot = lambda g: (sp[g]["british"], sp[g]["american"])
    b_our, a_our = tot("our/or"); b_ize, a_ize = tot("ise/ize")
    if b_our + a_our + b_ize + a_ize < 5:
        return "not enough evidence in the samples"
    if b_our > a_our and a_ize > b_ize:
        return "British with -ize endings (Oxford spelling): behaviour, colour; realize, characterize"
    if b_our >= a_our and b_ize >= a_ize:
        return "British: behaviour, realise, analyse"
    if a_our > b_our and a_ize >= b_ize:
        return "American: behavior, realize, analyze"
    return "mixed; see the counts"


def render_profile(prof, sources):
    sl, pp = prof["sentence_length"], prof["person_per_1000_words"]
    L = [STYLE_BEGIN, "", "## Measured profile", "",
         f"From {', '.join('`' + s + '`' for s in sources)}: {prof['words']} words, {prof['sentences']} sentences.", "",
         "| Feature | Value |", "|---|---|",
         f"| Sentence length (words) | mean {sl['mean']}, median {sl['median']}, 10-90 % range {sl['p10']}-{sl['p90']} |",
         f"| Short (<12) / long (>35) sentences | {int(sl['share_short_lt12'] * 100)} % / {int(sl['share_long_gt35'] * 100)} % |",
         f"| Person (per 1000 words) | I/my {pp['I/me/my']}, we/our {pp['we/us/our']}, you {pp['you/your']} |",
         f"| Sentences with passive voice | about {int(prof['passive_share_of_sentences'] * 100)} % |",
         f"| Contractions (per 1000 words) | {prof['contractions_per_1000_words']} |",
         f"| Semicolons / parentheses (per 1000 words) | {prof['semicolons_per_1000_words']} / {prof['parentheses_per_1000_words']} |",
         f"| Spelling | {spelling_verdict(prof['spelling'])} |",
         "", "**Favourite connectors** (per 1000 words): "
         + ", ".join(f"{k} {v}" for k, v in list(prof["connectors_per_1000_words"].items())[:12]),
         "", "**Typical sentence openers:** " + ", ".join(f"\"{k},\" ({v})" for k, v in prof["sentence_openers"].items()),
         "", "**Latin abbreviations** (per 1000 words): "
         + ", ".join(f"{k} {v}" for k, v in prof["latin_abbreviations_per_1000_words"].items() if v),
         "", "**Hedging words** (per 1000 words): " + ", ".join(f"{k} {v}" for k, v in list(prof["hedges_per_1000_words"].items())[:8]),
         "", "**Recurring phrases:** " + ", ".join(f"\"{p}\"" for p in prof["frequent_phrases"][:20]),
         "", "**Sample passages** (for rhythm, not for reuse):", ""]
    L += [f"> {s}" + "\n" for s in prof["sample_passages"]]
    L += [STYLE_END]
    return "\n".join(L)


STYLE_TEMPLATE = """# Author's voice

Write every draft and edit in this voice. The measured profile below comes from the author's own writing
(`python pipeline.py style <samples>`); the description above it is the qualitative guide.

## Voice in brief

> **TODO:** Describe the voice in 5-10 rules: person (I / we / impersonal), tone, how claims are introduced
> and hedged, how paragraphs are linked, preferred terms, spelling. Let an LLM draft it:
> `python pipeline.py prompt --voice <samples>`, then `python pipeline.py apply <reply>`; or ask your coding agent.

## Do / don't

> **TODO:** Short lists of habits to keep and things the author never does.

{profile}
"""


def cmd_style(cfg, a):
    target = os.path.join(ROOT, cfg.get("style", {}).get("file", "STYLE.md"))
    if a.show:
        print(read(target) if os.path.exists(target) else "No style profile yet: python pipeline.py style <samples>")
        return
    if not a.samples:
        sys.exit("Give one or more samples of your own writing: python pipeline.py style thesis.pdf paper.docx notes.md")
    texts, used = [], []
    for s in a.samples:
        if not os.path.exists(s):
            sys.exit(f"{s} not found")
        raw, method = sample_text(s)
        texts.append(prose(raw))
        used.append(os.path.basename(s))
        print(f"  read  {s}  ({method}, {len(raw.split())} words)")
    prof = style_profile(texts)
    if prof["words"] < 5000:
        print(f"  note: only {prof['words']} words of prose; 20,000+ words give a reliable profile.")
    block = render_profile(prof, used)
    if os.path.exists(target) and STYLE_BEGIN in read(target):
        cur = read(target)
        new = cur[:cur.index(STYLE_BEGIN)] + block + cur[cur.index(STYLE_END) + len(STYLE_END):]
    elif os.path.exists(target):
        new = read(target).rstrip() + "\n\n" + block + "\n"
    else:
        new = STYLE_TEMPLATE.format(profile=block)
    write(target, new)
    write(os.path.join(ROOT, cfg.get("style", {}).get("data", "style/profile.json")),
          json.dumps(dict(prof, sources=used), indent=2, ensure_ascii=False) + "\n")
    print(f"style: measured profile written to {os.path.relpath(target, ROOT)} "
          f"({prof['words']} words, median sentence {prof['sentence_length']['median']} words, "
          f"{spelling_verdict(prof['spelling']).split(':')[0]}).")
    print("       Next: write the 'Voice in brief' and 'Do / don't' sections, by hand or with any LLM:")
    print("       python pipeline.py prompt --voice " + " ".join(a.samples) + "   then   python pipeline.py apply REPLY.md")


# ----------------------------------------------------------------- any LLM: prompt bundles and replies
FILE_MARK = re.compile(r"^=== FILE: (.+?) ===\s*$", re.M)
BIB_MARK = "=== BIBTEX: new entries ==="
END_MARK = "=== END ==="
ANSWER_FORMAT = f"""## How to answer

Return **every file you change, in full** (not a diff), each one introduced by a marker line and wrapped in a
fence of four tildes, like this:

=== FILE: path/to/file.md ===
~~~~markdown
...the complete new content of the file...
~~~~

- Use exactly the paths shown in this prompt. A new chapter gets a new path in the same folder.
- Leave out files you do not change.
- If you used a source that has no BibTeX key yet, add the entries after the files:

{BIB_MARK}
~~~~bibtex
@misc{{key, author = {{...}}, title = {{...}}, year = {{...}}, howpublished = {{\\url{{...}}}}}}
~~~~

- Finish with the line `{END_MARK}`, followed by a short list: what you changed, what is still open (TODOs),
  and any claim you could not verify.
"""


def agent_rules():
    """The writing rules from AGENTS.md (the single source of instructions for every assistant)."""
    p = os.path.join(ROOT, "AGENTS.md")
    if not os.path.exists(p):
        return ""
    t = read(p)
    m = re.search(r"^## Writing rules\s*$(.*?)(?=^## |\Z)", t, re.M | re.S)
    return (m.group(1) if m else t).strip()


def bib_keys(cfg):
    b = bib_file(cfg)
    if not b:
        return []
    out = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)(?=^@|\Z)", read(b), re.S | re.M):
        if m.group(1).lower() in ("comment", "string", "preamble"):
            continue
        f = lambda k: (re.search(k + r"\s*=\s*[{\"](.+?)[}\"]\s*,?\s*$", m.group(3), re.M | re.I) or [None, ""])[1]
        title = re.sub(r"[{}]", "", f("title"))[:110]
        out.append(f"- `{m.group(2)}`: {re.sub(r'[{}]', '', f('author'))[:50]} ({f('year')}). {title}")
    return out


def source_texts(cfg, only=None):
    """[(cite key, path, text)] of the extracted sources, in INDEX order."""
    idx = os.path.join(ROOT, cfg["sources"]["extract_to"], "INDEX.md")
    if not os.path.exists(idx):
        return []
    out = []
    for line in read(idx).splitlines():
        m = re.search(r"\[@([^\]]+)\].*?`([^`]+\.md)`", line)
        if not m:
            continue
        key, path = m.group(1), m.group(2)
        if only and key not in only and not any(o in path for o in only):
            continue
        full = os.path.join(ROOT, path)
        if os.path.exists(full):
            out.append((key, path, read(full)))
    return out


def report_files(cfg, wanted):
    """Report files in document order; `wanted` entries match a path, a folder, a path prefix or a file-name prefix."""
    files = []
    want = [w.replace(os.sep, "/").replace("\\", "/").lstrip("./") for w in (wanted or [])]
    for _, _, md_rel, _, _ in sections(cfg):
        path = os.path.relpath(p_content(cfg, md_rel), ROOT).replace(os.sep, "/")
        if not want or any(path.startswith(w) or os.path.basename(path).startswith(w) for w in want):
            files.append(path)
    if wanted and not files:
        sys.exit(f"No report file matches {' '.join(wanted)}; see `python pipeline.py status` for the list.")
    return files


def fit(chunks, budget):
    """Shorten the largest chunks until the total fits the budget (characters)."""
    total = sum(len(c[2]) for c in chunks)
    if total <= budget or not chunks:
        return chunks, False
    share = max(budget // len(chunks), 2000)
    out = []
    for k, p, t in chunks:
        if len(t) > share:
            t = t[:share] + f"\n\n[... truncated: {len(t) - share} more characters in `{p}`; ask for it if needed ...]\n"
        out.append((k, p, t))
    return out, True


def cmd_prompt(cfg, a):
    cfg_style = os.path.join(ROOT, cfg.get("style", {}).get("file", "STYLE.md"))
    parts = []
    if a.voice:
        if not os.path.exists(cfg_style) or STYLE_BEGIN not in read(cfg_style):
            sys.exit("Run `python pipeline.py style SAMPLE...` first; the voice prompt builds on the measured profile.")
        if not a.request:
            sys.exit("Give the same samples: python pipeline.py prompt --voice thesis.pdf paper.pdf")
        cur = read(cfg_style)
        samples, used = [], 0
        per = max(a.max_chars // max(len(a.request), 1), 20000)
        for s in a.request:
            raw, _ = sample_text(s)
            txt = prose(raw)
            mid = max(0, len(txt) // 2 - per // 2)            # skip front matter: take the middle
            samples.append((os.path.basename(s), s, txt[mid:mid + per]))
        parts += ["# Task", "",
                  "Below are samples of the author's own writing and a measured profile of their style. Write the "
                  "qualitative part of their style guide: the sections **Voice in brief** (5-10 numbered rules: person, "
                  "tone, how claims are introduced and hedged, how sentences and paragraphs are linked, sentence shape, "
                  "tense, spelling, preferred and avoided words, each with short examples from the samples) and "
                  "**Do / don't** (two short lists). Base every rule on evidence in the samples or the profile. The guide "
                  "will be used to write technical reports in this voice, so note what to keep and what belongs only to "
                  "the samples' genre.", "",
                  "Return the whole STYLE.md file: your sections first, then the measured profile block copied unchanged "
                  "(from the BEGIN to the END marker).", "",
                  "# Current STYLE.md", "", "~~~~markdown", cur.strip(), "~~~~", "", "# Writing samples", ""]
        for name, _, t in samples:
            parts += [f"## {name}", "", "~~~~text", t.strip(), "~~~~", ""]
        parts += [ANSWER_FORMAT.replace("path/to/file.md", "STYLE.md")]
    else:
        if not a.request:
            sys.exit('Say what you want: python pipeline.py prompt "Resolve the TODOs in chapter 5"  (or a prompt file)')
        req = " ".join(a.request)
        if len(a.request) == 1 and os.path.isfile(a.request[0]):
            req = read(a.request[0])
            req = req.split("\n---\n", 1)[1] if "\n---\n" in req else req      # drop the usage notes
            if re.search(r"<[a-z][^<>\n]{2,}>", req):
                print("  note: the prompt file still has <placeholders>; fill them in first for a better result.")
        files = report_files(cfg, a.files)
        srcs = [] if a.no_sources else source_texts(cfg, a.sources)
        fixed = sum(len(read(os.path.join(ROOT, f))) for f in files) + 20000
        srcs, cut = fit(srcs, max(a.max_chars - fixed, 10000))
        meta = cfg["document"]
        parts += ["# Task", "", req.strip(), "",
                  "# Context", "",
                  f"You are helping {meta.get('author') or 'the author'} write the report *{meta.get('title', '')}*. "
                  "The report is written in Markdown (pandoc flavour) and typeset with LaTeX. You do not have access to "
                  "the files; everything you need is in this prompt. Follow the rules below exactly.", "",
                  "# Rules", "", agent_rules() or "Cite every fact as [@key]; do not invent facts; mark gaps as TODOs.", ""]
        if os.path.exists(cfg_style):
            parts += ["# The author's voice (STYLE.md)", "", "Write every sentence in this voice.", "",
                      "~~~~markdown", read(cfg_style).strip(), "~~~~", ""]
        keys = bib_keys(cfg)
        if keys:
            parts += ["# Bibliography: cite these keys as [@key]", ""] + keys + [""]
        if srcs:
            parts += ["# Sources (text extracted from the input documents)", "",
                      "Pages without a text layer (slides, figures) are missing from this text; do not guess their content."
                      + (" Some sources are truncated to fit." if cut else ""), ""]
            for k, p, t in srcs:
                parts += [f"## Source [@{k}] ({p})", "", "~~~~text", t.strip(), "~~~~", ""]
        parts += [f"# Current report files ({len(files)})", "",
                  f"In document order. The chapter order is set in project.toml; new files must be listed there.", ""]
        for f in files:
            parts += [f"=== FILE: {f} ===", "~~~~markdown", read(os.path.join(ROOT, f)).strip(), "~~~~", ""]
        parts += [ANSWER_FORMAT]
    text = "\n".join(parts)
    if a.output:
        out = a.output
    else:
        tag = "voice" if a.voice else slug(" ".join(a.request) if not os.path.isfile(a.request[0]) else
                                            os.path.splitext(os.path.basename(a.request[0]))[0], 30)
        out = os.path.join(ROOT, "prompts", "out", datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + tag + ".md")
    write(out, text)
    print(f"prompt: {os.path.relpath(out, ROOT)}  ({len(text):,} characters, about {len(text) // 4:,} tokens)")
    if len(text) // 4 > 120000:
        print("  note: that is long for many models; narrow it with --files, --sources KEY or --no-sources, or --max-chars.")
    print("  Paste it into any LLM, save the whole reply to a file, then: python pipeline.py apply REPLY.md")


def parse_reply(text):
    marks = list(FILE_MARK.finditer(text))
    files = {}
    def unfence(body):
        lines = body.strip("\n").splitlines()
        if lines and re.match(r"^\s*(~{3,}|`{3,})", lines[0]):
            fence = re.match(r"^\s*(~{3,}|`{3,})", lines[0]).group(1)
            lines = lines[1:]
            for i in range(len(lines) - 1, -1, -1):
                if lines[i].strip().startswith(fence[0] * len(fence)) and lines[i].strip().strip(fence[0]) == "":
                    lines = lines[:i]
                    break
        return "\n".join(lines).strip("\n") + "\n"
    stops = [m.start() for m in marks] + [text.find(BIB_MARK) if BIB_MARK in text else len(text),
                                          text.find(END_MARK) if END_MARK in text else len(text), len(text)]
    for m in marks:
        end = min(s for s in stops if s > m.start())
        files[m.group(1).strip().strip("`")] = unfence(text[m.end():end])
    bib = ""
    if BIB_MARK in text:
        start = text.index(BIB_MARK) + len(BIB_MARK)
        end = text.find(END_MARK, start)
        bib = unfence(text[start:end if end > 0 else len(text)])
    return files, bib


def cmd_apply(cfg, a):
    text = read(a.reply)
    files, bib = parse_reply(text)
    if not files and not bib.strip():
        sys.exit("No '=== FILE: path ===' blocks found. The reply must use the format at the end of the prompt.")
    st = load_state(cfg)
    by_path = {os.path.relpath(p_content(cfg, s[2]), ROOT).replace(os.sep, "/"): s for s in sections(cfg)}
    content_root = os.path.relpath(p_content(cfg), ROOT).replace(os.sep, "/")
    style_rel = cfg.get("style", {}).get("file", "STYLE.md")
    plan, problems = [], []
    for path, body in files.items():
        norm = os.path.normpath(path).replace(os.sep, "/")
        if norm.startswith("../") or os.path.isabs(path) or norm.split("/")[0] in ("tex", "sources", "output", "pipeline", ".git"):
            problems.append(f"{path}: outside the report text; skipped")
            continue
        if norm == style_rel:
            cur = read(os.path.join(ROOT, norm)) if os.path.exists(os.path.join(ROOT, norm)) else ""
            if STYLE_BEGIN in cur:              # keep the measured block exactly as measured
                head = re.split(r"<!--\s*BEGIN MEASURED PROFILE", body)[0].rstrip()
                body = head + "\n\n" + cur[cur.index(STYLE_BEGIN):]
            plan.append((norm, body, "style"))
            continue
        if not norm.endswith(".md"):
            problems.append(f"{path}: only Markdown files are applied; skipped")
            continue
        if norm in by_path:
            _, _, md_rel, tex_rel, _ = by_path[norm]
            state = classify(cfg, st, md_rel, tex_rel)[0]
            if state in ("tex-changed", "conflict"):
                problems.append(f"{path}: its LaTeX has edits not yet in the Markdown ({state}); run tex2md first; skipped")
                continue
            plan.append((norm, body, "update"))
        else:
            plan.append((norm, body, "new"))
    for norm, body, kind in plan:
        full = os.path.join(ROOT, norm)
        old = read(full) if os.path.exists(full) else ""
        if old == body:
            print(f"  same     {norm}")
            continue
        o, n = old.splitlines(), body.splitlines()
        import difflib
        d = list(difflib.unified_diff(o, n, lineterm="", n=0))
        add = sum(1 for l in d if l.startswith("+") and not l.startswith("+++"))
        rem = sum(1 for l in d if l.startswith("-") and not l.startswith("---"))
        label = {"update": "update", "new": "NEW", "style": "style"}[kind]
        print(f"  {label:<8} {norm}  (+{add} / -{rem} lines)")
        if not a.dry_run:
            write(full, body)
    new_parts = [norm for norm, _, kind in plan if kind == "new"]
    if bib.strip():
        b = bib_file(cfg)
        if not b:
            problems.append("BibTeX entries given, but the project has no bibliography file; skipped")
        else:
            have = set(re.findall(r"@\w+\s*\{\s*([^,\s]+)", read(b)))
            entries = re.findall(r"@\w+\s*\{.*?(?=^@|\Z)", bib, re.S | re.M)
            fresh = [e.strip() for e in entries if re.match(r"@\w+\s*\{\s*([^,\s]+)", e).group(1) not in have]
            print(f"  bibtex   {len(fresh)} new entr{'y' if len(fresh) == 1 else 'ies'} ({len(entries) - len(fresh)} already present)")
            if fresh and not a.dry_run:
                write(b, read(b).rstrip() + "\n\n" + "\n\n".join(fresh) + "\n")
    for p in problems:
        print("  skipped  " + p)
    if new_parts:
        missing = [p for p in new_parts if p not in {os.path.relpath(p_content(cfg, s[2]), ROOT).replace(os.sep, '/') for s in sections(cfg)}]
        for p in missing:
            print(f"  note: {p} is not listed in [[parts]] in project.toml; add it to include it in the PDF.")
    tail = text.split(END_MARK, 1)[1].strip() if END_MARK in text else ""
    if tail:
        print("\nThe model's notes:\n" + "\n".join("  " + l for l in tail.splitlines()[:30]))
    print("\n" + ("Dry run: nothing written." if a.dry_run else
                  "Applied. Review with `git diff`, then: python pipeline.py normalize && python pipeline.py build"))


# ----------------------------------------------------------------- main.tex
def tex_escape(s):
    return (s.replace("\\", r"\textbackslash{}").replace("&", r"\&").replace("%", r"\%")
             .replace("$", r"\$").replace("#", r"\#").replace("_", r"\_"))


def write_main(cfg, secs):
    doc, pkg = cfg["document"], cfg["package"]
    date = doc.get("date", "auto")
    if date == "auto":
        date = datetime.date.today().strftime("%d %B %Y")
    sub = f"\\vspace{{1ex}}{{\\large {tex_escape(doc['subtitle'])}\\par}}" if doc.get("subtitle") else ""
    notes = "".join(f"{{\\small {tex_escape(n)}\\par}}" for n in doc.get("cover_notes", []))
    bib = cfg.get("bibliography", {})
    bibblock = []
    if bib_file(cfg):
        shutil.copy(bib_file(cfg), p_tex(cfg, "references.bib"))
        if bib.get("title"):
            bibblock.append(f"\\renewcommand{{\\bibname}}{{{tex_escape(bib['title'])}}}")
        if bib.get("cite_all"):
            bibblock.append("\\nocite{*}")
        bibblock += [f"\\bibliographystyle{{{bib.get('style', 'unsrtnat')}}}", "\\bibliography{references}"]
    body, cur, appendix = [], None, False
    for i, part, md_rel, tex_rel, demote in secs:
        if i != cur:
            cur = i
            if part.get("appendix") and not appendix:
                body += bibblock + ["\\appendix"]
                bibblock, appendix = [], True
            if part.get("title"):
                body.append(f"\\chapter{{{tex_escape(part['title'])}}}")
        body.append(f"\\input{{{tex_rel[:-4]}}}")
        if not part.get("title") or part.get("pagebreak_each", False):
            body.append("\\clearpage")
    body += bibblock
    tpl = read(TPL_MAIN)
    for k, v in {"title": tex_escape(doc.get("title", "Untitled")),
                 "subtitleblock": sub,
                 "subtitle": tex_escape(doc.get("subtitle", "")),
                 "author": tex_escape(doc.get("author", "")),
                 "version": tex_escape(str(pkg["version"])),
                 "date": tex_escape(date), "covernotes": notes,
                 "graphicspath": "{eps/}{" + os.path.relpath(p_content(cfg), p_tex(cfg)).replace(os.sep, "/").rstrip("/") + "/}",
                 "body": "\n".join(body)}.items():
        tpl = tpl.replace(f"<<{k}>>", v)
    write(p_tex(cfg, "main.tex"), tpl)
    write(p_tex(cfg, "final.tex"), "% GENERATED: final build (TODO notes removed)\n\\def\\finalmode{}\n\\input{main}\n")
    if not os.path.exists(p_tex(cfg, "preamble.tex")):
        shutil.copy(TPL_PREAMBLE, p_tex(cfg, "preamble.tex"))


# ----------------------------------------------------------------- sync commands
def classify(cfg, st, md_rel, tex_rel):
    md_p, tex_p = p_content(cfg, md_rel), p_tex(cfg, tex_rel)
    rec = st.get(md_rel)
    md_h, tex_h = digest(md_p), digest(tex_p)
    if tex_h is None or rec is None:
        return "new", md_h, tex_h
    md_ch, tex_ch = md_h != rec["md"], tex_h != rec["tex"]
    if md_ch and tex_ch:
        return "conflict", md_h, tex_h
    if md_ch:
        return "md-changed", md_h, tex_h
    if tex_ch:
        return "tex-changed", md_h, tex_h
    return "in-sync", md_h, tex_h


def cmd_status(cfg, a):
    st = load_state(cfg)
    secs = list(sections(cfg))
    hint = {"new": "run md2tex", "md-changed": "run md2tex", "tex-changed": "run tex2md",
            "conflict": "both edited: merge by hand, then --force one way", "in-sync": ""}
    w = max(len(s[2]) for s in secs)
    unsynced = []
    for _, _, md_rel, tex_rel, _ in secs:
        state, _, _ = classify(cfg, st, md_rel, tex_rel)
        if state in ("tex-changed", "conflict"):
            unsynced.append(md_rel)
        if not getattr(a, "check", False) or state in ("tex-changed", "conflict"):
            print(f"  {md_rel:<{w}}  {state:<12} {hint[state]}")
    if not getattr(a, "check", False):
        for md_rel in sorted(set(st) - {s[2] for s in secs}):
            print(f"  {md_rel:<{w}}  orphaned     no longer listed in project.toml")
    if getattr(a, "check", False) and unsynced:
        print("LaTeX edits not yet in the Markdown: run `python pipeline.py tex2md` first.")
        sys.exit(1)


def cmd_md2tex(cfg, a):
    st = load_state(cfg)
    secs = list(sections(cfg))
    n = 0
    for _, _, md_rel, tex_rel, demote in secs:
        state, md_h, tex_h = classify(cfg, st, md_rel, tex_rel)
        if state == "in-sync" and not a.force:
            continue
        if state in ("tex-changed", "conflict") and not a.force:
            print(f"  SKIP {md_rel}: .tex was edited by hand ({state}); run tex2md first or use --force")
            continue
        tex_p = p_tex(cfg, tex_rel)
        write(tex_p, md_to_tex(read(p_content(cfg, md_rel)), md_rel, demote))
        st[md_rel] = {"md": md_h, "tex": digest(tex_p), "tex_file": tex_rel}
        n += 1
        print(f"  md -> tex  {md_rel}")
    for k in set(st) - {s[2] for s in secs}:                   # files dropped from project.toml
        st.pop(k)
    write_main(cfg, secs)
    save_state(cfg, st)
    print(f"md2tex: {n} section(s) regenerated; main.tex updated.")


def cmd_tex2md(cfg, a):
    st = load_state(cfg)
    n = 0
    for _, _, md_rel, tex_rel, _ in sections(cfg):
        state, md_h, tex_h = classify(cfg, st, md_rel, tex_rel)
        if state == "tex-changed" or (state == "conflict" and a.force):
            md_p = p_content(cfg, md_rel)
            write(md_p, tex_to_md(read(p_tex(cfg, tex_rel)), cfg))
            st[md_rel] = {"md": digest(md_p), "tex": tex_h, "tex_file": tex_rel}
            n += 1
            print(f"  tex -> md  {md_rel}")
        elif state == "conflict":
            print(f"  SKIP {md_rel}: both .md and .tex changed; merge by hand or use --force")
    save_state(cfg, st)
    print(f"tex2md: {n} section(s) written back to Markdown.")


def cmd_normalize(cfg, a):
    st = load_state(cfg)
    for _, _, md_rel, tex_rel, demote in sections(cfg):
        md_p = p_content(cfg, md_rel)
        md = tex_to_md(md_to_tex(read(md_p), md_rel, demote), cfg)
        if md != read(md_p):
            write(md_p, md)
            print(f"  normalized {md_rel}")
        st.pop(md_rel, None)   # force regeneration of the .tex
    save_state(cfg, st)
    print("normalize: done; regenerating LaTeX.")
    a.force = False
    cmd_md2tex(cfg, a)


# ----------------------------------------------------------------- compile
def latexmk_ok():
    if not shutil.which("latexmk"):
        return False
    try:   # on Windows/MiKTeX latexmk needs Perl; fall back to plain runs if it can't start
        return subprocess.run(["latexmk", "-v"], capture_output=True).returncode == 0
    except OSError:
        return False


def fail(texdir, job, r):
    log = os.path.join(texdir, "build", f"{job}.log")
    tail = open(log, encoding="utf-8", errors="replace").read()[-4000:] if os.path.exists(log) else (r.stdout + r.stderr)[-4000:]
    errs = [l for l in tail.splitlines() if l.startswith("!") or (":" in l and "error" in l.lower())]
    sys.exit("Build failed. Last errors:\n" + "\n".join(errs[-15:] or tail.splitlines()[-25:]))


def ps_to_pdf(texdir, ps, pdf):
    opts = ["-dPDFSETTINGS=/prepress", "-dEmbedAllFonts=true", "-dAutoRotatePages=/None"]
    if shutil.which("ps2pdf"):
        return run(["ps2pdf"] + opts + [ps, pdf], texdir)
    gs = next((g for g in ("gswin64c", "gswin32c", "gs", "mgs") if shutil.which(g)), None)
    if not gs:
        sys.exit("Neither ps2pdf nor Ghostscript found: install Ghostscript (https://ghostscript.com)")
    return run([gs, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite"] + opts
               + [f"-sOutputFile={pdf}", ps], texdir)


def compile_tex(texdir, engine, job):
    """latex/pdflatex with bibtex and reruns; latexmk when it works, else a fixed sequence."""
    common = ["-interaction=nonstopmode", "-halt-on-error", "-file-line-error"]
    env = {"BIBINPUTS": "." + os.pathsep}           # references.bib sits in tex/; bibtex runs on build/<job>
    if latexmk_ok():
        mode = ["-dvi", "-latex=latex %O %S"] if engine == "latex" else ["-pdf"]
        return run(["latexmk"] + mode + common + ["-bibtex", "-outdir=build", f"{job}.tex"], texdir, env)
    r = run([engine] + common + ["-output-directory=build", f"{job}.tex"], texdir, env)
    if r.returncode:
        return r
    aux = os.path.join(texdir, "build", f"{job}.aux")
    if os.path.exists(aux) and "\\bibdata" in read(aux):
        b = run(["bibtex", f"build/{job}"], texdir, env)
        if b.returncode > 1:                         # 1 = warnings only
            return b
    for _ in range(2):
        r = run([engine] + common + ["-output-directory=build", f"{job}.tex"], texdir, env)
        if r.returncode:
            return r
    return r


def cmd_pdf(cfg, a):
    texdir = p_tex(cfg)
    if not os.path.exists(os.path.join(texdir, "main.tex")):
        sys.exit("tex/main.tex missing: run md2tex first")
    job = "final" if a.final else "main"
    engine = cfg["document"]["engine"]
    if a.final:
        left = [os.path.relpath(f, texdir) for f in glob.glob(os.path.join(texdir, "sections", "**", "*.tex"), recursive=True)
                if "\\TODO{}" in re.sub(r"\\begin\{todobox\}.*?\\end\{todobox\}", "", read(f), flags=re.S)]
        if left:
            print(f"  note: inline TODO markers remain (visible in final PDF) in: {', '.join(sorted(left))}")
    if bib_file(cfg):
        shutil.copy(bib_file(cfg), p_tex(cfg, "references.bib"))
    build = os.path.join(texdir, "build")
    stamp = os.path.join(build, ".engine")
    if os.path.isdir(build) and (not os.path.exists(stamp) or read(stamp).strip() != engine):
        shutil.rmtree(build, ignore_errors=True)                  # engine changed: drop stale aux files
    os.makedirs(build, exist_ok=True)
    write(stamp, engine + "\n")

    if engine == "latex":
        cmd_figures(cfg, argparse.Namespace(force=False), quiet=True)
    r = compile_tex(texdir, engine, job)
    if r.returncode:
        fail(texdir, job, r)
    if engine == "latex":
        # dvips -> PostScript (run in tex/ so relative EPS paths resolve; hyperref writes its
        # PDF outline to build/<job>.out.ps, so build/ goes on dvips' header path)
        r = run(["dvips", "-q", "-o", f"build/{job}.ps", f"build/{job}.dvi"], texdir,
                env={"DVIPSHEADERS": "build" + os.pathsep})
        if r.returncode:
            sys.exit("dvips failed:\n" + (r.stderr or r.stdout)[-2000:])
        r = ps_to_pdf(texdir, f"build/{job}.ps", f"build/{job}.pdf")
        if r.returncode:
            sys.exit("ps2pdf failed:\n" + (r.stderr or r.stdout)[-2000:])

    name = cfg["document"]["output_name"] + ("_final" if a.final else "")
    os.makedirs(p_out(cfg), exist_ok=True)
    dst = p_out(cfg, name + ".pdf")
    try:
        shutil.copy(os.path.join(texdir, "build", f"{job}.pdf"), dst)
    except PermissionError:
        sys.exit(f"Could not write {os.path.relpath(dst, ROOT)}: close it in your PDF viewer and run again.")
    print(f"pdf: wrote {os.path.relpath(dst, ROOT)}  ({engine}{' -> dvips -> ps2pdf' if engine == 'latex' else ''})")


def cmd_build(cfg, a):
    a.force = False
    cmd_md2tex(cfg, a)
    cmd_figures(cfg, a)
    cmd_pdf(cfg, a)


# ----------------------------------------------------------------- release
def cmd_release(cfg, a):
    ver = a.version.lstrip("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+([-+.][0-9A-Za-z.-]+)?", ver):
        sys.exit("version must look like 1.2.3")
    git = shutil.which("git") and os.path.isdir(os.path.join(ROOT, ".git"))
    if git:
        dirty = run(["git", "status", "--porcelain"]).stdout.strip()
        if dirty and not a.allow_dirty:
            sys.exit("Working tree has uncommitted changes; commit them first (or use --allow-dirty).")
    a.check = True
    cmd_status(cfg, a)                                              # refuses if .tex edits are unsynced
    path = os.path.join(ROOT, "project.toml")
    toml = read(path)
    if re.search(r"(?m)^version\s*=", toml):
        toml = re.sub(r'(?m)^version\s*=\s*"[^"]*"', f'version = "{ver}"', toml, count=1)
    else:
        toml = toml.replace("[package]", f'[package]\nversion = "{ver}"', 1)
    write(path, toml)
    cfg = load_config()
    print(f"release: version set to {ver}")
    a.final, a.force = True, False
    cmd_build(cfg, a)
    if git:
        run(["git", "add", "-A"])
        c = run(["git", "commit", "-m", f"Release {ver}"])
        print(c.stdout.strip() or c.stderr.strip())
        t = run(["git", "tag", "-a", f"v{ver}", "-m", f"Release {ver}"])
        if t.returncode:
            sys.exit("git tag failed:\n" + t.stderr)
        print(f"release: tagged v{ver}  (push with: git push && git push --tags)")
    if shutil.which("conan") and not a.no_conan:
        r = subprocess.run(["conan", "create", ".", "--version", ver], cwd=ROOT)
        if r.returncode:
            sys.exit("conan create failed")
        name = cfg["package"]["name"]
        print(f"release: Conan package {name}/{ver} created  (upload with: conan upload {name}/{ver} -r <remote>)")
    elif not a.no_conan:
        print("release: conan not found; skipped the package (pip install conan)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("status"); sp.add_argument("--check", action="store_true")
    for c in ("md2tex", "tex2md", "figures", "ingest"):
        sp = sub.add_parser(c); sp.add_argument("--force", action="store_true")
    for c in ("pdf", "build"):
        sp = sub.add_parser(c); sp.add_argument("--final", action="store_true")
    sub.add_parser("normalize")
    sp = sub.add_parser("add-figure")
    sp.add_argument("image"); sp.add_argument("--into", required=True)
    sp.add_argument("--caption", default=""); sp.add_argument("--width", type=int, default=80)
    sp = sub.add_parser("style")
    sp.add_argument("samples", nargs="*", help="your own writing: PDF, DOCX, ODT, MD, TXT, TeX")
    sp.add_argument("--show", action="store_true", help="print the current STYLE.md")
    sp = sub.add_parser("prompt", help="build a self-contained prompt for any LLM")
    sp.add_argument("request", nargs="*", help="what you want (text or a prompt file); with --voice: your samples")
    sp.add_argument("--files", nargs="+", help="report files to include (path, folder or name prefix; default: all)")
    sp.add_argument("--sources", nargs="+", help="only these sources (cite keys or file-name parts)")
    sp.add_argument("--no-sources", action="store_true", help="leave the source texts out")
    sp.add_argument("--max-chars", type=int, default=400000, help="size budget (default 400000, about 100k tokens)")
    sp.add_argument("--voice", action="store_true", help="ask the LLM to write the qualitative part of STYLE.md")
    sp.add_argument("-o", "--output", help="output file (default prompts/out/<time>.md)")
    sp = sub.add_parser("apply", help="write an LLM reply back into the report")
    sp.add_argument("reply", help="file with the model's whole reply")
    sp.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    sp = sub.add_parser("release")
    sp.add_argument("version"); sp.add_argument("--allow-dirty", action="store_true")
    sp.add_argument("--no-conan", action="store_true")
    a = ap.parse_args()
    cfg = load_config()
    {"status": cmd_status, "md2tex": cmd_md2tex, "tex2md": cmd_tex2md, "pdf": cmd_pdf,
     "build": cmd_build, "normalize": cmd_normalize, "figures": cmd_figures,
     "add-figure": cmd_add_figure, "release": cmd_release, "ingest": cmd_ingest, "style": cmd_style,
            "prompt": cmd_prompt, "apply": cmd_apply}[a.cmd](cfg, a)


if __name__ == "__main__":
    main()
