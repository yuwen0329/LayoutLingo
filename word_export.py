"""Render a validated Word copy in a dedicated Word instance, without macros."""
from pathlib import Path
import sys
from win32com.client import DispatchEx


def render(path):
    app = DispatchEx("Word.Application")
    doc = None
    try:
        app.Visible = False
        app.DisplayAlerts = 0
        app.AutomationSecurity = 3
        doc = app.Documents.Open(str(path), ConfirmConversions=False, ReadOnly=True,
                                 AddToRecentFiles=False, Visible=False, NoEncodingDialog=True,
                                 PasswordDocument="Lumi_NoPassword", Revert=False)
        doc.ExportAsFixedFormat(str(path.with_suffix(".pdf")), 17, OpenAfterExport=False)
    finally:
        try:
            if doc is not None:
                doc.Close(False)
        finally:
            app.Quit(False)


if __name__ == "__main__":
    render(Path(sys.argv[1]).resolve())
