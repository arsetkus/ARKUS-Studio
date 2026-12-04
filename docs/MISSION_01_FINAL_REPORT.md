# ARKUS Video Engine · Mission 01

**CONDITIONAL GO** untuk produksi internal dan evaluasi teknis lanjutan. Native fframes merender proyek JSON teks dan bentuk lewat CPU serta Intel Vulkan. Adapter FFmpeg menangani media, narasi, subtitle, dan export H.265. Penggunaan input di luar lingkungan lokal tepercaya memerlukan tindak lanjut advisory, isolasi dan pengujian tambahan.

**2 Desember 2026 WIB** · Windows 11, i7-1355U, Intel UHD Graphics, RAM 15,63 GiB terdeteksi, SSD 1 TB. Working directory `D:\studio-ai\fframes` menunjuk ke workspace `D:\ARKUS\Video-Engine` lewat junction. Source upstream terkunci di fframes v1.3.0 commit `69174f0187b5d8e92329246898f70250b59f08f2`.

| Gate | Status | Bukti pengujian | Catatan |
|---|---|---|---|
| 1. Repository dan keamanan | PARTIAL | [Audit](01_REPOSITORY_AUDIT.md), inventaris 534 paket lockfile, pemeriksaan OSV atas 486 koordinat | 11 versi paket cocok dengan advisori. Analisis penggunaan API terdampak dan notice distribusi belum lengkap |
| 2. Instalasi | PASS | [Instalasi](02_INSTALLATION.md), smoke native lulus, contoh H.264 CPU dan Vulkan valid | Toolchain lokal, Windows SDK dipasang oleh installer Microsoft |
| 3. Benchmark hardware | PASS | [Benchmark](03_BENCHMARK.md), 30 ulangan FFmpeg dan 50 uji native lulus | Dua uji native Quick Sync awal gagal dengan YUV420P. Pengujian NV12 lulus |
| 4. Demo profesional | PASS | [Contact sheet](../screenshots/demo-contact-sheet.jpg), [QA decode dan narasi](../screenshots/demo-qa.json) | Enam MP4 H.264 + AAC. Topikini berlabel simulasi. Open World memakai footage asli ARKUS dengan kredit peta |
| 5. JSON-driven engine | PASS | Enam storyboard menghasilkan MP4. Judul JSON native merender pada kedua backend. [Uji media dan HEVC](../logs/media-smoke.log) | Jalur native mencakup teks dan bentuk. FFmpeg mendukung seluruh jenis layer yang didokumentasikan |
| 6. Dashboard lokal | PASS | [Chrome E2E](../logs/dashboard-test.log), [dashboard](../screenshots/dashboard.png), [editor](../screenshots/dashboard-editor.png), [preview](../screenshots/dashboard-preview.png), [mobile](../screenshots/dashboard-mobile.png) | Dashboard dan API memakai job worker yang sama |
| 7. Integrasi agen | PASS | CLI JSON/NDJSON, validasi enam template, [AGENTS.md](../AGENTS.md), [skill](../skills/arkus-video-engine/SKILL.md) | Agen dapat menjalankan alur prompt hingga MP4 dengan tool lokal |
| 8. Kesiapan integrasi | PASS | [OpenAPI](../api/openapi.json), [uji HTTP](../logs/api-smoke.log) atas validasi, origin, job, pembatalan dan rentang byte | Prototipe berjalan pada loopback. Pemetaan enam aplikasi tersedia untuk integrasi selanjutnya |

## Output MP4

| Demo | Resolusi / FPS | Durasi dan frame | Storyboard |
|---|---|---:|---|
| [01 · ARKUS Brand Motion Graphics](../output/demos/01-brand.mp4) | 1920×1080 / 30 | 20 s · 600 | [JSON](../demos/01-brand.json) |
| [02 · Topikini Automated News Video](../output/demos/02-topikini.mp4) | 1920×1080 / 30 | 60 s · 1.800 | [JSON](../demos/02-topikini.json) |
| [03 · Vertical Viral Short](../output/demos/03-vertical.mp4) | 1080×1920 / 30 | 30 s · 900 | [JSON](../demos/03-vertical.json) |
| [04 · ARKUS Crypto Data Visualization](../output/demos/04-crypto.mp4) | 1920×1080 / 30 | 30 s · 900 | [JSON](../demos/04-crypto.json) |
| [05 · ARKUS Edu Explainer](../output/demos/05-edu.mp4) | 1920×1080 / 30 | 45 s · 1.350 | [JSON](../demos/05-edu.json) |
| [06 · Open World Secrets Cinematic Package](../output/demos/06-open-world.mp4) | 1920×1080 / 60 | 30 s · 1.800 | [JSON](../demos/06-open-world.json) |

