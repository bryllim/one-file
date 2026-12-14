#!/usr/bin/env python3
"""Build one file that is a JPEG photo, a PDF resume, a Word resume, an HTML
site, a ZIP of its own source and a runnable Python program.

    python3 build.py photo.jpg resume.txt site.html -o me.jpg

Rename the output to .pdf, .docx, .html or .zip to see the other faces, or run
it:  python3 me.jpg            prints the resume in the terminal
     python3 me.jpg rebuild    rebuilds the file from itself, byte for byte

No dependencies. Layout of the output:

    FF D8                      JPEG start
    FF FE <len> ...            JPEG comment holding: HTML opener that starts an
                               HTML comment, the %PDF header, and the start of
                               a PDF stream object that swallows the photo
    <rest of the photo>        ends with FF D9; JPEG viewers stop here
    PDF object holding         "-->" + the site + "<!--"
    PDF objects                the resume pages
    PDF object holding         the ZIP (sources, Word parts, __main__.py); the
                               PDF xref/trailer live in the ZIP's trailing
                               comment so both formats end the file
"""
import argparse
import io
import re
import struct
import sys
import textwrap
import zipfile
import zlib
from xml.sax.saxutils import escape

# ---------------------------------------------------------------- JPEG

def clean_jpeg(data):
    """Return the JPEG without its leading FF D8 and without metadata
    segments (EXIF/XMP, Photoshop, comments), which can hold GPS and
    add weight."""
    if data[:2] != b"\xff\xd8":
        sys.exit("photo is not a JPEG")
    out, i = [], 2
    while i < len(data):
        if data[i] != 0xFF:
            sys.exit("could not parse the JPEG")
        marker = data[i + 1]
        if marker == 0xDA:              # start of scan: keep everything after
            end = data.rfind(b"\xff\xd9")
            if end < 0:
                sys.exit("JPEG has no end marker")
            out.append(data[i:end + 2])
            break
        size = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg = data[i:i + 2 + size]
        if marker == 0xE1 and seg[4:8] == b"Exif" and exif_rotated(seg[10:]):
            print("warning: photo relies on EXIF rotation, which is removed; "
                  "rotate it for real first if it shows sideways")
        if marker not in (0xE1, 0xED, 0xFE):
            out.append(seg)
        i += 2 + size
    return b"".join(out)


def exif_rotated(tiff):
    try:
        e = "<" if tiff[:2] == b"II" else ">"
        off = struct.unpack(e + "I", tiff[4:8])[0]
        for k in range(struct.unpack(e + "H", tiff[off:off + 2])[0]):
            ent = tiff[off + 2 + 12 * k: off + 14 + 12 * k]
            if struct.unpack(e + "H", ent[:2])[0] == 0x0112:
                return struct.unpack(e + "H", ent[8:10])[0] not in (0, 1)
    except Exception:
        pass
    return False


def extract_photo(polyglot):
    """Pull the photo back out of a built file."""
    size = struct.unpack(">H", polyglot[4:6])[0]
    comment = polyglot[6:4 + size]
    length = int(re.search(rb"/Length (\d+)", comment).group(1))
    return b"\xff\xd8" + polyglot[4 + size:4 + size + length]

# ---------------------------------------------------------------- resume markup

def parse_resume(source):
    """'# Name', '= Tagline', '> contact · contact', '## Section',
    'Role | Company | Dates', '- bullet', anything else is a paragraph.
    **bold** works inside bullets and paragraphs."""
    def runs(text):
        return [(part, i % 2 == 1)
                for i, part in enumerate(text.split("**")) if part]
    blocks = []
    for line in source.splitlines():
        line = line.rstrip()
        if not line:
            blocks.append(("gap", None))
        elif line.startswith("# "):
            blocks.append(("name", line[2:]))
        elif line.startswith("= "):
            blocks.append(("tagline", line[2:]))
        elif line.startswith("> "):
            blocks.append(("contact", [s.strip() for s in line[2:].split("·")]))
        elif line.startswith("## "):
            blocks.append(("section", line[3:]))
        elif " | " in line:
            blocks.append(("role", [s.strip() for s in line.split(" | ")]))
        elif line.startswith("- "):
            blocks.append(("bullet", runs(line[2:])))
        else:
            blocks.append(("para", runs(line)))
    return blocks


