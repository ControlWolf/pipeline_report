"""
conanfile.py — package the report as a versioned Conan release.

    conan create .                       # build the final PDF from the Markdown and package it
    conan create . --version 1.2.0       # override the version from project.toml
    conan upload <name>/<version> -r <remote>

    # get a released PDF somewhere else:
    conan install --requires=<name>/<version> --deployer=direct_deploy --deployer-folder=release

Name and version come from [package] in project.toml (`python pipeline.py release X.Y.Z`
sets the version, builds, tags and runs `conan create` in one go).

The package is built from the Markdown sources only (the version-controlled truth): the
generated LaTeX, build files and PDFs in the working copy are not exported. The build needs
the same tools as a local build (pandoc, latex/bibtex/dvips, Ghostscript, Inkscape, Pillow);
they are taken from the system, not from Conan.

Package layout:
    doc/<output_name>-<version>.pdf          final PDF (TODO notes removed)
    doc/<output_name>-<version>-draft.pdf    draft PDF (only with -o "&:with_draft=True")
"""
import os
import subprocess
import sys

from conan import ConanFile
from conan.errors import ConanInvalidConfiguration
from conan.tools.files import copy

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


def _project(folder):
    with open(os.path.join(folder, "project.toml"), "rb") as fh:
        return tomllib.load(fh)


class ReportConan(ConanFile):
    package_type = "unknown"
    description = "PDF report built from Markdown with the md -> LaTeX -> PDF pipeline"
    options = {"with_draft": [True, False]}
    default_options = {"with_draft": False}
    no_copy_source = False

    def set_name(self):
        self.name = self.name or _project(self.recipe_folder)["package"]["name"]

    def set_version(self):
        self.version = self.version or str(_project(self.recipe_folder)["package"]["version"])

    def export_sources(self):
        # Markdown, figures, bibliography, configuration, pipeline code and the LaTeX style.
        # Generated LaTeX, build artefacts, PDFs and the input sources stay out: the release is
        # rebuilt from the Markdown, which already carries everything taken from the sources.
        copy(self, "*", src=self.recipe_folder, dst=self.export_sources_folder,
             excludes=[".git/*", ".git", "output/*", "tex/*", "sources/*", "prompts/out/*", "__pycache__/*", "*.pyc",
                       "conanfile.py", "build/*", "CMakeUserPresets.json"])
        copy(self, "preamble.tex", src=os.path.join(self.recipe_folder, "tex"),
             dst=os.path.join(self.export_sources_folder, "tex"))

    def validate(self):
        missing = [t for t in ("pandoc", "latex", "bibtex", "dvips") if not _which(t)]
        if missing:
            raise ConanInvalidConfiguration(f"Missing build tools on PATH: {', '.join(missing)}")

    def _run(self, *args):
        subprocess.run([sys.executable, "pipeline.py", *args], cwd=self.build_folder, check=True)

    def build(self):
        self._run("md2tex", "--force")
        self._run("figures")
        self._run("pdf", "--final")
        if self.options.with_draft:
            self._run("pdf")

    def package(self):
        prj = _project(self.build_folder)
        out = os.path.join(self.build_folder, prj.get("paths", {}).get("output", "output"))
        name = prj.get("document", {}).get("output_name", "report")
        doc = os.path.join(self.package_folder, "doc")
        os.makedirs(doc, exist_ok=True)
        _copyfile(os.path.join(out, f"{name}_final.pdf"), os.path.join(doc, f"{name}-{self.version}.pdf"))
        if self.options.with_draft:
            _copyfile(os.path.join(out, f"{name}.pdf"), os.path.join(doc, f"{name}-{self.version}-draft.pdf"))
        copy(self, "project.toml", src=self.build_folder, dst=os.path.join(self.package_folder, "doc"))

    def package_info(self):
        self.cpp_info.bindirs = []
        self.cpp_info.libdirs = []
        self.cpp_info.includedirs = []
        self.cpp_info.resdirs = ["doc"]


def _which(tool):
    from shutil import which
    return which(tool)


def _copyfile(src, dst):
    import shutil
    shutil.copyfile(src, dst)