Enam ekspor didecode penuh dan diuji dengan FFprobe. Delapan belas cue eSpeak NG berbahasa Indonesia pada Topikini dan ARKUS Edu diuji terhadap WAV sumber. Selisih onset maksimum 21,3 ms. Demo brand memakai wordmark teks sementara karena logo resmi yang terverifikasi belum tersedia. Demo Open World mengekspor 60 fps dari footage 30 fps dan mempertahankan kredit OpenStreetMap. [Waktu render demo](../benchmarks/demo-render-runs.json), [atribusi sumber](../assets/ATTRIBUTION.md).

Artefak tambahan [Hello World CPU](../output/upstream/hello-cpu.mp4), [Hello World Vulkan](../output/upstream/hello-gpu.mp4), [judul JSON CPU](../output/upstream/arkus-native-cpu.mp4), [judul JSON Vulkan](../output/upstream/arkus-native-gpu.mp4), dan [judul JSON Vulkan + Quick Sync](../output/upstream/arkus-native-gpu-qsv.mp4).

## Performa pada perangkat ini

- Pada 1080p30/30 s, native Vulkan mencapai **6,11× real time** dengan H.264 software, dibandingkan **1,26×** pada native CPU. Pada 1080p60/30 s, Vulkan mencapai **3,43×** dan CPU **0,69×**.
- Vulkan dengan Quick Sync mencapai **1,61× real time** pada 1080p30/30 s, dengan median CPU **12,7%**.
- Filtergraph FFmpeg CPU pada 1080p30/30 s mencapai **6,29× real time** dengan H.264 software dan **5,33×** dengan Quick Sync. Median penggunaan CPU turun dari **30,7%** ke **11,4%**. Angka berlaku untuk workload sintetis dalam laporan.
- Build dingin smoke native memerlukan **164,19 s**. Peak working set baseline terbesar native Vulkan sekitar **1,26 GiB**, dibanding sekitar **0,29 GiB** untuk FFmpeg CPU software. Kedua backend berjalan pada perangkat 16 GB ini. Untuk beban PoC ini, gunakan satu job per perangkat dan sisakan beberapa GiB RAM tersedia untuk renderer dan desktop. Estimasi 2–3 GiB ruang RAM bebas memberi margin pada hasil uji. Video yang lebih berat dan worker paralel perlu diukur ulang.

## Menjalankan

```powershell
Set-Location 'D:\studio-ai\fframes'
.\start.bat
```

Buka [dashboard localhost](http://127.0.0.1:8765). Hentikan dari terminal lain dengan `.\stop.bat`.

```powershell
.\arkus-video.cmd validate demos/02-topikini.json
.\arkus-video.cmd render demos/02-topikini.json -o output\topikini.mp4
.\arkus-video.cmd render projects-example/native-title.json -o output\native-title.mp4
```

Penjelasan lengkap ada di [README](../README.md), [rancangan integrasi](04_API_INTEGRATION.md) dan [contoh prompt-to-JSON](../projects-example/bumper.json).

## Batasan dan tahap berikutnya

1. Perluas adapter fframes ke gambar, video, audio, dan subtitle melalui media provider runtime. Uji ketepatan warna dan timeline antara kedua backend sebelum memindahkan template beraset.
2. Pin pembaruan dependency setelah menilai advisory aktif dan siapkan daftar notice untuk paket distribusi. Ukur ulang pada profil release setelah versi aman dipilih.
3. Uji profil pekerjaan nyata dengan video dan suara panjang serta beban batch. Profil saat ini membatasi durasi, ukuran aset, jumlah worker, timeout dan thread. Batas RAM keras serta kebijakan kuota disk menjadi pekerjaan berikutnya.
4. Tetapkan kontrak penyimpanan proyek, autentikasi dan otorisasi sebelum membuat koneksi lintas aplikasi. Pertahankan pengujian integrasi pada localhost selama pengembangan.
