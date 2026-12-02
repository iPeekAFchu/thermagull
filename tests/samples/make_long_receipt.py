# make_long_receipt.py - build a long 80 mm wide test receipt PDF for Thermagull.
# Needs reportlab (pip install reportlab). Output: thermagull-test-long.pdf
# Optional clean-up afterwards (plain /FlateDecode streams):
#   qpdf --decode-level=generalized --compress-streams=y --object-streams=disable in.pdf out.pdf
from reportlab import rl_config
# Only FlateDecode, no ASCII85 on top: CUPS' pdftopdf rejects that combination
# ("Unsupported compound stream filter").
rl_config.useA85 = 0
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF
from reportlab.lib.utils import simpleSplit

W, H = 80 * mm, 500 * mm
L, R = 4 * mm, 76 * mm          # printable area: 72 mm in the middle
pdfmetrics.registerFont(TTFont("Sans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("SansB", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("Mono", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"))

c = canvas.Canvas("thermagull-test-long.pdf", pagesize=(W, H))
c.setTitle("Thermagull long test receipt"); c.setAuthor("Thermagull")
y = H - 12 * mm                  # we write from the top down

def text(s, size=9, font="Sans", x=None, center=False):
    global y
    c.setFont(font, size)
    if center: c.drawCentredString(W / 2, y, s)
    else: c.drawString(x if x is not None else L + 5 * mm, y, s)
    y -= size * 1.35

def gap(m): 
    global y; y -= m * mm

def rule(width=0.5, dash=None):
    global y
    c.setLineWidth(width); c.setDash(*(dash or [])); c.line(L + 5*mm, y, R, y); c.setDash(); y -= 3 * mm

def heading(s):
    gap(3); text(s, 11, "SansB"); rule(1)

# --- frame on the printable edge + mm ruler down the left side -------------
c.setLineWidth(0.3); c.rect(L, 2 * mm, R - L, H - 4 * mm)
for i in range(0, 501, 5):
    yy = H - i * mm
    ln = 4 if i % 50 == 0 else 2.5 if i % 10 == 0 else 1.2
    c.line(L, yy, L + ln * mm, yy)
    if i % 50 == 0 and 0 < i < 500:
        c.setFont("Sans", 5); c.drawString(L + 0.5 * mm, yy - 2.2 * mm, f"{i}")

# --- header ----------------------------------------------------------------
text("THERMAGULL", 22, "SansB", center=True)
text("long test receipt · 500 mm", 8, center=True)
text("Café Mågen · Havnevej 1 · Hirtshals", 8, center=True)
gap(2); rule(1.5)

# --- text sizes --------------------------------------------------------------
heading("1. Text sizes")
for s in (6, 7, 8, 9, 10, 12, 14):
    text(f"{s} pt  ÆØÅ æøå Hej måge!", s)
text("18 pt ÆØÅ æøå", 18)
text("Mono: 0123456789 |||| //// ....", 8, "Mono")

# --- a real looking receipt ------------------------------------------------
heading("2. Receipt")
items = [("Fiskefrikadeller m. remoulade", 2, 89.0), ("Stjerneskud", 1, 145.0),
         ("Pomfritter, stor", 3, 39.0), ("Mågeis m. drys", 2, 32.5),
         ("Kaffe (fyldes op)", 4, 28.0), ("Hirtshals-øl", 2, 55.0),
         ("Rejesalat på rugbrød", 1, 79.0), ("Brød til mågerne", 1, 0.0)]
total = 0
for name, qty, price in items:
    line = qty * price; total += line
    c.setFont("Mono", 7.5)
    c.drawString(L + 5*mm, y, f"{qty} x {name}"[:30]); c.drawRightString(R - 2*mm, y, f"{line:8.2f}")
    y -= 7.5 * 1.4
rule(0.5, [2, 2])
c.setFont("SansB", 11); c.drawString(L + 5*mm, y, "TOTAL DKK"); c.drawRightString(R - 2*mm, y, f"{total:.2f}"); y -= 15
text(f"Heraf moms 25%: {total * 0.2:.2f}", 7.5, "Mono")
text("Betalt: MobilePay ....  Tak for besøget!", 7.5, "Mono")