def link_for(item):
    if "@" in item:
        return "mailto:" + item
    if " " not in item and "." in item:
        return "https://" + item
    return None

# ---------------------------------------------------------------- PDF resume

W_REG = [278,278,355,556,556,889,667,191,333,333,389,584,278,333,278,278,
         556,556,556,556,556,556,556,556,556,556,278,278,584,584,584,556,
         1015,667,667,722,722,667,611,778,722,278,500,667,556,833,722,778,
         667,778,722,667,611,722,667,944,667,667,611,278,278,278,469,556,
         333,556,556,500,556,556,278,556,556,222,222,500,222,833,556,556,
         556,556,333,500,278,556,500,722,500,500,500,334,260,334,584]
W_BOLD = [278,333,474,556,556,889,722,238,333,333,389,584,278,333,278,278,
          556,556,556,556,556,556,556,556,556,556,333,333,584,584,584,611,
          975,722,722,722,722,667,611,778,722,278,556,722,611,833,722,778,
          667,778,722,667,611,722,667,944,667,667,611,333,278,333,584,556,
          333,556,611,556,611,556,333,611,611,278,278,556,278,889,611,611,
          611,611,389,556,333,611,556,778,556,556,500,389,280,389,584]
W_OTHER = {"·": 278, "–": 556, "—": 1000, "•": 350, "’": 222, "‘": 222}

PAGE_W, PAGE_H, MARGIN, BAND_H = 595, 842, 44, 108      # A4 in points
INK, SOFT, MUTED = (0.09, 0.10, 0.12), (0.20, 0.22, 0.25), (0.44, 0.46, 0.50)
ACCENT, RULE = (0.15, 0.39, 0.92), (0.87, 0.88, 0.90)
BAND, ON_BAND, ACCENT_ON_BAND = (0.05, 0.055, 0.07), (0.76, 0.78, 0.82), \
    (0.56, 0.73, 1.0)


def text_width(s, size, bold):
    table = W_BOLD if bold else W_REG
    return sum(table[ord(c) - 32] if 32 <= ord(c) < 127
               else W_OTHER.get(c, 556) for c in s) * size / 1000


def pdf_string(s):
    raw = s.encode("cp1252", "replace")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(") \
                     .replace(b")", b"\\)") + b")"


def rich_wrap(runs, size, width):
    """Wrap (text, bold) runs into lines of (word, bold, glued) lists.
    A glued word follows the previous one with no space (bold then '.')."""
    lines, cur, cur_w, space = [], [], 0.0, size * 0.278
    prev_open = False                       # previous run ended mid-word
    for text, bold in runs:
        for i, word in enumerate(text.split()):
            glued = i == 0 and prev_open and not text[0].isspace() and cur
            w = text_width(word, size, bold)
            if cur and not glued and cur_w + space + w > width:
                lines.append(cur)
                cur, cur_w = [], 0.0
            cur_w += (space if cur and not glued else 0) + w
            cur.append((word, bold, bool(glued)))
        prev_open = not text[-1].isspace()
    return lines + [cur] if cur else lines


