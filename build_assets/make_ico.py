"""从原始 PNG 生成多尺寸 Windows 图标（ICO）与托盘用 PNG。"""
import os
from PIL import Image

BASE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(BASE, "logo_raw.png")
ICO = os.path.join(BASE, "app.ico")
TRAY = os.path.join(BASE, "tray.png")

SIZES = [16, 24, 32, 48, 64, 128, 256]

src = Image.open(RAW).convert("RGBA")

# 居中裁切为正方形，避免拉伸变形
w, h = src.size
side = min(w, h)
left = (w - side) // 2
top = (h - side) // 2
square = src.crop((left, top, left + side, top + side))

# 轻微内缩，留出透明边距，托盘小尺寸下更清晰
margin = int(side * 0.04)
inner = square.crop((margin, margin, side - margin, side - margin)).resize(
    (side - margin * 2, side - margin * 2), Image.LANCZOS
)
canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
canvas.paste(inner, (margin, margin), inner)

canvas.save(ICO, format="ICO", sizes=[(s, s) for s in SIZES])
canvas.save(TRAY, format="PNG")

# 单独导出 256 高清 PNG，供界面内使用
canvas.resize((256, 256), Image.LANCZOS).save(os.path.join(BASE, "logo256.png"))

print("ICO ->", ICO, os.path.getsize(ICO), "bytes")
print("TRAY ->", TRAY, os.path.getsize(TRAY), "bytes")
print("LOGO256 ->", os.path.join(BASE, "logo256.png"))
