# Supported elements

Use this chapter as a reference, then delete it.

## Text

Paragraphs with **bold**, *italic*, `inline code`, a [link](https://pandoc.org) and a bare URL: https://www.latex-project.org. Citations use pandoc syntax and BibTeX keys from `references.bib`: [@pandoc] or [@lamport1994; @knuth1984] give numbered references, and @knuth1984 names the author. Inline math works too: $\Delta v = I_{sp} g_0 \ln(m_0/m_f)$.

Display math:

$$F = \dot{m} \, v_e + (p_e - p_a) A_e$$

## Lists

-   Bullet item
-   Bullet item with **emphasis**

1.  Numbered item
2.  Numbered item

## Tables

Column widths follow the length of the content. A row with a **TODO:** marker gets a highlighted label that stays visible even in the final PDF, and `pdf --final` warns about it.

| Parameter         | Value    | Note                                |
|:------------------|:---------|:------------------------------------|
| Mass              | 550 kg   | Wet mass at launch                  |
| Δv                | 200 m/s  | **TODO:** confirm with the supplier |
| Docking tolerance | \< 20 mm | Radial misalignment                 |

## Figures

Put images in `figures/` (PNG, JPEG, WebP, GIF, TIFF, BMP, SVG or PDF), or use `python pipeline.py add-figure image.webp --into 02_supported_elements.md --caption "..."`. Inkscape converts each to EPS for the classic LaTeX build; vector SVG stays vector.

![A vector figure: SVG source, converted to EPS by Inkscape.](figures/vector-example.svg){width="60%"}

## Quotes and TODO boxes

> An ordinary quote is shown as an indented quote block.

> **TODO:** This is a TODO box. It appears in the draft PDF and is left out of the final PDF.
