"""Replay a complex PDF page without selected glyphs, keeping vector artwork."""

from io import BytesIO

import pymupdf as pdf


def remove_text(page, pairs):
    """Remove text in translated lines before the caller draws their replacements.

    The caller owns the document and sets page rotation to zero. MuPDF's
    rendering device works in the same crop-relative coordinates as get_text.
    Replaying the page avoids the PDF redaction and content sanitizing passes.
    """
    mu = pdf.mupdf
    regions = mu.vector_fz_rect()
    for block, _ in pairs:
        for line in block.lines:
            if not line.is_empty and not line.is_infinite:
                regions.append(pdf.JM_rect_from_py(line).internal())
    if not regions:
        return

    # This culling device filters glyphs only. Paths, photos, masks and other
    # text are replayed into a genuine PDF rather than painted over or sampled.
    buffer = BytesIO()
    with pdf.DocumentWriter(buffer, options="compress,compress-fonts,compress-images") as writer:
        target = writer.begin_page(page.rect)
        device = mu.fz_new_culling_device_with_rects2(target.this, regions)
        try:
            mu.fz_run_page_contents(page.this, device, mu.FzMatrix(), mu.FzCookie())
        finally:
            mu.fz_close_device(device)
        writer.end_page()

    # Replace only this page's references. Updating the original streams in
    # place could silently change sibling pages that reuse a form or resource.
    with pdf.open(stream=buffer.getvalue(), filetype="pdf") as cleaned:
        doc = page.parent
        doc.xref_set_key(page.xref, "Resources", "<<>>")
        doc.xref_set_key(page.xref, "Contents", "[]")
        if cleaned[0].get_contents():
            page.show_pdf_page(page.rect, cleaned, 0, keep_proportion=False)
