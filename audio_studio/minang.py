"""Minangkabau (Bahasa Minang) dialect adapter, number normalizer, and Piper IPA G2P engine."""
from __future__ import annotations

import re
from dataclasses import dataclass

MINANG_DIALECTS = {
    "padang": {
        "label": "Minang Umum / Padang",
        "description": "Dialek komunikatif standar Sumatra Barat (ambo/awak, -o, hentian glotis -k).",
    },
    "agam": {
        "label": "Minang Agam / Bukittinggi",
        "description": "Khas Agam/Bukittinggi (aden/denai, diftong -ai -> -e, -au -> -o).",
    },
    "pariaman": {
        "label": "Minang Pariaman",
        "description": "Khas pesisir Pariaman dengan partikel ekspresif dan vokal terbuka.",
    },
    "payakumbuh": {
        "label": "Minang Payakumbuh / Luak 50",
        "description": "Khas Luak Limo Puluah (awak/kito, irama tegas dan akhiran -o/-ia).",
    },
}

MINANG_MODES = ("auto", "translate", "phonetic", "id")

# Multi-word Indonesian -> Minang phrases (longest phrases matched first)
PHRASE_MAP: dict[str, dict[str, str]] = {
    "apa kabar": {"default": "baa kaba"},
    "bagaimana kabar": {"default": "baa kaba"},
    "terima kasih banyak": {"default": "tarimo kasiah banyak"},
    "terima kasih": {"default": "tarimo kasiah"},
    "selamat datang": {"default": "salamaik datang"},
    "selamat pagi": {"default": "salamaik pagi"},
    "selamat siang": {"default": "salamaik tangah hari"},
    "selamat sore": {"default": "salamaik patang"},
    "selamat malam": {"default": "salamaik malam"},
    "tidak apa-apa": {"default": "indak baa doh"},
    "tidak apa apa": {"default": "indak baa doh"},
    "baik-baik saja": {"default": "elok-elok sajo"},
    "sama-sama": {"default": "samo-samo"},
    "tidak ada": {"default": "indak ado"},
    "tidak mau": {"default": "indak nio"},
    "tidak bisa": {"default": "indak dapek"},
    "tidak boleh": {"default": "indak buliah"},
    "tidak tahu": {"default": "indak tau"},
    "tidak usah": {"default": "indak usah"},
    "belum ada": {"default": "alun ado"},
    "belum tahu": {"default": "alun tau"},
    "sudah selesai": {"default": "alah salasai"},
    "sudah makan": {"default": "alah makan"},
    "sudah lama": {"default": "alah lamo"},
    "di mana": {"default": "di ma"},
    "ke mana": {"default": "ka ma"},
    "dari mana": {"default": "dari ma"},
    "yang mana": {"default": "nan ma"},
    "bagaimana kalau": {"default": "baa kok"},
    "oleh karena itu": {"default": "dek karano itu"},
    "karena itu": {"default": "dek itu"},
    "sampai jumpa": {"default": "sampai basuo"},
    "hati-hati": {"default": "ati-ati"},
    "cepat sekali": {"default": "capek bana"},
    "bagus sekali": {"default": "rancak bana"},
    "enak sekali": {"default": "lamak bana"},
    "besar sekali": {"default": "gadang bana"},
    "kecil sekali": {"default": "ketek bana"},
    "banyak sekali": {"default": "banyak bana"},
    "sekarang ini": {"default": "kini ko"},
    "hari ini": {"default": "hari ko"},
    "malam ini": {"default": "malam ko"},
    "pagi ini": {"default": "pagi ko"},
    "sebentar lagi": {"default": "sabanta lai"},
    "nanti saja": {"default": "beko sajo"},
    "lebih baik": {"default": "labiah elok"},
    "lebih bagus": {"default": "labiah rancak"},
    "jangan lupa": {"default": "jan lupo"},
    "ayo kita": {"default": "mari kito"},
    "mari kita": {"default": "mari kito"},
}

