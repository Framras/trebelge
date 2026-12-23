# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""e-Belge visuals as PDF with Frappe's Chrome generator (frappe.utils.pdf_generator).

Frappe's own ``get_chrome_pdf`` draws a page it trusts, at its full size. An e-Belge's page comes from
a template written by someone else and is often wider than A4, so two things are added here:

- the page may not run scripts, load anything from outside the site or go to another address. Chrome
  runs a page's scripts, and Frappe opens the page on the site's address with the user's session;
- the page is laid out as wide as these templates are drawn for (800 pixels and a little more) and
  shrunk to the paper, further when it is wider still. At A4's own 680 pixels Chrome cut columns off
  and moved the end of one-page invoices to a second page.
"""

from __future__ import annotations

import threading

from frappe.utils.pdf_generator.browser import Browser
from frappe.utils.pdf_generator.chrome_pdf_generator import ChromePDFGenerator
from frappe.utils.pdf_generator.pdf_merge import PDFTransformer

# 'self': images, styles and fonts of the site itself (e.g. a logo under /files).
CONTENT_POLICY = (
    "default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:"
)
LAYOUT_WIDTH = 850  # pixels; an 80 % scale on A4 with Frappe's 15 mm side margins
SMALLEST_SCALE = 0.1  # Chrome's own limit
# Frappe keeps one Chrome per process: a thread that is done closes it under one that is starting.
ONE_AT_A_TIME = threading.Lock()


class EBelgeBrowser(Browser):
    def set_html(self, html: str) -> None:
        super().set_html(html)
        for meta in self.soup.find_all("meta", attrs={"http-equiv": True}):
            if meta["http-equiv"].strip().lower() == "refresh":
                meta.decompose()
        # First in the head: the policy holds only for what comes after it.
        policy = {"http-equiv": "Content-Security-Policy", "content": CONTENT_POLICY}
        self.soup.head.insert(0, self.soup.new_tag("meta", attrs=policy))

    def fit_body_height(self) -> None:
        """Called by Frappe when the page is loaded, just before it is printed."""
        super().fit_body_height()
        self.body_page.set_device_metrics(width=LAYOUT_WIDTH)
        result = self.body_page.evaluate("document.documentElement.scrollWidth")
        width = max(result["result"]["value"], LAYOUT_WIDTH)
        self.body_page.options["scale"] = max(self.printable_width / width, SMALLEST_SCALE)


def chrome_pdf(html: str) -> bytes:
    """``html`` as an A4 PDF."""
    with ONE_AT_A_TIME:
        generator = ChromePDFGenerator()
        try:
            browser = EBelgeBrowser(generator, None, html, {"page-size": "A4"})
            return PDFTransformer(browser).transform_pdf()
        finally:
            generator._close_browser()
