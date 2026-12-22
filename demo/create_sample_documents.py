from pathlib import Path
import textwrap

from docx import Document


ROOT = Path(__file__).resolve().parent / "sample-documents"

REPORT = """SYNTHETIC DEMONSTRATION DATA - NOT REAL FIELD RESEARCH
Northstar Field Lab
Cedar Ridge Restoration Trial: 2024 Results

Study period: April 1 through October 31, 2024.

The pilot compared 12 compost-amended plots with 12 untreated control plots.
Each plot began with 30 seedlings. The amended group had 331 living seedlings
at the six-month count, for 92 percent survival. The control group had 299
living seedlings, for 83 percent survival.

Mean volumetric soil water content measured after scheduled watering was
17.7 percent in the amended plots and 15.0 percent in the control plots.
This is an 18 percent relative increase, or a 2.7 percentage-point difference.
It is an observed comparison only; this pilot did not test statistical
significance.

The trial protocol describes the amendment, watering schedule, and measurement
procedure. All names, dates, and figures in this document are synthetic and
exist only for this software demonstration.
"""

PROTOCOL = [
    ("Purpose", "This synthetic protocol describes the Cedar Ridge demonstration trial. It is not a real research protocol."),
    ("Design", "Twenty-four equal 4 by 4 metre plots were assigned at random: 12 amendment plots and 12 untreated controls. Each plot received 30 seedlings of the same three native shrub species."),
    ("Treatment", "The amendment group received mature compost equal to 15 percent of soil volume, mixed into the upper 10 centimetres. Control plots received no compost."),
    ("Watering", "Both groups received 8 litres per square metre every seven days, except during recorded rainfall events."),
    ("Soil moisture", "A handheld volumetric-moisture sensor was used at three fixed points per plot, 24 hours after scheduled watering. The three readings were averaged for each plot."),
    ("Survival", "Living seedlings were counted at planting, week 12, and month 6. Survival percentage is living seedlings divided by the initial count, multiplied by 100."),
    ("Interpretation", "The report's 18 percent figure is a relative increase: (17.7 minus 15.0) divided by 15.0. It is not an 18 percentage-point increase. The pilot makes no causal or statistical-significance claim."),
]

FIELD_NOTES = """# Cedar Ridge field notes (synthetic demo data)

These notes are fictional and are supplied only to demonstrate document search.

- Site label: CR-24.
- Monitoring window: 2024-04-01 to 2024-10-31.
- Watering target: 8 L/m2 every seven days, with rainfall exceptions recorded.
- Moisture readings: three fixed points in each plot, averaged after watering.
- Plot assignment: randomized before treatment; the field team used labels A01-A12 and C01-C12.
- The outcome report contains the six-month survival counts and moisture averages.

No participant, customer, or private information is present.
"""

HTML_NOTES = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Cedar Ridge field guide</title></head>
<body>
  <h1>Cedar Ridge field guide (synthetic demo data)</h1>
  <p>This fictional guide supports the Northstar Field Lab demonstration corpus.</p>
  <h2>Reading the outcome</h2>
  <p>The six-month survival comparison is in the 2024 results report. The treatment application and measurement protocol are in the trial protocol.</p>
  <h2>Important limitation</h2>
  <p>These are invented, non-sensitive demonstration facts, not real field research or evidence of treatment effectiveness.</p>
</body>
</html>
"""


def pdf_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: Path, text: str) -> None:
    lines: list[str] = []
    for paragraph in text.splitlines():
        lines.extend(textwrap.wrap(paragraph, width=88) or [""])
    commands = ["BT", "/F1 10 Tf", "50 750 Td", "14 TL"]
    for index, line in enumerate(lines[:48]):
        if index:
            commands.append("T*")
        commands.append(f"({pdf_escape(line)}) Tj")
    commands.append("ET")
    stream = "\n".join(commands).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(output)


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "field_notes.md").write_text(FIELD_NOTES, encoding="utf-8")
    (ROOT / "field_guide.html").write_text(HTML_NOTES, encoding="utf-8")
    write_pdf(ROOT / "trial_results.pdf", REPORT)

    doc = Document()
    doc.add_heading("Cedar Ridge Trial Protocol (Synthetic Demonstration Data)", 0)
    doc.add_paragraph("Fictional methods document for the DocuMind AI portfolio demonstration; not real field research.")
    for heading, paragraph in PROTOCOL:
        doc.add_heading(heading, level=1)
        doc.add_paragraph(paragraph)
    doc.save(ROOT / "trial_protocol.docx")
    print(f"Created synthetic documents in {ROOT}")


if __name__ == "__main__":
    main()
