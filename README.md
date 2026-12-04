# ARKUS Video Engine

**Membuat Segalanya jadi Mudah**

Prototipe Windows untuk mengubah storyboard JSON, naskah, dan media lokal menjadi MP4. Dashboard, API, dan CLI memakai mesin yang sama. Jalur FFmpeg mendukung komposisi multi-scene (`xfade`), Global Audio Bus (anti-drift, auto-ducking), animasi keyframe dengan easing, custom font, dan encoder software/Intel Quick Sync. Jalur native `fframes` CPU dan Vulkan (`--release`) mendukung teks, bentuk, gambar, video, waveform, counter, subtitle, serta `AudioMap`.

## Mulai

Butuh Python 3.10+ serta `ffmpeg` dan `ffprobe` pada PATH. Renderer memakai font Segoe UI dan Consolas dari instalasi Windows. Pillow dan NumPy hanya diperlukan untuk membuat ulang aset dan menjalankan pemeriksaan demo.

```powershell
.\start.bat
```

Buka [dashboard lokal](http://127.0.0.1:8765). Gunakan `.\stop.bat` dari terminal lain. `.\start.bat --port 8766` memilih port alternatif. Dashboard bind IPv4 loopback. Server menyimpan proyek, job, hasil MP4, dan log ke workspace. Simpan perubahan melalui **Simpan proyek** atau **Unduh JSON** sebelum membuka template lain.

## CLI

```powershell
.\arkus-video.cmd templates
.\arkus-video.cmd status
.\arkus-video.cmd validate demos/01-brand.json
.\arkus-video.cmd preview demos/01-brand.json -o output/brand-preview.mp4
.\arkus-video.cmd render demos/01-brand.json -o output/brand-final.mp4
.\arkus-video.cmd benchmark
```

Panggil `python arkus_video.py` jika menjalankan CLI dari shell lintas platform bergaya POSIX. Renderer saat ini memakai font Windows dan diuji pada Windows. Stdout berisi satu objek JSON hasil. Stderr memuat NDJSON untuk progres dan hasil tiap ulangan benchmark. Kode keluar `0` berarti berhasil, `2` input tidak valid, `3` operasi gagal, dan `130` interupsi keyboard.

## Format proyek

Gunakan [JSON Schema](engine/project.schema.json) dan [contoh storyboard](demos/01-brand.json). Koordinat X/Y dan ukuran media berupa proporsi kanvas. Ukuran teks memakai proporsi sisi terpendek. Scene disusun berurutan. `start` dan `end` relatif terhadap scene, sedangkan `keyframes[].time` relatif terhadap awal layer. `transition: "fade"` melakukan fade ke/dari hitam di batas scene. Nilai `branding` menyimpan metadata dan dapat diterapkan dengan memilih detail pada layer.

Layer yang tersedia mencakup teks, subtitle, persegi/lingkaran (`shape`), gambar, video, audio, waveform, dan counter. Subtitle dirender ke gambar dan audio dicampur lewat Global Audio Bus ke AAC stereo (`audioDucking: true` menurunkan BGM otomatis saat narasi aktif). Layer video mendukung `volume`, `loop`, `speed`, dan `holdLastFrame`. Animasi mencakup `fadeIn`, `rise`, `slideLeft` serta keyframe `x`, `y`, `opacity`, `scale` dengan pilihan easing (`linear`, `easeIn`, `easeOut`, `easeInOut`). Transisi scene mendukung `cut`, `fade`, `dissolve`, `slideLeft`, `slideRight`, `wipeLeft`, dan `wipeRight`. Nama file aset memakai path relatif di folder `assets/`; contoh `art/orbit.jpg` atau font custom di `assets/fonts/`.

Atur `export.backend` menjadi `fframes-cpu` atau `fframes-gpu` untuk merender melalui `arkus-native-renderer` (`--release`) dengan dukungan rasio 16:9, 9:16, 1:1, 4:3, dan 4:5 (H.264/H.265 software atau Intel Quick Sync). [Contoh native](projects-example/native-title.json). [Cara build](docs/02_INSTALLATION.md).

## Workflow untuk agen

### Media untuk adegan

Buka **Perpustakaan aset → Unggah media** untuk memasukkan beberapa file lokal sekaligus. Galeri menampilkan thumbnail foto, grafik raster, dan cuplikan video. Buka **Editor scene → Pilih aset untuk adegan** untuk melihat saran berdasarkan judul dan teks adegan. Gambar atau video bisa mengganti visual utama atau ditambahkan sebagai layer. Audio ditambahkan sebagai layer tersendiri.

Tab **Wikimedia Commons** mencari gambar dan video pendek menggunakan kata kunci yang dimasukkan. Aset yang dipilih disalin ke pustaka lokal bersama nama pembuat, tautan sumber, dan informasi lisensi yang tersedia. Unggahan mendukung PNG/JPG/WebP, MP4/MOV/WebM/OGV, dan WAV/MP3/M4A/AAC/FLAC hingga 128 MiB per file.

**Impor naskah** di dashboard menerima TXT, Markdown, DOCX, dan teks yang ditempel. Setiap paragraf teks polos atau bagian di bawah heading adegan menjadi scene. Gunakan `# Judul` untuk judul dan `## Nama adegan` untuk membagi naskah Markdown. Word memakai paragraf dan gaya Title atau Heading. Naskah menjadi storyboard dengan tipografi, caption, timeline, dan narasi Indonesia lokal. Pilih preset F1, M1, atau **Tanpa suara**. Mode **Otomatis** memakai F1 saat model Supertonic lokal tersedia. Durasi rangkaian subtitle mengikuti audio, dan perpindahan caption di dalam satu kalimat memakai estimasi dari panjang teks. Storyboard bisa diedit, dipratinjau, dan diunduh sebagai JSON. Impor ini memakai tata letak tipografi dan batas proyek 120 detik.

```powershell
.\arkus-video.cmd import-script projects-example/naskah-topikini.md -o projects/bumi-dari-orbit.json
.\arkus-video.cmd preview projects/bumi-dari-orbit.json -o output/bumi-dari-orbit.mp4
```

Pilih **Arset Kusnadi · Audio8 lokal** di kolom **Narasi Indonesia** untuk memakai profil suara Arset. Profil referensi dan model tersimpan di `.runtime/` pada komputer ini. ARKUS membuat WAV dari naskah, menyimpannya di `assets/generated-voice/`, dan menyesuaikan durasi adegan serta caption dengan hasil audio. Waktu proses di CPU bergantung pada panjang naskah. Dari CLI, tambahkan `--voice arset`.

Kolom **Narasi Indonesia** juga menyediakan empat suara bawaan [Tutur v1](https://github.com/faisalburhanudin/tutur/releases/tag/v1) karya Faisal Burhanudin ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). Dari CLI, gunakan `--voice tutur-f1`, `tutur-f2`, `tutur-f3`, atau `tutur-m1`. Model `tutur.onnx` dan `tutur.onnx.json` dibaca dari `.runtime/tutur-v1/` dan diproses dengan [Piper 1.8.0](https://pypi.org/project/piper-tts/1.8.0/) di `.runtime/tutur-venv/`.

Impor naskah memasangkan ilustrasi dari pustaka lokal jika topik adegan cocok. Contoh yang tersedia mencakup diagram layang-layang, foto Bumi dari orbit, dan siklus air. Topik di luar pustaka memakai template tipografi dan menampilkan pemberitahuan. [Contoh naskah layang-layang](projects-example/naskah-layang-layang.md).

Contoh prompt **Buat bumper 5 detik 16:9 dengan tulisan ARKUS dan aksen emas.**

1. Ambil struktur template dan rancang satu scene. Sampel storyboard siap render ada di [projects-example/bumper.json](projects-example/bumper.json).
2. Siapkan aset lokal dan masukkan path relatif pada properti `src`.
3. Validasi. Baca `error.location` dari hasil CLI untuk menemukan bidang yang perlu diperbaiki.
4. Render preview, buka MP4, lalu periksa frame perubahan scene dan subtitle. Gunakan FFprobe untuk memeriksa jumlah frame serta durasi stream.
5. Render MP4 final dan ulangi pemeriksaan. Skill [arkus-video-engine](skills/arkus-video-engine/SKILL.md) mendeskripsikan alur yang sama untuk Codex, Claude Code, dan agen lain yang dapat menjalankan CLI.

## Demo dan API

Enam storyboard siap edit tersedia dalam [demos](demos/). Media lokal termasuk artwork, musik, WAV narasi dan foto arsip beratribusi. Gunakan [catatan aset](assets/ATTRIBUTION.md) saat menyalin atau menerbitkan hasil. Untuk regenerasi, jalankan `python demos/build_assets.py` dan `python demos/build_storyboards.py`. Storyboard kembali memakai WAV yang sudah ada. Atur `ARKUS_ESPEAK` ke executable eSpeak NG jika ingin menghasilkan ulang seluruh narasi Indonesia.

Lihat [OpenAPI](api/openapi.json) dan [catatan integrasi lokal](docs/04_API_INTEGRATION.md). Ringkasan hasil ada di [laporan akhir misi](docs/MISSION_01_FINAL_REPORT.md).