def resume_pages(blocks):
    """Returns [(content stream, [(rect, uri), ...]), ...], one per page."""
    pages, ops, links = [], [], []
    width = PAGE_W - 2 * MARGIN
    y = PAGE_H - MARGIN

    def put(x, yy, segs, size, color, spacing=0):
        s = b"BT %.2f %.2f %.2f rg %.2f Tc %.2f %.2f Td " % (*color, spacing,
                                                              x, yy)
        for text, bold in segs:
            s += b"/F%d %.1f Tf %s Tj " % (2 if bold else 1, size,
                                           pdf_string(text))
        ops.append(s + b"ET")

    def need(space):
        nonlocal y, ops, links
        if y - space < MARGIN:
            pages.append((b"\n".join(ops), links))
            ops, links, y = [], [], PAGE_H - MARGIN

    # header band
    head = {kind: val for kind, val in blocks
            if kind in ("name", "tagline", "contact")}
    if head:
        ops.append(b"%.3f %.3f %.3f rg 0 %d %d %d re f"
                   % (*BAND, PAGE_H - BAND_H, PAGE_W, BAND_H))
        put(MARGIN, PAGE_H - 50, [(head.get("name", ""), True)], 26, (1, 1, 1))
        put(MARGIN, PAGE_H - 69, [(head.get("tagline", ""), False)], 10.5,
            ACCENT_ON_BAND)
        x = MARGIN
        for n, item in enumerate(head.get("contact", [])):
            if n:
                put(x + 6, PAGE_H - 90, [("·", False)], 8.5, MUTED)
                x += 16
            put(x, PAGE_H - 90, [(item, False)], 8.5, ON_BAND)
            w = text_width(item, 8.5, False)
            if link_for(item):
                links.append(((x, PAGE_H - 93, x + w, PAGE_H - 82),
                              link_for(item)))
            x += w
        y = PAGE_H - BAND_H - 4

    for kind, val in blocks:
        if kind == "gap":
            y -= 3
        elif kind == "section":
            need(40); y -= 18
            put(MARGIN, y, [(val.upper(), True)], 8.5, ACCENT, 1.1)
            y -= 5
            ops.append(b"%.2f %.2f %.2f RG 0.6 w %d %.1f m %d %.1f l S"
                       % (*RULE, MARGIN, y, PAGE_W - MARGIN, y))
            y -= 3
        elif kind == "role":
            title, company, dates = (val + ["", ""])[:3]
            need(28); y -= 14.5
            put(MARGIN, y, [(title, True)], 10, INK)
            put(MARGIN + text_width(title, 10, True) + 7, y,
                [(company, False)], 10, MUTED)
            put(PAGE_W - MARGIN - text_width(dates, 8.5, False), y,
                [(dates, False)], 8.5, MUTED)
        elif kind in ("bullet", "para"):
            indent = 11 if kind == "bullet" else 0
            for n, line in enumerate(rich_wrap(val, 9.5, width - indent)):
                need(13); y -= 13
                if indent and n == 0:
                    put(MARGIN + 1, y, [("•", False)], 9.5, ACCENT)
                segs = [((" " if i and not glued else "") + word, bold)
                        for i, (word, bold, glued) in enumerate(line)]
                put(MARGIN + indent, y, segs, 9.5, SOFT)
    pages.append((b"\n".join(ops), links))
    return pages

# ---------------------------------------------------------------- Word resume

