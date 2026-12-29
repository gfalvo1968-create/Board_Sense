"""Candidate-only IC marking interpretation from the November 25 research notes.
Prefixes are historical search hints, not unique manufacturer identifiers.
No logo image recognition, exact part confirmation, external lookup or valuation.
"""
import re
from routes.processor_markings import _trusted_text

PREFIX_HINTS = {
    "SN": ("Texas Instruments",),
    "DM": ("National Semiconductor",),
    "LM": ("National Semiconductor",),
    "MM": ("National Semiconductor",),
    "MC": ("Motorola Semiconductor",),
    "NE": ("Signetics",),
    "SE": ("Signetics",),
    "CD": ("RCA Solid State",),
    "CA": ("RCA Solid State",),
}
# Do not infer acquisition dates or ownership from a prefix or mark.
def interpret_markings(text):
    lines = [line.strip()[:120] for line in str(text or "")[:1600].splitlines() if line.strip()][:12]
    hints, codes, possible_dates = [], [], []
    for line in lines:
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9-]{1,39}",line):
            upper=token.upper()
            if re.fullmatch(r"\d{4}",upper):
                if 1<=int(upper[2:])<=53 and upper not in possible_dates:
                    possible_dates.append(upper)
                # Four numeric characters can also be a device or lot code.
                if upper not in codes:
                    codes.append(upper)
                continue
            if not any(c.isdigit() for c in upper):
                continue
            if upper not in codes:
                codes.append(upper)
            match=re.match(r"^(SN|DM|LM|MM|MC|NE|SE|CD|CA)(?=\d)",upper)
            if match:
                hint={"marking":token,"prefix":match.group(1),
                      "possible_manufacturers":list(PREFIX_HINTS[match.group(1)]),
                      "basis":"historical prefix from user research notes; nonexclusive"}
                if hint not in hints:
                    hints.append(hint)
    return {"status":"candidates" if codes else "unresolved",
            "observed_lines":lines,"possible_device_or_lot_codes":codes[:20],
            "possible_year_week_codes":possible_dates[:12],"manufacturer_prefix_hints":hints[:12],
            "inspection_only":True,"manufacturer_verified":False,"exact_part_verified":False,
            "next_step":"Compare readable logo, package, pin count and circuit context with the official manufacturer marking guide and datasheet."}

def inspect_ic_markings(image_path):
    """One bounded OCR pass on an explicitly selected semiconductor close-up."""
    import io, os, shutil, subprocess
    from PIL import Image, ImageOps
    unavailable={"status":"unavailable","inspection_only":True,
                 "manufacturer_verified":False,"exact_part_verified":False}
    binary=shutil.which("tesseract")
    if not binary:
        return unavailable
    try:
        with Image.open(image_path) as original:
            image=ImageOps.exif_transpose(original).convert("L")
            image.thumbnail((1600,1600))
            image=ImageOps.autocontrast(image)
            buffer=io.BytesIO()
            image.save(buffer,format="PNG")
        proc=subprocess.run([binary,"stdin","stdout","-l","eng","--psm","6","tsv"],
                            input=buffer.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                            timeout=3,check=True,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        return interpret_markings(_trusted_text(proc.stdout.decode("utf-8",errors="replace")))
    except (OSError,ValueError,subprocess.SubprocessError):
        return unavailable
