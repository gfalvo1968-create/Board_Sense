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
    names = {"AMD":"AMD","NEC":"NEC","INTEL":"Intel","LATTICE":"Lattice","MOTOROLA":"Motorola","TOSHIBA":"Toshiba","SAMSUNG":"Samsung"}
    tokens = set(re.findall(r"[A-Z0-9]+", " ".join(lines).upper()))
    maker_text = [names[k] for k in names if k in tokens]
    # Short numeric or mixed lot strings alone are not reliable part evidence.
    longer_codes = [code for code in codes if len(code)>=5 and any(ch.isalpha() for ch in code)]
    readability = "text_candidates" if maker_text or longer_codes else "insufficient"
    return {"status":"candidates" if codes or maker_text else "unresolved",
            "marking_readability":readability,"manufacturer_text_candidates":maker_text,
            "observed_lines":lines,"possible_device_or_lot_codes":codes[:20],
            "possible_year_week_codes":possible_dates[:12],"manufacturer_prefix_hints":hints[:12],
            "inspection_only":True,"manufacturer_verified":False,"exact_part_verified":False,
            "next_step":"Compare readable logo, package, pin count and circuit context with the official manufacturer marking guide and datasheet."}

def inspect_ic_markings(image_path):
    """At most two local OCR passes on an explicitly selected chip close-up."""
    import io, os, shutil, subprocess
    from PIL import Image, ImageOps, ImageEnhance
    unavailable={"status":"unavailable","inspection_only":True,"marking_readability":"unavailable",
                 "manufacturer_verified":False,"exact_part_verified":False}
    binary=shutil.which("tesseract")
    if not binary:
        return unavailable
    try:
        with Image.open(image_path) as original:
            image=ImageOps.exif_transpose(original).convert("L")
            image.thumbnail((1600,1600))
        base=ImageOps.autocontrast(image,cutoff=1)
        enhanced=ImageEnhance.Contrast(base).enhance(1.7)
        texts=[]
        for view,psm in [(base,"6"),(enhanced,"11")]:
            buffer=io.BytesIO()
            view.save(buffer,format="PNG")
            try:
                proc=subprocess.run([binary,"stdin","stdout","-l","eng","--psm",psm,"tsv"],
                                    input=buffer.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                    timeout=3,check=True,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
            except (OSError,subprocess.SubprocessError):
                continue
            texts.append(_trusted_text(proc.stdout.decode("utf-8",errors="replace")))
        if not texts:
            return unavailable
        result=interpret_markings("\n".join(dict.fromkeys(texts)))
        if result["marking_readability"]=="insufficient":
            result["next_step"]="Markings are not readable enough for identification. Photograph one chip face straight-on with angled diffuse light and no glare."
        return result
    except (OSError,ValueError):
        return unavailable
