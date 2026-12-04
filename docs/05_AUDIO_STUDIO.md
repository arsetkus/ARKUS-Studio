# ARKUS Audio Studio

Aplikasi Audio Studio modular lokal (Web UI + REST API + OpenAPI 3.1 + Python SDK + CLI) yang membongkar model **Tutur v1** (`https://github.com/faisalburhanudin/tutur`), menambahkan dukungan **penggantian suara** (*Voice Cloning* "Suara Saya" + *Custom ONNX Model*), serta mesin **Dialek & Fonetik Bahasa Minang**.

## Menjalankan Audio Studio

```powershell
.\start-audio-studio.bat
```

Buka `http://127.0.0.1:8770` (Swagger OpenAPI di `http://127.0.0.1:8770/docs`). Untuk menghentikan dari terminal lain:

```powershell
.\stop-audio-studio.bat
```

## Bedah Model Tutur v1 (`faisalburhanudin/tutur`)

- **Arsitektur**: Piper medium (VITS), warm-start dari checkpoint LibriTTS-R medium, diekspor ke ONNX terkuantisasi **int8** (`~20.35 MB`, `22.05 kHz`) agar sangat cepat di CPU (`< 1 detik` per kalimat setelah load awal).
- **Pipeline Training Tutur**:
  1. **Text**: Sahabat-AI menghasilkan kalimat Indonesia (santai, formal, angka, istilah ID vs MY).
  2. **Speech Teacher**: `VoxCPM2` meng-clone 42 referensi suara penutur asli Indonesia (FLEURS, Common Voice 19, LibriVox Indonesia), disaring dengan Whisper (`id_share >= 0.9`, `CER <= 0.1`, pitch `0.8-1.25x`).
  3. **Training**: `piper.train` pada 4 speaker (`lv_3205`, `lv_2814`, `1271_1831`, `1467_2394`).
  4. **Quantization**: Bobot `>= 4096` parameter dikuantisasi ke `int8` dengan node `DequantizeLinear`.
- **Cara Mengganti Suara**:
  1. **Instan (Zero-Shot Voice Cloning via Audio8)**: Rekam mikrofon atau unggah sampel 5–15 detik suara Anda di tab **Suara Saya**, lalu langsung pakai untuk teks Indonesia maupun Minang.
  2. **Custom Model Tutur (`.onnx`)**: Latih model Piper baru menggunakan **Workshop Bundle** (`train_tutur_custom.py` + `export_tutur_int8.py`) lalu pasang `.onnx` + `.onnx.json` di tab **Bongkar Tutur & Model Kustom** untuk kecepatan `<1 detik`.

## Dialek Bahasa Minang

Audio Studio menyediakan 4 varian dialek Minang (`padang`, `agam`, `pariaman`, `payakumbuh`) dengan dua tahap:
1. **Adaptasi Leksikon & Afiks**: Mengubah kosakata Indonesia ke Minang (termasuk angka & mata uang `Rp`, afiks `ber- -> ba-`, `ter- -> ta-`, `-nya -> -nyo`).
2. **Minang G2P -> Piper IPA (`[[...]]`)**: Mengatasi kelemahan `espeak-ng -v id` dengan menyisipkan fonem IPA akurat yang didukung `tutur.onnx` — termasuk hentian glotis `-k -> ʔ` (*indak, rancak, ketek*), diftong/luncuran `-ua- / -ia- / -ui-` (*duduak, putiah, iduik*), serta vokal terbuka `ɛ`.

## Integrasi ke Aplikasi Video Generator Lain

Base URL: `http://127.0.0.1:8770` (CORS diizinkan untuk seluruh origin `localhost` / `127.0.0.1`).

| Endpoint | Fungsi |
|---|---|
| `GET /api/v1/voices` | Daftar semua suara (Tutur, Kustom ONNX, Voice Clone, Supertonic) |
| `POST /api/v1/dialect/minang` | Pratinjau adaptasi teks & IPA Minang |
| `POST /api/v1/tts` | Generate satu klip audio (WAV/MP3/M4A/OGG) + waveform peaks |
| `POST /api/v1/tts/batch` | Antrean multi-cue -> WAV per cue + `stitched.wav` + `SRT/VTT` + `manifest.json` |
| `POST /api/v1/profiles` | Buat profil suara baru dari rekaman / file audio |
| `GET /api/v1/models/tutur-dissect` | Laporan bedah arsitektur Tutur v1 |
| `POST /api/v1/models/import` | Pasang model Piper/Tutur `.onnx` kustom |
| `POST /api/v1/workshop/bundle` | Bangun paket training `.zip` dari profil suara |

### Contoh Integrasi ARKUS Video Engine

```powershell
.\arkus-video.cmd import-script projects-example\naskah-topikini.md --voice audio-studio:tutur-f1 --dialect padang -o projects\topikini-minang.json
```