# --- gray steps + gradient -------------------------------------------------
heading("3. Gray steps 0-100 %")
bw = (R - L - 7 * mm) / 11
for i in range(11):
    c.setFillGray(1 - i / 10); c.rect(L + 5*mm + i * bw, y - 10*mm, bw, 10*mm, fill=1, stroke=0)
    c.setFillGray(0); c.setFont("Sans", 4.5); c.drawCentredString(L + 5*mm + i*bw + bw/2, y - 13*mm, f"{i*10}")
y -= 17 * mm
text("Smooth gradient:", 7)
steps = 200; gw = (R - L - 7*mm) / steps
for i in range(steps):
    c.setFillGray(i / (steps - 1)); c.rect(L + 5*mm + i*gw, y - 12*mm, gw + 0.2, 12*mm, fill=1, stroke=0)
c.setFillGray(0); y -= 16 * mm

# --- fine lines --------------------------------------------------------------
heading("4. Line widths")
for lw in (0.14, 0.25, 0.5, 1, 2, 3):
    c.setLineWidth(lw); c.line(L + 18*mm, y + 1, R - 2*mm, y + 1)
    c.setFont("Sans", 6); c.drawString(L + 5*mm, y - 1, f"{lw} pt"); y -= 5 * mm
text("Vertical lines (1 dot = 0.14 mm):", 7)
for i, lw in enumerate((0.14, 0.25, 0.5, 1, 2, 3)):
    c.setLineWidth(lw); x = L + 8*mm + i * 10*mm; c.line(x, y, x, y - 12*mm)
y -= 16 * mm

# --- shapes ------------------------------------------------------------------
heading("5. Shapes and edges")
cx = W / 2
for r in range(2, 16, 2):
    c.setLineWidth(0.6); c.circle(cx, y - 17*mm, r * mm)
y -= 36 * mm
sq = (R - L) / 16                # exactly 16 squares across the 72 mm
for row in range(4):
    for col in range(16):
        if (row + col) % 2: c.rect(L + col * sq, y - row * sq, sq, sq, fill=1, stroke=0)
y -= 4 * sq + 3 * mm
text("<- the checkerboard should touch both frame edges ->", 6, center=True)

# --- barcode + QR -------------------------------------------------------------
heading("6. Barcode and QR code")
bc = code128.Code128("THERMAGULL-0042", barHeight=12*mm, barWidth=0.28*mm)
bc.drawOn(c, (W - bc.width) / 2, y - 12*mm); y -= 15 * mm
text("THERMAGULL-0042", 7, "Mono", center=True)
gap(2)
q = qr.QrCodeWidget("https://github.com/iPeekAFchu/thermagull")
b = q.getBounds(); size = 30 * mm
d = Drawing(size, size, transform=[size/(b[2]-b[0]), 0, 0, size/(b[3]-b[1]), 0, 0]); d.add(q)
renderPDF.draw(d, c, (W - size) / 2, y - size); y -= size + 4 * mm

# --- long text that wraps ------------------------------------------------------
heading("7. Long text")
story = ("Det var en tåget morgen i Hirtshals. Fyret blinkede, bølgerne slog mod molen, "
         "og en enkelt måge sad på kassen ved fiskehuset og så meget utålmodig ud. "
         "Hver gang printeren skrev en bon, hoppede mågen lidt tættere på i håb om, at der "
         "stod 'pomfritter' på den. Der stod pomfritter på den. Mågen var tilfreds. ") * 2
c.setFont("Sans", 8)
for line in simpleSplit(story, "Sans", 8, R - L - 8*mm):
    c.drawString(L + 5*mm, y, line); y -= 8 * 1.35

# --- end marker ------------------------------------------------------------------
y = 14 * mm
c.setLineWidth(1.5); c.line(L + 5*mm, y + 6*mm, R, y + 6*mm)
c.setFont("SansB", 12); c.drawCentredString(W / 2, y, "--- END · 500 mm ---")
c.setFont("Sans", 6); c.drawCentredString(W / 2, y - 3.5*mm, "if you can read this, nothing was cut off")
print("content ends at y =", round(y / mm), "mm from bottom")
c.showPage(); c.save()