# Single-word Indonesian -> Minang lexicon
WORD_MAP: dict[str, dict[str, str]] = {
    "saya": {"default": "ambo", "agam": "denai", "payakumbuh": "awak"},
    "aku": {"default": "den", "padang": "ambo", "agam": "aden"},
    "kamu": {"default": "awak", "agam": "kau", "pariaman": "waang"},
    "engkau": {"default": "kau"},
    "anda": {"default": "sanak"},
    "kalian": {"default": "kalian sadonyo"},
    "kita": {"default": "kito"},
    "kami": {"default": "kami"},
    "dia": {"default": "inyo"},
    "mereka": {"default": "urang tu"},
    "ini": {"default": "iko"},
    "itu": {"default": "itu"},
    "sini": {"default": "siko"},
    "situ": {"default": "sinan"},
    "sana": {"default": "sinan"},
    "apa": {"default": "apo"},
    "siapa": {"default": "sia"},
    "mana": {"default": "ma"},
    "kapan": {"default": "bilo"},
    "mengapa": {"default": "baa kok"},
    "kenapa": {"default": "manga"},
    "bagaimana": {"default": "baa"},
    "berapa": {"default": "bara"},
    "yang": {"default": "nan"},
    "dengan": {"default": "jo"},
    "sama": {"default": "samo"},
    "dan": {"default": "jo"},
    "atau": {"default": "atau"},
    "tetapi": {"default": "tapi"},
    "tapi": {"default": "tapi"},
    "karena": {"default": "dek karano"},
    "sebab": {"default": "sabab"},
    "kalau": {"default": "kok"},
    "jika": {"default": "kok"},
    "bila": {"default": "bilo"},
    "untuk": {"default": "untuak"},
    "buat": {"default": "buek"},
    "ke": {"default": "ka"},
    "dari": {"default": "dari"},
    "pada": {"default": "pado"},
    "kepada": {"default": "kapado"},
    "di": {"default": "di"},
    "dalam": {"default": "dalam"},
    "atas": {"default": "ateh"},
    "bawah": {"default": "bawah"},
    "luar": {"default": "lua"},
    "depan": {"default": "muko"},
    "belakang": {"default": "balakang"},
    "samping": {"default": "sampiang"},
    "dekat": {"default": "dakek"},
    "jauh": {"default": "jauah"},
    "tidak": {"default": "indak"},
    "tak": {"default": "indak"},
    "gak": {"default": "ndak"},
    "nggak": {"default": "ndak"},
    "enggak": {"default": "ndak"},
    "bukan": {"default": "bukan"},
    "jangan": {"default": "jan"},
    "belum": {"default": "alun"},
    "sudah": {"default": "alah"},
    "telah": {"default": "alah"},
    "sedang": {"default": "sadang"},
    "lagi": {"default": "lai"},
    "akan": {"default": "ka"},
    "mau": {"default": "nio"},
    "ingin": {"default": "handak"},
    "bisa": {"default": "dapek"},
    "dapat": {"default": "dapek"},
    "boleh": {"default": "buliah"},
    "harus": {"default": "musti"},
    "perlu": {"default": "paralu"},
    "ada": {"default": "ado"},
    "punya": {"default": "punyo"},
    "jadi": {"default": "jadi"},
    "sangat": {"default": "bana"},
    "sekali": {"default": "bana"},
    "banget": {"default": "bana"},
    "amat": {"default": "bana"},
    "lebih": {"default": "labiah"},
    "paling": {"default": "paliang"},
    "hanya": {"default": "hanyo"},
    "saja": {"default": "sajo"},
    "cuma": {"default": "cuman"},
    "juga": {"default": "juo"},
    "pun": {"default": "juo"},
    "semua": {"default": "sadonyo"},
    "seluruh": {"default": "saluruah"},
    "banyak": {"default": "banyak"},
    "sedikit": {"default": "saketek"},
    "bagus": {"default": "rancak"},
    "indah": {"default": "rancak"},
    "cantik": {"default": "rancak"},
    "baik": {"default": "elok"},
    "buruk": {"default": "buruak"},
    "jelek": {"default": "buruak"},
    "besar": {"default": "gadang"},
    "kecil": {"default": "ketek"},
    "tinggi": {"default": "tinggi"},
    "rendah": {"default": "randah"},
    "panjang": {"default": "panjang"},
    "pendek": {"default": "pandak"},
    "lama": {"default": "lamo"},
    "baru": {"default": "baru"},
    "cepat": {"default": "capek"},
    "pelan": {"default": "lambek"},
    "lambat": {"default": "lambek"},
    "panas": {"default": "angek"},
    "dingin": {"default": "sajuak"},
    "sejuk": {"default": "sajuak"},
    "enak": {"default": "lamak"},
    "lezat": {"default": "lamak"},
    "manis": {"default": "manih"},
    "pedas": {"default": "padeh"},
    "asin": {"default": "asin"},
    "pahit": {"default": "paik"},
    "putih": {"default": "putiah"},
    "hitam": {"default": "itam"},
    "merah": {"default": "sirah"},
    "hijau": {"default": "ijau"},
    "kuning": {"default": "kuniang"},
    "biru": {"default": "biru"},
    "bersih": {"default": "barasiah"},
    "kotor": {"default": "kumuah"},
    "senang": {"default": "sanang"},
    "bahagia": {"default": "sanang"},
    "sedih": {"default": "sadiah"},
    "takut": {"default": "takuik"},
    "berani": {"default": "barani"},
    "malas": {"default": "maleh"},
    "rajin": {"default": "rajin"},
    "pintar": {"default": "cadiak"},
    "pandai": {"default": "pandai"},
    "sakit": {"default": "sakik"},
    "sehat": {"default": "sihek"},
    "hidup": {"default": "iduik"},
    "mati": {"default": "mati"},
    "tidur": {"default": "lalok"},
    "bangun": {"default": "jago"},
    "duduk": {"default": "duduak"},
    "berdiri": {"default": "tagak"},
    "pergi": {"default": "pai"},
    "datang": {"default": "datang"},
    "pulang": {"default": "pulang"},
    "masuk": {"default": "masuak"},
    "keluar": {"default": "kalua"},
    "naik": {"default": "naiak"},
    "turun": {"default": "turun"},
    "jatuh": {"default": "jatuah"},
    "terbang": {"default": "tabang"},
    "lari": {"default": "balari"},
    "jalan": {"default": "jalan"},
    "berjalan": {"default": "bajalan"},
    "lihat": {"default": "caliak"},
    "melihat": {"default": "mancoliak"},
    "dengar": {"default": "danga"},
    "mendengar": {"default": "mandanga"},
    "bicara": {"default": "bakecek"},
    "bilang": {"default": "kecek"},
    "katakan": {"default": "sabuik"},
    "tanya": {"default": "tanyo"},
    "jawab": {"default": "jawek"},
    "kerja": {"default": "karajo"},
    "bekerja": {"default": "bakarajo"},
    "belajar": {"default": "baraja"},
    "ajar": {"default": "aja"},
    "cari": {"default": "cari"},
    "mencari": {"default": "mancari"},
    "ambil": {"default": "ambiak"},
    "mengambil": {"default": "maambiak"},
    "beri": {"default": "agiah"},
    "kasih": {"default": "agiah"},
    "beli": {"default": "bali"},
    "membeli": {"default": "mambali"},
    "jual": {"default": "jua"},
    "menjual": {"default": "manjua"},
    "pakai": {"default": "pakai"},
    "simpan": {"default": "simpan"},
    "buka": {"default": "bukak"},
    "tutup": {"default": "tutuik"},
    "mulai": {"default": "mulai"},
    "selesai": {"default": "salasai"},
    "tahu": {"default": "tau"},
    "mengerti": {"default": "mangarti"},
    "ingat": {"default": "ingek"},
    "lupa": {"default": "lupo"},
    "orang": {"default": "urang"},
    "teman": {"default": "kawan"},
    "sahabat": {"default": "kawan"},
    "saudara": {"default": "dunsanak"},
    "keluarga": {"default": "kaluargo"},
    "ayah": {"default": "apak"},
    "bapak": {"default": "apak"},
    "ibu": {"default": "amak"},
    "mama": {"default": "amak"},
    "kakak": {"default": "uda"},
    "abang": {"default": "uda"},
    "adik": {"default": "adiak"},
    "anak": {"default": "anak"},
    "rumah": {"default": "rumah"},
    "kampung": {"default": "kampuang"},
    "desa": {"default": "nagari"},
    "kota": {"default": "koto"},
    "uang": {"default": "pitih"},
    "duit": {"default": "pitih"},
    "harga": {"default": "harago"},
    "air": {"default": "aia"},
    "angin": {"default": "angin"},
    "hujan": {"default": "ujan"},
    "matahari": {"default": "matoari"},
    "malam": {"default": "malam"},
    "pagi": {"default": "pagi"},
    "siang": {"default": "tangah hari"},
    "sore": {"default": "patang"},
    "hari": {"default": "hari"},
    "sekarang": {"default": "kini"},
    "nanti": {"default": "beko"},
    "besok": {"default": "bisuak"},
    "kemarin": {"default": "kapatang"},
    "tadi": {"default": "cako"},
    "sering": {"default": "acok"},
    "jarang": {"default": "jarang"},
    "selalu": {"default": "salalu"},
    "terus": {"default": "taruih"},
    "baju": {"default": "baju"},
    "nasi": {"default": "nasi"},
    "ikan": {"default": "lauak"},
    "daging": {"default": "dagiang"},
    "telur": {"default": "talua"},
    "garam": {"default": "garam"},
    "gula": {"default": "gulo"},
    "kopi": {"default": "kopi"},
    "mobil": {"default": "oto"},
    "kereta": {"default": "kareta"},
    "sepeda": {"default": "kareta angin"},
    "kabar": {"default": "kaba"},
    "berita": {"default": "kaba"},
    "cerita": {"default": "carito"},
    "kata": {"default": "kato"},
    "nama": {"default": "namo"},
    "cara": {"default": "caro"},
    "tempat": {"default": "tampek"},
    "waktu": {"default": "wakatu"},
    "dunia": {"default": "dunia"},
    "hati": {"default": "ati"},
    "mata": {"default": "mato"},
    "tangan": {"default": "tangan"},
    "kaki": {"default": "kaki"},
    "kepala": {"default": "kapalo"},
    "mulut": {"default": "muncuang"},
    "perut": {"default": "paruik"},
    "selamat": {"default": "salamaik"},
    "terima": {"default": "tarimo"},
    "salam": {"default": "salam"},
    "halo": {"default": "halo"},
    "semuanya": {"default": "sadonyo"},
    "bersama": {"default": "basamo"},
    "bermain": {"default": "bamain"},
    "berangkat": {"default": "barangkek"},
    "berhenti": {"default": "baranti"},
    "terlihat": {"default": "tacaliak"},
    "terjadi": {"default": "tajadi"},
    "terlalu": {"default": "talalu"},
    "terbaik": {"default": "tarancak"},
    "membantu": {"default": "mambantu"},
    "membuat": {"default": "mambuek"},
    "menjaga": {"default": "manjago"},
    "mengajak": {"default": "maajak"},
    "menunggu": {"default": "manunggu"},
    "mendapat": {"default": "mandapek"},
    "menjadi": {"default": "manjadi"},
    "merasa": {"default": "maraso"},
    "menggunakan": {"default": "mamakai"},
    "memilih": {"default": "mamiliah"},
    "belajar": {"default": "baraja"},
    "cerdas": {"default": "cadiak"},
    "kuat": {"default": "kuek"},
    "penuh": {"default": "panuah"},
    "lurus": {"default": "luruih"},
    "habis": {"default": "abih"},
    "hilang": {"default": "ilang"},
    "salah": {"default": "salah"},
    "benar": {"default": "bana"},
    "betul": {"default": "batua"},
}