def docx_parts(blocks):
    """The three files that make a ZIP open in Word as a document."""
    def run(text, bold=False, size=19, color="222528", spacing=0):
        return ('<w:r><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/>'
                + ("<w:b/>" if bold else "")
                + f'<w:color w:val="{color}"/>'
                + (f'<w:spacing w:val="{spacing}"/>' if spacing else "")
                + f'<w:sz w:val="{size}"/></w:rPr>'
                + f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r>')

    def para(inner, before=0, after=0, props=""):
        return (f'<w:p><w:pPr>{props}<w:spacing w:before="{before}" '
                f'w:after="{after}"/></w:pPr>{inner}</w:p>')

    def para_ind(inner):
        return ('<w:p><w:pPr><w:spacing w:before="0" w:after="20"/>'
                '<w:ind w:left="240" w:hanging="200"/></w:pPr>'
                + inner + '</w:p>')

    body = []
    for kind, val in blocks:
        if kind == "name":
            body.append(para(run(val, True, 52, "0D0E12"), after=20))
        elif kind == "tagline":
            body.append(para(run(val, False, 22, "2663EB"), after=60))
        elif kind == "contact":
            body.append(para(run("  ·  ".join(val), False, 17, "6F747C"),
                             after=80))
        elif kind == "section":
            body.append(para(
                run(val.upper(), True, 17, "2663EB", 20), 220, 60,
                '<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="3" '
                'w:color="DDDFE3"/></w:pBdr>'))
        elif kind == "role":
            title, company, dates = (val + ["", ""])[:3]
            body.append(para(
                run(title, True, 20, "17191D")
                + run("  " + company, False, 20, "6F747C")
                + "<w:r><w:tab/></w:r>" + run(dates, False, 17, "6F747C"),
                110, 30,
                '<w:tabs><w:tab w:val="right" w:pos="9906"/></w:tabs>'))
        elif kind == "bullet":
            body.append(para_ind(run("•  ", False, 19, "2663EB") + "".join(
                run(t, b) for t, b in val)))
        elif kind == "para":
            body.append(para("".join(run(t, b) for t, b in val), after=40))
    ns = "http://schemas.openxmlformats.org/"
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    document = (
        head + f'<w:document xmlns:w="{ns}wordprocessingml/2006/main">'
        "<w:body>" + "".join(body) +
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="900" '
        'w:right="1000" w:bottom="900" w:left="1000" w:header="0" '
        'w:footer="0" w:gutter="0"/></w:sectPr></w:body></w:document>')
    types = (
        head + f'<Types xmlns="{ns}package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.'
        'openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="py" ContentType="text/plain"/>'
        '<Default Extension="txt" ContentType="text/plain"/>'
        '<Default Extension="html" ContentType="text/html"/>'
        '<Override PartName="/word/document.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.wordprocessingml.document.'
        'main+xml"/></Types>')
    rels = (
        head + f'<Relationships xmlns="{ns}package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{ns}officeDocument/2006/'
        'relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>")
    return [("[Content_Types].xml", types.encode()),
            ("_rels/.rels", rels.encode()),
            ("word/document.xml", document.encode())]

# ---------------------------------------------------------------- terminal

def terminal_card(blocks, color=True):
    def c(code, s):
        return f"\033[{code}m{s}\033[0m" if color else s
    out = [""]
    for kind, val in blocks:
        if kind == "name":
            out.append("  " + c("1", val))
        elif kind == "tagline":
            out.append("  " + c("34", val))
        elif kind == "contact":
            out.append("  " + c("2", " · ".join(val)))
        elif kind == "section":
            out += ["", "  " + c("1;34", val.upper())]
        elif kind == "role":
            title, company, dates = (val + ["", ""])[:3]
            out.append(f"  {c('1', title)}  {company}  {c('2', dates)}")
        elif kind in ("bullet", "para"):
            text = "".join(t for t, _ in val)
            lead = "   • " if kind == "bullet" else "  "
            out += textwrap.wrap(text, 78, initial_indent=lead,
                                 subsequent_indent=" " * len(lead))
    return "\n".join(out + [""])

# ---------------------------------------------------------------- assemble

HTML_OPEN = (b'<meta charset="utf-8"><style>body{font-size:0}</style><!--')
FORBIDDEN = (b"-->", b"--!>")     # would end the HTML comment early
MAIN_PY = b"import build\nbuild.run_from_archive()\n"


def build(photo, resume, site, build_source):
    """photo/site/build_source are bytes, resume is text."""
    jpeg_rest = clean_jpeg(photo)
    if any(f in jpeg_rest for f in FORBIDDEN):
        sys.exit("unlucky photo bytes: re-save the photo at a slightly "
                 "different quality and try again")
    if any(f in site for f in (b"endstream", b"endobj")):
        sys.exit("site.html must not contain the words endstream/endobj")
    blocks = parse_resume(resume)

    # --- head: JPEG comment that opens the HTML comment and the PDF
    obj1 = b"1 0 obj\n<</Length %d>>\nstream\n" % len(jpeg_rest)
    pdf_header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    comment = HTML_OPEN + b"\n" + pdf_header + obj1
    head = b"\xff\xd8\xff\xfe" + struct.pack(">H", len(comment) + 2)
    pdf_start = len(head) + len(HTML_OPEN) + 1      # where %PDF sits
    out = bytearray(head + comment + jpeg_rest + b"\nendstream\nendobj\n")

    offsets = {1: pdf_start + len(pdf_header)}

    def add(num, body):
        offsets[num] = len(out)
        out.extend(b"%d 0 obj\n" % num + body + b"\nendobj\n")

    def stream(data, extra=b""):
        return b"<<%s/Length %d>>\nstream\n" % (extra, len(data)) + data \
               + b"\nendstream"

    # --- the site, wrapped so PDF readers skip it and browsers see it
    add(2, stream(b"-->" + site + b"<!--"))

    # --- resume pages
    pages = resume_pages(blocks)
    first_page = 7
    kids = b" ".join(b"%d 0 R" % (first_page + 2 * i)
                     for i in range(len(pages)))
    add(3, b"<</Type/Catalog/Pages 4 0 R>>")
    add(4, b"<</Type/Pages/Count %d/Kids[%s]>>" % (len(pages), kids))
    add(5, b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica"
           b"/Encoding/WinAnsiEncoding>>")
    add(6, b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold"
           b"/Encoding/WinAnsiEncoding>>")
    for i, (content, links) in enumerate(pages):
        num = first_page + 2 * i
        for level in (9, 6, 1, 0):                 # dodge "-->" by chance
            packed = zlib.compress(content, level)
            if not any(f in packed for f in FORBIDDEN):
                break
        annots = b"".join(
            b"<</Type/Annot/Subtype/Link/Rect[%.1f %.1f %.1f %.1f]"
            b"/Border[0 0 0]/A<</S/URI/URI%s>>>>" % (*rect, pdf_string(uri))
            for rect, uri in links)
        add(num, b"<</Type/Page/Parent 4 0 R/MediaBox[0 0 %d %d]"
                 b"/Resources<</Font<</F1 5 0 R/F2 6 0 R>>>>"
                 b"/Annots[%s]/Contents %d 0 R>>"
                 % (PAGE_W, PAGE_H, annots, num + 1))
        add(num + 1, stream(packed, b"/Filter/FlateDecode"))

    # --- ZIP inside a last PDF stream object
    sources = [("build.py", build_source), ("__main__.py", MAIN_PY),
               ("resume.txt", resume.encode()), ("site.html", site)] \
        + docx_parts(blocks)
    zip_num = first_page + 2 * len(pages)
    offsets[zip_num] = len(out)
    zip_obj_head = b"%d 0 obj\n<</Length %%d>>\nstream\n" % zip_num

    def make_zip(prefix_len):
        buf = io.BytesIO()
        buf.write(b"\0" * prefix_len)               # so offsets are absolute
        with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED,
                             compresslevel=9) as zf:
            for name, data in sources:
                info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zf.writestr(info, data)
        return buf.getvalue()[prefix_len:]

    size = len(make_zip(0))                          # size is offset-proof
    obj_head = zip_obj_head % size
    zip_bytes = make_zip(len(out) + len(obj_head))
    assert len(zip_bytes) == size
    out.extend(obj_head + zip_bytes)

    # --- PDF tail, stored as the ZIP's trailing comment
    total = zip_num + 1
    xref_pos = len(out) + len(b"\nendstream\nendobj\n")
    tail = b"\nendstream\nendobj\nxref\n0 %d\n0000000000 65535 f \n" % total
    for num in range(1, total):                      # relative to %PDF
        tail += b"%010d 00000 n \n" % (offsets[num] - pdf_start)
    tail += (b"trailer\n<</Size %d/Root 3 0 R>>\nstartxref\n%d\n%%%%EOF\n"
             % (total, xref_pos - pdf_start))
    out[-2:] = struct.pack("<H", len(tail))          # ZIP comment length
    out.extend(tail)

    after_site = bytes(out[offsets[3]:])
    if any(f in after_site for f in FORBIDDEN):
        sys.exit("unlucky bytes after the site; change any input slightly")
    return bytes(out)


def run_from_archive():
    """Entry point when the built file itself is run with Python."""
    me = sys.argv[0]
    with zipfile.ZipFile(me) as z:
        resume = z.read("resume.txt").decode()
        site = z.read("site.html")
        source = z.read("build.py")
    if sys.argv[1:2] == ["rebuild"]:
        original = open(me, "rb").read()
        data = build(extract_photo(original), resume, site, source)
        target = sys.argv[2] if len(sys.argv) > 2 else "rebuilt.jpg"
        open(target, "wb").write(data)
        same = "identical to" if data == original else "DIFFERENT from"
        print(f"{target}: {len(data):,} bytes, {same} the file it came from")
    else:
        print(terminal_card(parse_resume(resume), sys.stdout.isatty()))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("photo")
    ap.add_argument("resume")
    ap.add_argument("site")
    ap.add_argument("-o", "--output", default="me.jpg")
    a = ap.parse_args()
    photo = open(a.photo, "rb").read()
    resume = open(a.resume, encoding="utf-8").read()
    data = build(photo, resume, open(a.site, "rb").read(),
                 open(__file__, "rb").read())
    open(a.output, "wb").write(data)
    print(f"{a.output}: {len(data):,} bytes "
          f"(photo {len(photo):,}, everything else {len(data)-len(photo):,})")


if __name__ == "__main__":
    main()
