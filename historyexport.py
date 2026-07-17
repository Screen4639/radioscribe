"""Renders filtered call history as a simple monospace PDF report, matching
the layout of the on-screen history feed and the daily plain-text logs.
"""

from datetime import datetime

from fpdf import FPDF

_PAGE_WIDTH_CHARS = 100


def _wrap(text: str, width: int) -> list[str]:
    lines = []
    for raw_line in text.splitlines() or [""]:
        if not raw_line:
            lines.append("")
            continue
        while len(raw_line) > width:
            split_at = raw_line.rfind(" ", 0, width)
            if split_at <= 0:
                split_at = width
            lines.append(raw_line[:split_at])
            raw_line = raw_line[split_at:].lstrip()
        lines.append(raw_line)
    return lines


def build_pdf(display_rows: list) -> bytes:
    """`display_rows` is the output of logstore.compute_display -- dicts with
    call_date/call_time/display_time/show_header/talkgroup_name/talkgroup_id/
    radio_id/transcript."""
    pdf = FPDF(format="Letter")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Courier", size=9)

    pdf.set_font("Courier", "B", 12)
    pdf.cell(0, 8, "RadioScribe Call History Export", ln=True)
    pdf.set_font("Courier", size=8)
    pdf.cell(0, 6, f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ln=True)
    pdf.ln(2)

    if not display_rows:
        pdf.set_font("Courier", size=9)
        pdf.cell(0, 6, "No matching calls.", ln=True)
        return bytes(pdf.output())

    for row in display_rows:
        if row["show_header"]:
            pdf.ln(2)
            pdf.set_font("Courier", "B", 9)
            label = row.get("talkgroup_name") or row.get("talkgroup_id") or "Unknown talkgroup"
            pdf.cell(0, 6, f"-- {label} --", ln=True)
            pdf.set_font("Courier", size=9)

        prefix = f"{row['display_time']}  "
        if row.get("assigned_name"):
            radio = f"  {row['assigned_name']}"
        elif row.get("radio_id"):
            radio = f"  [{row['radio_id']}]"
        else:
            radio = ""
        transcript_width = max(_PAGE_WIDTH_CHARS - len(prefix) - len(radio), 20)
        wrapped = _wrap(row["transcript"] or "", transcript_width)

        first = True
        for line in wrapped:
            lead = prefix if first else " " * len(prefix)
            suffix = (radio if first else "") + (" (edited)" if row.get("edited") and first else "")
            pdf.cell(0, 5, f"{lead}{line}{suffix}", ln=True)
            first = False

        if row.get("notes"):
            note_prefix = " " * len(prefix) + "note: "
            for line in _wrap(row["notes"], max(_PAGE_WIDTH_CHARS - len(note_prefix), 20)):
                pdf.set_font("Courier", "I", 8)
                pdf.cell(0, 5, f"{note_prefix}{line}", ln=True)
                pdf.set_font("Courier", size=9)
                note_prefix = " " * len(note_prefix)

    return bytes(pdf.output())