# Protected loanwords / acronyms / Indonesian terms we should NOT mangle with suffix/prefix heuristics
KEEP_WORDS = {
    "arkus", "tutur", "audio", "studio", "video", "youtube", "podcast", "preview", "upload",
    "browser", "python", "server", "client", "api", "json", "wav", "mp3", "mp4", "onnx",
    "model", "voice", "clone", "minang", "indonesia", "jakarta", "padang", "bukittinggi",
    "pariaman", "payakumbuh", "sumatera", "sumatra", "barat", "bro", "ok", "oke", "rupiah",
    "dunia", "media", "radio", "kado", "toko", "foto", "demo", "solo", "indo", "halo",
}

# Explicit IPA overrides for high-frequency Minang words (mapped strictly to Tutur's phoneme_id_map)
MINANG_IPA_LEXICON: dict[str, str] = {
    "indak": "ˈindaʔ",
    "ndak": "ndaʔ",
    "rancak": "rˈantʃaʔ",
    "elok": "ˈɛloʔ",
    "ketek": "kˈɛtɛʔ",
    "saketek": "sakˈɛtɛʔ",
    "awak": "ˈawaʔ",
    "sanak": "sˈanaʔ",
    "apak": "ˈapaʔ",
    "amak": "ˈamaʔ",
    "dunsanak": "dunsˈanaʔ",
    "baralek": "barˈalɛʔ",
    "kecek": "kˈɛtʃɛʔ",
    "bakecek": "bakˈɛtʃɛʔ",
    "duduak": "dˈuduəʔ",
    "masuak": "mˈasuəʔ",
    "kalua": "kˈaluə",
    "jatuah": "dʒˈatuəh",
    "jauah": "dʒˈauəh",
    "putiah": "pˈutiəh",
    "barasiah": "barˈasiəh",
    "kasiah": "kˈasiəh",
    "iduik": "ˈiduiʔ",
    "sabuik": "sˈabuiʔ",
    "tutuik": "tˈutuiʔ",
    "takuik": "tˈakuiʔ",
    "paruik": "parˈuiʔ",
    "taruih": "tarˈuih",
    "luruih": "lurˈuih",
    "pitih": "pˈitih",
    "labiah": "lˈabiəh",
    "paliang": "pˈaliəŋ",
    "kuniang": "kˈuniəŋ",
    "sampiang": "sˈampiəŋ",
    "dagiang": "dˈaɡiəŋ",
    "kanai": "kˈanai",
    "salamaik": "salamˈaiʔ",
    "barangkek": "barˈaŋkɛʔ",
    "dapek": "dˈapɛʔ",
    "capek": "tʃˈapɛʔ",
    "lambek": "lˈambɛʔ",
    "dakek": "dˈakɛʔ",
    "ampek": "ˈampɛʔ",
    "angek": "ˈaŋɛʔ",
    "ingek": "ˈiŋɛʔ",
    "jawek": "dʒˈawɛʔ",
    "tampek": "tˈampɛʔ",
    "buek": "bˈuɛʔ",
    "kuek": "kˈuɛʔ",
    "sajuak": "sˈadʒuəʔ",
    "buruak": "bˈuruəʔ",
    "untuak": "ˈuntuəʔ",
    "caliak": "tʃˈaliəʔ",
    "tacaliak": "tatʃˈaliəʔ",
    "ambiak": "ˈambiəʔ",
    "adiak": "ˈadiəʔ",
    "cadiak": "tʃˈadiəʔ",
    "sakik": "sˈakiʔ",
    "paik": "pˈaiʔ",
    "naiak": "nˈaiəʔ",
    "padeh": "pˈadɛh",
    "maleh": "mˈalɛh",
    "sihek": "sˈihɛʔ",
    "pandak": "pˈandaʔ",
    "sabanta": "sabˈanta",
    "sadonyo": "sadˈoɲo",
    "baa": "bˈaː",
    "kaba": "kˈaba",
    "ambo": "ˈambo",
    "denai": "dˈɛnai",
    "aden": "ˈadɛn",
    "waang": "wˈaːŋ",
    "kito": "kˈito",
    "apo": "ˈapo",
    "sia": "sˈia",
    "bilo": "bˈilo",
    "sajo": "sˈadʒo",
    "bana": "bˈana",
    "nio": "nˈio",
    "handak": "hˈandaʔ",
    "buliah": "bˈuliəh",
    "karajo": "karˈadʒo",
    "bakarajo": "bakarˈadʒo",
    "tarimo": "tarˈimo",
    "kapatang": "kapˈataŋ",
    "bisuak": "bˈisuəʔ",
    "beko": "bˈɛko",
    "kini": "kˈini",
    "cako": "tʃˈako",
    "acok": "ˈatʃoʔ",
    "aia": "ˈaiə",
    "talua": "tˈaluə",
    "lauak": "lˈauəʔ",
    "ratuih": "rˈatuih",
    "puluah": "pˈuluəh",
    "tujuah": "tˈudʒuəh",
    "ciek": "tʃˈiɛʔ",
    "duo": "dˈuo",
    "tigo": "tˈigo",
    "limo": "lˈimo",
    "anam": "ˈanam",
    "salapan": "salˈapan",
    "sambilan": "sambˈilan",
    "sapuluah": "sapˈuluəh",
    "saratuih": "sarˈatuih",
    "harago": "harˈaɡo",
    "nagari": "naɡˈari",
    "kampuang": "kˈampuəŋ",
    "muncuang": "mˈuntʃuəŋ",
}

