"""Author the six ready-to-edit JSON templates and optional Indonesian speech cues."""
import json
import os
import random
import subprocess
import wave
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
GOLD, WHITE, MUTED = "#F5C86A", "#F7F3EB", "#A8A69F"
RED, CYAN, MINT = "#FF4055", "#78DEEF", "#56EBB3"


def text(content, x, y, size, color=WHITE, font="bold", **options):
    return {"type": "text", "content": content, "x": x, "y": y, "size": size, "color": color,
            "font": font, **options}


def shape(x, y, width, height, color, **options):
    return {"type": "shape", "x": x, "y": y, "width": width, "height": height, "color": color, **options}


def image(src, x=0, y=0, width=1, height=1, **options):
    return {"type": "image", "src": src, "x": x, "y": y, "width": width, "height": height, **options}


def audio(src, offset=0, volume=1, **options):
    return {"type": "audio", "src": f"audio/{src}.wav", "offset": offset, "volume": volume, **options}


def subtitle(content, start, end, size=.039):
    return {"type": "subtitle", "content": content, "x": .5, "y": .885, "size": size,
            "start": start, "end": end}


def scene(name, duration, background, layers, transition="fade"):
    return {"name": name, "duration": duration, "background": background,
            "transition": transition, "layers": layers}


def project(slug, name, description, scenes, portrait=False, fps=30, language="id", accent=GOLD):
    width, height = (1080, 1920) if portrait else (1920, 1080)
    payload = {"schemaVersion": 1, "project": name, "description": description, "language": language,
               "branding": {"name": name.split()[0], "accent": accent}, "resolution": {"width": width, "height": height},
               "fps": fps, "duration": sum(s["duration"] for s in scenes), "scenes": scenes,
               "export": {"format": "mp4", "codec": "h264", "encoder": "software", "quality": 20}}
    (ROOT / "demos" / f"{slug}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def voice_lines(name, lines, end):
    engine = os.environ.get("ARKUS_ESPEAK")
    result = []
    cursor = .75
    for i, line in enumerate(lines):
        stem = f"{name}-{i+1}"
        path = ROOT / "assets" / "audio" / f"{stem}.wav"
        if engine:
            executable = Path(engine).resolve()
            source = ROOT / ".runtime" / "speech.txt"
            source.parent.mkdir(exist_ok=True)
            source.write_text(line + "\n", encoding="utf-8")
            subprocess.run([str(executable), "-b", "1", "-v", "id", "-s", "152", "-w", str(path),
                            "-f", str(source)], cwd=executable.parent,
                           env={**os.environ, "ESPEAK_DATA_PATH": str(executable.parent)}, check=True)
        if path.is_file():
            with wave.open(str(path), "rb") as stream:
                length = stream.getnframes()/stream.getframerate()
            cue_end = round(min(end-.25, cursor+length+.10), 3)
            if cue_end <= cursor:
                break
            result.extend([subtitle(line, round(cursor, 3), cue_end),
                           audio(stem, volume=1.2, start=round(cursor, 3), end=cue_end)])
        else:
            cue_end = min(end-.25, cursor + max(2.5, len(line)/16))
            if cue_end <= cursor:
                break
            result.append(subtitle(line, round(cursor, 3), round(cue_end, 3)))
        cursor = cue_end + .25
    return result


def brand():
    scenes = []
    for offset, duration, label, headline, sub in [
        (0, 6, "ARKUS  /  MOTION IDENTITY", "ARKUS", "Studio, data, dan cerita."),
        (6, 7, "ONE SYSTEM  /  MANY STORIES", "Dari ide\\nke layar", "Satu alur kerja, banyak kemungkinan."),
        (13, 7, "ARKUS  /  VIDEO ENGINE", "ARKUS", "Membuat Segalanya jadi Mudah"),
    ]:
        layers = [image("art/orbit.jpg", zoom=1.08), audio("brand", offset=offset),
                  shape(.075, .16, .053, .008, GOLD),
                  text(label, .075, .195, .028, GOLD, "mono", animation="fadeIn"),
                  text(headline.replace("\\n", "\n"), .075, .30, .142 if offset == 6 else .198,
                       WHITE, animation="rise", start=.22),
                  text(sub, .078, .72, .051, WHITE, "light", animation="rise", start=.82),
                  shape(.076, .845, .37, .004, "#845C32"),
                  text("VIDEO ENGINE", .077, .875, .022, MUTED, "mono")]
        scenes.append(scene(label, duration, "#0F0D0D", layers))
    project("01-brand", "ARKUS Brand Motion Graphics", "Wordmark, gerak tipografi, orbit dan partikel.", scenes)


def news():
    earth = "news/nasa-earth.jpg" if (ROOT / "assets/news/nasa-earth.jpg").exists() else "art/orbit.jpg"
    horizon = "news/nasa-horizon.jpg" if (ROOT / "assets/news/nasa-horizon.jpg").exists() else earth
    scenes = []
    stories = [
        (0, 13, "Pemantauan Bumi\\ndari orbit", "PROGRAM DEMONSTRASI", earth,
         ["Ini adalah simulasi buletin edukasi Topikini.", "Hari ini kita melihat Bumi dari sudut pandang orbit."]),
        (13, 16, "Satu foto,\\nsatu konteks", "ARSIP APOLLO 17", earth,
         ["Foto arsip memperlihatkan Bumi dengan hamparan awan.", "Sebuah foto merekam kondisi pada satu waktu.", "Foto ini tidak menunjukkan cuaca hari ini."]),
        (29, 17, "Membaca\\nperubahan", "CAKRAWALA DARI ISS", horizon,
         ["Cakrawala Bumi juga dapat diamati dari stasiun antariksa.", "Dalam pemantauan cuaca, waktu dan lokasi pengamatan penting.", "Urutan gambar membantu kita melihat perubahan."]),
        (46, 14, "Topikini.com", "AKHIR SIMULASI", horizon,
         ["Ini adalah contoh format berita otomatis.", "Terima kasih telah menyaksikan program demonstrasi Topikini."]),
    ]
    for index, (offset, length, title, kicker, src, lines) in enumerate(stories):
        attribution = "NASA / FOTO ARSIP" if src.startswith("news/") else "ILUSTRASI ORIGINAL"
        layers = [audio("news", offset, .47), image(src, .51, .15, .44, .54, zoom=1.08),
                  shape(.048, .127, .904, .004, "#4C2833"),
                  shape(.049, .055, .149, .049, "#A81838"),
                  text("TOPIKINI", .058, .059, .032, WHITE),
                  text("SIMULASI  /  BULETIN EDUKASI", .95, .063, .025, WHITE, "mono", align="right"),
                  text(kicker, .05, .23, .028, RED, "mono", animation="slideLeft"),
                  text(title.replace("\\n", "\n"), .047, .323, .09, WHITE, animation="rise"),
                  text(attribution, .948, .701, .023, MUTED, "mono", align="right"),
                  shape(.047, .758, .905, .061, "#1D1A22"),
                  shape(.047, .758, .008, .061, RED),
                  text("SAINS & LINGKUNGAN", .068, .776, .026, WHITE, "mono"),
                  text("TOPIKINI.COM", .929, .775, .027, WHITE, "mono", align="right")]
        layers += voice_lines(f"news-{index+1}", lines, length)
        scenes.append(scene(kicker, length, "#100D15", layers))
    project("02-topikini", "Topikini Automated News Video", "Buletin edukasi simulasi berbahasa Indonesia.", scenes, accent=RED)


def short():
    scenes = []
    for i, (tag, title, line) in enumerate([
        ("MOTION NOTEBOOK", "Video kaku?\\nCoba ini.", "Mulai dengan satu gerakan."),
        ("01 / EASING", "Masuk cepat.\\nMendarat\\npelan.", "Beri jeda saat gerakan selesai."),
        ("02 / HIERARKI", "Satu pesan.\\nSatu fokus.", "Biarkan mata memilih dengan mudah."),
        ("03 / RITME", "Potong\\nsaat beat.", "Uji hasil dengan suara dan tanpa suara."),
        ("COBA SEKARANG", "Gerak yang\\npunya tujuan.", "Ambil satu klip dan coba tiga langkah ini."),
    ]):
        layers = [image("art/velocity.jpg", zoom=1.10),
                  audio("short", offset=i*6),
                  shape(.093, .161, .135, .004, MINT),
                  text(tag, .092, .190, .035, MINT, "mono", animation="fadeIn"),
                  text(title.replace("\\n", "\n"), .085, .293, .119 if i != 4 else .102,
                       WHITE, animation="rise", start=.06),
                  {"type": "waveform", "src": "audio/short.wav", "x": .088, "y": .60, "width": .68,
                   "height": .10, "color": "#55E5C7", "offset": i*6},
                  text(line, .091, .734, .034, WHITE, animation="rise", start=.35),
                  text("ARKUS VIDEO ENGINE", .091, .795, .025, "#9CB3BE", "mono")]
        scenes.append(scene(tag, 6, "#101829", layers, "cut"))
    project("03-vertical", "Vertical Viral Short", "Short 9:16 dengan waveform dan ruang untuk UI platform.", scenes,
            portrait=True, accent=MINT)


def crypto():
    rng = random.Random(388)
    prices = [221]
    for _ in range(25):
        prices.append(prices[-1] + rng.choice([-8, -4, -2, 3, 5, 7, 8]))
    scenes = []
    dataset = []
    for i in range(3):
        samples = prices[i*8:i*8+9]
        bottom, top = min(samples)-9, max(samples)+9

        def y(value):
            return .718 - (value-bottom)/(top-bottom)*.346

        layers = [audio("crypto", i*10, .68),
                  shape(.048, .055, .906, .004, "#2C5251"),
                  text("ARKUS  /  MARKET LAB", .048, .087, .037, WHITE, "mono"),
                  text("DEMO  /  DATA SIMULASI", .945, .091, .028, MINT, "mono", align="right"),
                  shape(.045, .278, .683, .53, "#111F26"),
                  shape(.751, .278, .203, .53, "#111F26"),
                  text("ARK / USD  •  OHLC", .069, .303, .03, CYAN, "mono"),
                  text("LAST PRICE", .774, .342, .030, "#97ABA9", "mono"),
                  {"type": "counter", "x": .773, "y": .42, "size": .103, "color": MINT,
                   "font": "mono", "from": samples[0], "to": samples[-1], "start": .45, "end": 9.97},
                  text(f"USD  ·  WINDOW {i+1}/3", .774, .565, .025, WHITE, "mono"),
                  text("DATA FIKTIF / TIDAK UNTUK KEPUTUSAN TRADING", .05, .872, .026, "#8BA2AC", "mono")]
        for j in range(4):
            layers.append(shape(.068, .371+j*.112, .633, .004, "#263741"))
        for j, (opening, closing) in enumerate(zip(samples, samples[1:])):
            low, high = min(opening, closing)-rng.randrange(1, 5), max(opening, closing)+rng.randrange(1, 5)
            at = .4+j*.86
            x = .099 + j*.075
            shade = MINT if closing >= opening else RED
            layers.extend([shape(x+.016, y(high), .004, y(low)-y(high), shade, start=at),
                           shape(x, y(max(opening, closing)), .036,
                                 max(.008, abs(y(opening)-y(closing))), shade, start=at)])
            dataset.append({"open": opening, "close": closing, "low": low, "high": high, "window": i+1})
        graph = Image.new("RGBA", (320, 100))
        pen = ImageDraw.Draw(graph)
        points = [(8+j*38, 90-round(75*(value-bottom)/(top-bottom))) for j, value in enumerate(samples)]
        pen.polygon([*points, (points[-1][0], 100), (points[0][0], 100)], fill=(29, 78, 65, 255))
        pen.line(points, fill=MINT, width=4, joint="curve")
        filename = f"art/market-{i+1}.png"
        graph.save(ROOT / "assets" / filename)
        layers.append(image(filename, .777, .646, .15, .101, fit="contain", animation="fadeIn", start=2))
        scenes.append(scene(f"Window {i+1}", 10, "#0A121A", layers, "cut"))
    data_folder = ROOT / "demos" / "data"
    data_folder.mkdir(exist_ok=True)
    (data_folder / "crypto-data.json").write_text(json.dumps(dataset, indent=2)+"\n", encoding="utf-8")
    project("04-crypto", "ARKUS Crypto Data Visualization", "Dashboard OHLC dan counter berlabel DEMO.", scenes, accent=MINT)


def education():
    scenes = []
    story = [
        (0, 11, "Dari laut\\nke langit", "01  /  PENGUAPAN",
         ["Air di permukaan berubah menjadi uap ketika menerima panas.", "Proses ini disebut penguapan."]),
        (11, 12, "Dari uap\\nke awan", "02  /  KONDENSASI",
         ["Saat udara mendingin, sebagian uap berubah menjadi titik air.", "Titik air kecil berkumpul membentuk awan."]),
        (23, 10, "Manakah yang\\nterjadi?", "03  /  KUIS SINGKAT",
         ["Apa nama proses ketika uap berubah menjadi titik air?"]),
        (33, 12, "B. Kondensasi", "04  /  JAWABAN",
         ["Jawabannya adalah kondensasi.", "Ketika titik air membesar, air dapat jatuh sebagai hujan.", "Siklus air pun berlanjut."]),
    ]
    for index, (offset, length, title, kicker, lines) in enumerate(story):
        layers = [audio("edu", offset, .42),
                  shape(.055, .098, .055, .006, CYAN),
                  text("ARKUS EDU", .055, .125, .036, WHITE, "mono"),
                  text("IPA  /  SIKLUS AIR", .94, .129, .028, CYAN, "mono", align="right"),
                  text(kicker, .055, .269, .029, CYAN, "mono"),
                  text(title.replace("\\n", "\n"), .055, .353, .095, WHITE, animation="rise")]
        if index == 2:
            for choice, label in enumerate(["A  Penguapan", "B  Kondensasi", "C  Pembekuan"]):
                at = .8 + choice*.34
                y = .278 + choice*.127
                layers += [shape(.536, y, .385, .099, "#1B344D", start=at),
                           text(label, .557, y+.023, .051, WHITE, start=at, animation="slideLeft")]
            for second in range(5):
                at = 4.5 + second
                layers += [shape(.539+second*.073, .703, .061, .009, CYAN, end=at+1),
                           text(str(5-second), .929, .682, .058, CYAN, "mono", align="right", start=at, end=at+1)]
        else:
            layers += [image("art/cycle.png", .49, .235, .453, .552, fit="contain", animation="rise"),
                       text(["ENERGI MATAHARI", "UDARA MENDINGIN", "", "AIR KEMBALI KE PERMUKAAN"][index],
                            .055, .644, .029, "#A8CBDD", "mono", animation="fadeIn", start=.6)]
        layers += voice_lines(f"edu-{index+1}", lines, length)
        scenes.append(scene(kicker, length, "#0D1A2A", layers))
    project("05-edu", "ARKUS Edu Explainer", "Infografik siklus air dan kuis pilihan ganda.", scenes, accent=CYAN)


def world():
    captures = ("empty", "daylight", "nighttime")
    if all((ROOT / "assets" / "open-world" / f"{name}.mp4").is_file() for name in captures):
        scenes = []
        for index, (name, chapter, state, line) in enumerate([
            ("empty", "01  /  THE APPROACH", "Before the rush", "Start with a quiet street. Keep your eyes on the route."),
            ("daylight", "02  /  STREET LIFE", "Day shift", "Traffic and pedestrians fill the same stretch of Ocean Drive."),
            ("nighttime", "03  /  AFTER DARK", "Night edition", "The route stays the same. The atmosphere does not."),
        ]):
            visual = {"type":"video","src":f"open-world/{name}.mp4","x":.365,"y":.178,
                      "width":.585,"height":.585,"fit":"contain","offset":.8,"animation":"fadeIn"}
            layers = [audio("world", offset=index*10), visual,
                      shape(.05,.059,.9,.004,"#78634B"),
                      text("ARKUS  /  FIELD RECORD", .05,.088,.025,WHITE,"mono"),
                      text("ARKUS OPEN WORLD  /  GODOT CAPTURE", .95,.089,.022,WHITE,"mono",align="right"),
                      text(chapter,.051,.295,.029,GOLD,"mono",animation="slideLeft"),
                      text("OPEN WORLD\nSECRETS",.047,.371,.085,WHITE,"light",animation="rise"),
                      text(state,.05,.605,.045,WHITE,"light",animation="fadeIn",start=.35),
                      shape(.052,.706,.10,.004,GOLD),
                      text("OCEAN DRIVE",.051,.745,.029,GOLD,"mono"),
                      text("© OpenStreetMap contributors",.948,.788,.020,WHITE,"mono",align="right")]
            for marker in range(3):
                layers.append(shape(.87+marker*.027,.135,.017,.004,GOLD if marker == index else "#695B50"))
            layers.append(subtitle(line,1.65,7.7,.037))
            if index == 2:
                layers.append(text("END OF FIELD RECORD",.948,.91,.021,GOLD,"mono",align="right",
                                   animation="fadeIn",start=8))
            scenes.append(scene(chapter,10,"#111014",layers))
        project("06-open-world", "Open World Secrets Cinematic Package",
                "ARKUS Open World gameplay capture in a three-part Ocean Drive field record.",
                scenes, fps=60, language="en")
        return
    scenes = []
    for index, (asset, chapter, location, line) in enumerate([
        ("north-ridge", "01  /  THE APPROACH", "North Ridge", "Follow the light along the ridge."),
        ("salt-basin", "02  /  OFF THE MAP", "Salt Basin", "The old route disappears beyond the basin."),
        ("signal-pass", "03  /  THE LAST SIGNAL", "Signal Pass", "Some places are found by listening."),
    ]):
        title = "OPEN WORLD\\nSECRETS" if index in {0, 2} else location
        layers = [image(f"art/{asset}.jpg", zoom=1.115), audio("world", offset=index*10),
                  shape(.03, .06, .94, .004, "#C4BCAC"),
                  text("ARKUS  /  FIELD RECORD", .038, .082, .024, WHITE, "mono"),
                  text("SIMULATED ENVIRONMENT", .96, .082, .024, WHITE, "mono", align="right"),
                  text(chapter, .085, .30, .035, GOLD, "mono", animation="slideLeft"),
                  text(title.replace("\\n", "\n"), .082, .366, .142, WHITE, "light", animation="rise"),
                  text(location.upper(), .084, .694, .030, WHITE, "mono", animation="fadeIn"),
                  shape(.81, .73, .15, .004, GOLD, start=.7),
                  text("ROUTE TRACE", .959, .756, .021, WHITE, "mono", align="right"),
                  subtitle(line, 1.65, 7.7, .037)]
        if index == 2:
            layers.append(text("END OF FIELD RECORD", .957, .822, .022, GOLD, "mono", align="right",
                               animation="fadeIn", start=7.4))
        scenes.append(scene(location, 10, "#141721", layers))
    project("06-open-world", "Open World Secrets Cinematic Package",
            "Original simulated landscapes, cinematic typography and gameplay-style overlays.",
            scenes, fps=60, language="en")


if __name__ == "__main__":
    brand()
    news()
    short()
    crypto()
    education()
    world()
