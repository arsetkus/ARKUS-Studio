"""Build the original ARKUS kite illustrations used by script import."""
import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "assets" / "art" / "kite"
FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
SIZE = (1200, 650)
LIGHT = "#F3FAFF"
AQUA = "#70F2DE"
GOLD = "#FFC76A"


def arrow(drawing, start, end, color, width=7):
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    wing = 24
    drawing.line((start, end), fill=color, width=width)
    drawing.polygon([end, *((end[0]-wing*math.cos(angle+d), end[1]-wing*math.sin(angle+d))
                            for d in (-.5, .5))], fill=color)


def badge(drawing, x, y, text, color):
    font = ImageFont.truetype(str(FONTS / "segoeuib.ttf"), 25)
    width = math.ceil(drawing.textlength(text, font=font))
    drawing.rounded_rectangle((x,y,x+width+30,y+43), radius=10, fill="#102B40", outline=color, width=2)
    drawing.text((x+15,y+3), text, fill=color, font=font)


def illustration(stage):
    image = Image.new("RGB", SIZE)
    drawing = ImageDraw.Draw(image)
    for y in range(SIZE[1]):
        t = y / SIZE[1]
        fill = (round(21+15*t),round(60+54*t),round(98+57*t))
        drawing.line((0,y,SIZE[0],y), fill=fill)
    drawing.ellipse((955,58,1078,181),fill="#FFD29A")
    drawing.polygon([(0,514),(126,472),(294,519),(480,438),(671,519),(826,470),(1033,530),(1199,464),
                     (1199,650),(0,650)], fill="#365E69")
    drawing.polygon([(0,575),(160,518),(375,580),(585,529),(800,579),(989,536),(1199,572),
                     (1199,650),(0,650)], fill="#224B53")
    for x,y,scale in ((148,142,1),(956,252,.62),(1020,387,.75)):
        color = "#87B4C5"
        for dx,dy,w,h in ((0,16,125,26),(21,0,44,42),(49,-10,48,54),(85,3,37,34)):
            drawing.ellipse((x+dx*scale,y+dy*scale,x+(dx+w)*scale,y+(dy+h)*scale),fill=color)
    cx,cy = (664,273) if stage != "intro" else (617,269)
    top,right,bottom,left = (cx-20,cy-156),(cx+135,cy-30),(cx+24,cy+149),(cx-140,cy+20)
    center = (cx,cy-2)
    drawing.line([(150,569),(328,470),(487,366),center],fill=LIGHT,width=5)
    tail = [(bottom[0],bottom[1]),(bottom[0]+55,bottom[1]+27),(bottom[0]+106,bottom[1]+10),
            (bottom[0]+164,bottom[1]+40),(bottom[0]+202,bottom[1]+33)]
    drawing.line(tail, fill="#FFDCA0", width=5, joint="curve")
    for x,y in tail[1:-1]:
        drawing.polygon([(x-13,y-15),(x,y),(x-16,y+13),(x+16,y+15),(x,y),(x+17,y-13)],fill=GOLD)
    for points,color in (([top,right,center],"#FFC66D"),([right,bottom,center],"#F28758"),
                         ([bottom,left,center],"#DD604A"),([left,top,center],"#FFE0A2")):
        drawing.polygon(points, fill=color)
    drawing.line([top,right,bottom,left,top], fill="#FFF0CB",width=6,joint="curve")
    drawing.line([top,bottom], fill="#8E4A45",width=4)
    drawing.line([left,right], fill="#A25748",width=4)
    drawing.ellipse((cx-5,cy-7,cx+5,cy+3),fill=LIGHT)
    if stage == "intro":
        for x,y,w in ((277,176,147),(309,264,112),(230,333,222)):
            drawing.line((x,y,x+w,y), fill="#82C6D6", width=4)
    if stage in {"lift","summary"}:
        for start_y in (215,273,331):
            arrow(drawing,(220,start_y),(495,start_y),AQUA)
        arrow(drawing,(839,306),(839,128),GOLD)
        badge(drawing,243,149,"ANGIN",AQUA)
        badge(drawing,810,65,"GAYA ANGKAT",GOLD)
    if stage in {"control","summary"}:
        arrow(drawing,(490,364),(297,484),LIGHT)
        badge(drawing,185,494,"TARIKAN TALI",LIGHT)
        drawing.line((tail[-2],(942,487)),fill=GOLD,width=4)
        badge(drawing,937,473,"EKOR",GOLD)
    return image


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for stage in ("intro","lift","control","summary"):
        illustration(stage).save(OUT / f"{stage}.png", optimize=True)