_UNITS_ID = ["nol", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh", "delapan", "sembilan"]
_UNITS_MINANG = ["nol", "ciek", "duo", "tigo", "ampek", "limo", "anam", "tujuah", "salapan", "sambilan"]


def _int_to_words(n: int, minang: bool = False) -> str:
    units = _UNITS_MINANG if minang else _UNITS_ID
    ratus = "ratuih" if minang else "ratus"
    puluh = "puluah" if minang else "puluh"
    belas = "baleh" if minang else "belas"
    seribu = "saribu" if minang else "seribu"
    seratus = "saratuih" if minang else "seratus"
    sepuluh = "sapuluah" if minang else "sepuluh"
    sebelas = "sabaleh" if minang else "sebelas"

    if n < 0:
        return ("minus " if not minang else "kurang ") + _int_to_words(-n, minang)
    if n < 10:
        return units[n]
    if n == 10:
        return sepuluh
    if n == 11:
        return sebelas
    if n < 20:
        return f"{units[n - 10]} {belas}"
    if n < 100:
        tens, rem = divmod(n, 10)
        return f"{units[tens]} {puluh}" + (f" {units[rem]}" if rem else "")
    if n < 200:
        rem = n - 100
        return seratus + (f" {_int_to_words(rem, minang)}" if rem else "")
    if n < 1000:
        hundreds, rem = divmod(n, 100)
        return f"{units[hundreds]} {ratus}" + (f" {_int_to_words(rem, minang)}" if rem else "")
    if n < 2000:
        rem = n - 1000
        return seribu + (f" {_int_to_words(rem, minang)}" if rem else "")
    if n < 1_000_000:
        thousands, rem = divmod(n, 1000)
        return f"{_int_to_words(thousands, minang)} ribu" + (f" {_int_to_words(rem, minang)}" if rem else "")
    if n < 1_000_000_000:
        millions, rem = divmod(n, 1_000_000)
        return f"{_int_to_words(millions, minang)} juta" + (f" {_int_to_words(rem, minang)}" if rem else "")
    billions, rem = divmod(n, 1_000_000_000)
    return f"{_int_to_words(billions, minang)} miliar" + (f" {_int_to_words(rem, minang)}" if rem else "")


def normalize_numbers(text: str, minang: bool = False) -> str:
    """Expand Rupiah currency, times, and integers into spoken Indonesian or Minang words."""

    def repl_rp(match: re.Match[str]) -> str:
        raw = match.group(1).replace(".", "").replace(",", "")
        try:
            return f"{_int_to_words(int(raw), minang)} rupiah"
        except ValueError:
            return match.group(0)

    def repl_time(match: re.Match[str]) -> str:
        hh, mm = int(match.group(1)), int(match.group(2))
        if mm == 0:
            return f"{_int_to_words(hh, minang)} tepat"
        return f"{_int_to_words(hh, minang)} liwaik {_int_to_words(mm, minang)}" if minang else f"{_int_to_words(hh, minang)} lewat {_int_to_words(mm, minang)}"

    def repl_num(match: re.Match[str]) -> str:
        token = match.group(0)
        clean = token.replace(".", "")
        if not clean.isdigit() or len(clean) > 10:
            return token
        # Preserve phone-like leading-zero numbers as digit-by-digit
        if clean.startswith("0") and len(clean) > 1:
            units = _UNITS_MINANG if minang else _UNITS_ID
            return " ".join(units[int(d)] for d in clean)
        return _int_to_words(int(clean), minang)

    out = re.sub(r"\bRp\s*([0-9][0-9.]*)(?:,00)?\b", repl_rp, text, flags=re.IGNORECASE)
    out = re.sub(r"\bpukul\s+(\d{1,2})[:.](\d{2})\b", lambda m: "pukua " + repl_time(m) if minang else "pukul " + repl_time(m), out, flags=re.IGNORECASE)
    out = re.sub(r"\b\d{1,3}(?:\.\d{3})+\b|\b\d+\b", repl_num, out)
    return out


def _match_case(source: str, replacement: str) -> str:
    if source.isupper() and len(source) > 1:
        return replacement.upper()
    if source[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def _apply_regional_variant(word: str, dialect: str) -> str:
    if dialect == "agam":
        if word.endswith("ai") and len(word) > 3 and word not in {"mulai", "pandai", "denai"}:
            return word[:-2] + "e"
        if word.endswith("au") and len(word) > 3 and word not in {"atau"}:
            return word[:-2] + "o"
    elif dialect == "pariaman":
        if word == "kamu":
            return "waang"
    return word


def adapt_indonesian_to_minang(text: str, dialect: str = "padang") -> str:
    """Convert Indonesian text into Minangkabau lexical and morphological forms."""
    if dialect not in MINANG_DIALECTS:
        dialect = "padang"

    out = normalize_numbers(text, minang=True)

    # 1. Longest-first phrase replacements
    for phrase in sorted(PHRASE_MAP, key=len, reverse=True):
        entry = PHRASE_MAP[phrase]
        target = entry.get(dialect, entry["default"])
        pattern = re.compile(rf"(?<!\w){re.escape(phrase)}(?!\w)", re.IGNORECASE)
        out = pattern.sub(lambda m, t=target: _match_case(m.group(0), t), out)

    # 2. Word-level replacement + productive Minang affix adaptation
    def replace_word(match: re.Match[str]) -> str:
        orig = match.group(0)
        low = orig.lower()
        if low in WORD_MAP:
            entry = WORD_MAP[low]
            mapped = entry.get(dialect, entry["default"])
            return _match_case(orig, _apply_regional_variant(mapped, dialect))
        if low in KEEP_WORDS or orig.isupper() or len(low) <= 3:
            return orig

        # Skip English-looking spellings
        if any(sub in low for sub in ("th", "sh", "qu", "ck", "oo", "ee", "tion", "ing")):
            return orig

        candidate = low
        if candidate.endswith("nya") and len(candidate) > 5:
            stem = candidate[:-3]
            if stem in WORD_MAP:
                stem = WORD_MAP[stem].get(dialect, WORD_MAP[stem]["default"])
            candidate = stem + "nyo"
        if candidate.startswith("ber") and len(candidate) > 6:
            candidate = "ba" + candidate[3:]
        elif candidate.startswith("ter") and len(candidate) > 6:
            candidate = "ta" + candidate[3:]

        candidate = _apply_regional_variant(candidate, dialect)
        return _match_case(orig, candidate)

    out = re.sub(r"\b[A-Za-zÀ-ÖØ-öø-ÿ]+\b", replace_word, out)

    if dialect == "pariaman" and out.strip() and not out.strip().endswith(("mah", "mah.", "mah!", "mah?")):
        pass
    return out


_VOWELS = set("aeiou")


def minang_word_to_ipa(word: str, dialect: str = "padang") -> str:
    """Convert a single Minang word into Piper/espeak-compatible IPA phonemes."""
    low = word.lower()
    if low in MINANG_IPA_LEXICON:
        ipa = MINANG_IPA_LEXICON[low]
        if dialect == "agam":
            if low.endswith("ai") and ipa.endswith("ai"):
                ipa = ipa[:-2] + "ɛ"
            elif low.endswith("au") and ipa.endswith("au"):
                ipa = ipa[:-2] + "o"
        return ipa

    # Digraph & phonological Minang G2P
    s = low
    # Specific Minang endings and vowel clusters before final consonant
    s = re.sub(r"uik$", "uiʔ", s)
    s = re.sub(r"uih$", "uih", s)
    s = re.sub(r"uak$", "uəʔ", s)
    s = re.sub(r"uah$", "uəh", s)
    s = re.sub(r"uang$", "uəŋ", s)
    s = re.sub(r"uak", "uəʔ", s)
    s = re.sub(r"iak$", "iəʔ", s)
    s = re.sub(r"iah$", "iəh", s)
    s = re.sub(r"iang$", "iəŋ", s)
    s = re.sub(r"aik$", "aiʔ", s)
    s = re.sub(r"([aeou])k$", r"\1ʔ", s)
    s = re.sub(r"ek$", "ɛʔ", s)
    s = re.sub(r"eh$", "ɛh", s)
    s = re.sub(r"ok$", "oʔ", s)
    if dialect == "agam":
        s = re.sub(r"ai$", "ɛ", s)
        s = re.sub(r"au$", "o", s)

    # Digraphs -> IPA matching Tutur's espeak-ng id inventory
    tokens: list[str] = []
    i = 0
    while i < len(s):
        pair = s[i : i + 2]
        if pair == "ng":
            tokens.append("ŋ")
            i += 2
        elif pair == "ny":
            tokens.append("ɲ")
            i += 2
        elif pair == "sy":
            tokens.append("ʃ")
            i += 2
        elif pair == "kh":
            tokens.append("x")
            i += 2
        else:
            ch = s[i]
            if ch == "c":
                tokens.extend(["t", "ʃ"])
            elif ch == "j":
                tokens.extend(["d", "ʒ"])
            elif ch == "g":
                tokens.append("ɡ")
            elif ch == "y":
                tokens.append("j")
            elif ch == "q":
                tokens.append("k")
            elif ch == "e":
                # In Minang, 'e' in closed/stressed syllables is generally open-mid /ɛ/ (ketek, elok, baralek)
                tokens.append("ɛ")
            else:
                tokens.append(ch)
            i += 1

    # Insert primary stress marker ˈ before penultimate vowel nucleus (or first vowel for 1-syllable)
    vowel_indices = [idx for idx, tok in enumerate(tokens) if tok in {"a", "e", "ɛ", "ə", "i", "o", "ɔ", "u"}]
    if len(vowel_indices) >= 2:
        stress_at = vowel_indices[-2]
        tokens.insert(stress_at, "ˈ")
    elif len(vowel_indices) == 1:
        tokens.insert(vowel_indices[0], "ˈ")

    return "".join(tokens)


def is_minang_phonetic_word(word: str) -> bool:
    """Decide whether a word needs Minang G2P override instead of default espeak-ng id."""
    low = word.lower()
    if low in KEEP_WORDS:
        return False
    if low in MINANG_IPA_LEXICON:
        return True
    if any(low.endswith(sfx) for sfx in ("ak", "ek", "ok", "ik", "uk", "uah", "uak", "iah", "iak", "uik", "uih", "nyo")):
        return True
    if low.endswith("o") and len(low) >= 3 and low not in {"halo", "studio", "audio", "video", "radio", "foto", "toko", "kado", "indo", "bro", "solo", "demo"}:
        return True
    return False


def to_piper_minang_markup(text: str, dialect: str = "padang", mode: str = "auto") -> tuple[str, str, list[dict[str, str]]]:
    """Produce (minang_text, piper_text_with_ipa_blocks, phoneme_breakdown).

    When mode == 'id', returns standard Indonesian with normalized numbers and no Minang rewrite.
    When mode == 'phonetic', preserves input words and injects Minang IPA [[...]] blocks.
    When mode in ('auto', 'translate'), translates Indonesian -> Minang first, then injects IPA blocks.
    """
    if mode not in MINANG_MODES:
        mode = "auto"

    if mode == "id":
        normalized = normalize_numbers(text, minang=False)
        return normalized, normalized, []

    if mode in ("auto", "translate"):
        adapted = adapt_indonesian_to_minang(text, dialect=dialect)
    else:
        adapted = normalize_numbers(text, minang=True)

    breakdown: list[dict[str, str]] = []

    def repl_token(match: re.Match[str]) -> str:
        word = match.group(1)
        punct = match.group(2) or ""
        if not is_minang_phonetic_word(word):
            return word + punct
        ipa = minang_word_to_ipa(word, dialect=dialect)
        breakdown.append({"word": word, "ipa": ipa})
        return f"[[{ipa}{punct}]]"

    piper_markup = re.sub(r"\b([A-Za-zÀ-ÖØ-öø-ÿ]+)([.,!?;:]*)", repl_token, adapted)
    piper_markup = re.sub(r"\]\]\s+\[\[", " ", piper_markup)
    return adapted, piper_markup, breakdown


@dataclass
class DialectAnalysis:
    source_text: str
    minang_text: str
    piper_markup: str
    dialect: str
    mode: str
    phoneme_overrides: list[dict[str, str]]

    def to_dict(self) -> dict:
        return {
            "source_text": self.source_text,
            "minang_text": self.minang_text,
            "piper_markup": self.piper_markup,
            "dialect": self.dialect,
            "mode": self.mode,
            "phoneme_overrides": self.phoneme_overrides,
        }


def analyze_minang(text: str, dialect: str = "padang", mode: str = "auto") -> DialectAnalysis:
    minang_text, piper_markup, overrides = to_piper_minang_markup(text, dialect=dialect, mode=mode)
    return DialectAnalysis(
        source_text=text,
        minang_text=minang_text,
        piper_markup=piper_markup,
        dialect=dialect,
        mode=mode,
        phoneme_overrides=overrides,
    )
