"""Regenerate web/sample.pdf with the project Python. All figures are illustrative."""

from math import cos, pi, sin
from pathlib import Path

import pymupdf as pdf


def rgb(value):
    return tuple(x / 255 for x in bytes.fromhex(value))


TEAL, INK, DEEP = map(rgb, ("087C70", "123D3B", "084E49"))
ORANGE, MINT, WASH = map(rgb, ("FC9A53", "A7E5D2", "E8F6F1"))
WHITE, SUB, RULE = map(rgb, ("FFFFFF", "536E6C", "D9E6E3"))
MONTHS = [2700, 3100, 3800, 4400, 5000, 5800, 6400, 5900, 5100, 4400, 3500, 2700]
PREVIOUS = [8800, 13800, 15700, 9700]
QUARTERS = [sum(MONTHS[i:i + 3]) for i in range(0, 12, 3)]


def sample():
    with pdf.open() as doc:
        page = doc.new_page(width=595, height=842)

        def text(x, y, label, size, color=INK, *, bold=False, align="left"):
            face = "hebo" if bold else "helv"
            width = pdf.get_text_length(label, fontname=face, fontsize=size)
            x -= width * {"left": 0, "center": 0.5, "right": 1}[align]
            page.insert_text((x, y), label, fontsize=size, fontname=face, color=color)

        def line(x1, y1, x2, y2, color=RULE, weight=0.7):
            page.draw_line((x1, y1), (x2, y2), color=color, width=weight)

        def rect(x0, y0, x1, y1, color):
            page.draw_rect((x0, y0, x1, y1), fill=color, color=None)

        def poly(points, color):
            page.draw_polyline(points, closePath=True, color=None, fill=color)

        # Header illustration. Two perspectives of solar arrays sit on a
        # flat roof behind the fascia. The chart below shares the same orange.
        rect(0, 0, 595, 182, DEEP)
        poly([(42, 29), (51, 32), (51, 44), (42, 41)], MINT)
        poly([(53, 32), (62, 29), (62, 41), (53, 44)], WHITE)
        text(70, 41, "Central Library", 12, WHITE, bold=True)
        line(166, 31, 166, 42, MINT)
        text(177, 41, "2025", 11, MINT, bold=True)
        text(41, 95, "Solar energy report", 31, WHITE, bold=True)
        text(42, 128, "The library generated 10 percent more", 13, WHITE)
        text(42, 146, "electricity than last year.", 13, WHITE)

        for degrees in range(0, 360, 30):
            a = degrees * pi / 180
            line(484 + 45 * cos(a), 69 + 45 * sin(a),
                 484 + 51 * cos(a), 69 + 51 * sin(a), ORANGE, 1.6)
        page.draw_circle((484, 69), 35, color=None, fill=ORANGE)
        poly([(300, 182), (367, 131), (436, 166), (528, 107), (595, 133), (595, 182)], TEAL)
        poly([(339, 182), (416, 141), (511, 164), (595, 119), (595, 182)], rgb("47AE98"))
        rect(428, 134, 438, 173, INK)
        rect(506, 134, 516, 173, INK)
        poly([(399, 90), (544, 106), (519, 160), (374, 144)], INK)
        origin, across, down = pdf.Point(398, 85), pdf.Point(145, 16), pdf.Point(-25, 53)
        poly([origin, origin + across, origin + across + down, origin + down], rgb("195F65"))
        for i in range(7):
            point = origin + across * (i / 6)
            line(*point, *(point + down), MINT, 1.6 if i in (0, 6) else 0.8)
        for i in range(4):
            point = origin + down * (i / 3)
            line(*point, *(point + across), MINT, 1.6 if i in (0, 3) else 0.8)
        poly([(338, 173), (595, 166), (595, 182), (338, 182)], MINT)

        # Summary, monthly chart and table are all derived from the same series.
        total = sum(MONTHS)
        figures = [(42, "Annual electricity production (kWh)", f"{total:,}"),
                   (255, "Yearly growth", f"{total / sum(PREVIOUS) - 1:+.0%}"),
                   (414, "Annual cost savings", f"${total * 0.15:,.0f}")]
        for x, label, value in figures:
            text(x, 215, label, 10.5, SUB)
            text(x, 249, value, 26, TEAL, bold=True)
        for x in (232, 391):
            line(x, 206, x, 251)
        line(42, 272, 553, 272)
        text(42, 305, "Monthly electricity production (kWh)", 17, bold=True)
        text(42, 326, "Solar power generation reached a new high in July.", 11, SUB)

        baseline, scale = 488, 0.020
        for tick in (0, 2000, 4000, 6000):
            y = baseline - tick * scale
            line(81, y, 553, y)
            text(70, y + 3, f"{tick:,}", 9, SUB, align="right")
        for month, value in enumerate(MONTHS, 1):
            x = 81 + (month - 0.5) * 472 / 12
            y = baseline - value * scale
            peak = value == max(MONTHS)
            rect(x - 11, y, x + 11, baseline, ORANGE if peak else TEAL)
            text(x, baseline + 17, f"{month:02}", 9.5, INK if peak else SUB, bold=peak, align="center")
            if peak:
                text(x, y - 7, f"{value:,}", 9.5, INK, bold=True, align="center")

        text(42, 549, "Quarterly comparison (kWh)", 17, bold=True)
        rect(42, 565, 553, 598, TEAL)
        text(55, 586, "Quarter", 10.5, WHITE, bold=True)
        for x, title in zip((270, 394, 540), ("2024", "2025", "Cost savings")):
            text(x, 586, title, 10.5, WHITE, bold=True, align="right")
        names = ["First quarter", "Second quarter", "Third quarter", "Fourth quarter", "Annual total"]
        for index, name in enumerate(names):
            y = 598 + 35 * index
            all_year = index == 4
            if all_year:
                rect(42, y, 553, y + 35, WASH)
            else:
                line(42, y + 35, 553, y + 35)
            before = sum(PREVIOUS) if all_year else PREVIOUS[index]
            after = total if all_year else QUARTERS[index]
            text(55, y + 22, name, 11, bold=all_year)
            for x, value in zip((270, 394, 540), (f"{before:,}", f"{after:,}", f"${after * 0.15:,.0f}")):
                text(x, y + 22, value, 11, bold=all_year, align="right")
        text(42, 809, "All figures are for illustration only.", 9.5, SUB)
        text(553, 809, "01", 10, TEAL, bold=True, align="right")
        doc.set_metadata({"title": "Solar energy report", "author": "LayoutLingo"})
        return doc.tobytes(garbage=4, deflate=True, clean=True)


if __name__ == "__main__":
    (Path(__file__).resolve().parents[1] / "web" / "sample.pdf").write_bytes(sample())
