# Gate 3 · Benchmark hardware

## Protokol

Host Windows ini memakai i7-1355U, Intel UHD Graphics, 15,63 GiB RAM terlihat OS dan SSD. Workload sintetis menggambar teks, kotak, latar, dan satu gerak horizontal. Implementasi native Rust menciptakan SVG, sedangkan implementasi FFmpeg membuat filtergraph dari storyboard. Perbandingan CPU dan Vulkan native memakai source, kualitas dan encoder software yang sama. Perbandingan FFmpeg software/Quick Sync memakai komposisi CPU yang sama, tetapi CRF dan Quick Sync global quality memiliki semantik berbeda.

Setiap kombinasi format utama mendapat tiga ulangan. Wall-clock dimulai sebelum subprocess render dan berakhir setelah publikasi output. FFprobe dijalankan setelah timer. Render FPS = jumlah frame / wall-clock. RTF = durasi video / wall-clock. RTF di atas 1× berarti lebih cepat dari real time. Peak RAM adalah peak working set terbesar dari proses renderer pada tiap ulangan. CPU utilization adalah CPU time proses dibagi wall-clock dan 12 logical processors. Untuk GPU, counter PDH Windows `GPU Engine` disampel kira-kira setiap 400 ms per PID dan dilaporkan sebagai nilai puncak satu engine. `null` berarti tidak ada sampel PID yang bisa dibaca. Benchmark dijalankan pada Windows aktif, sehingga proses desktop lain dapat memengaruhi hasil.

Build dingin smoke upstream memerlukan 164,19 s, termasuk tes decode. Build contoh Skia memakai 211,11 s wall-clock, termasuk tunggu lock dan reuse cache build. Uji render native memakai profil dev. [Log build](../logs/upstream-smoke-build.log), [log Hello World](../logs/upstream-hello-build.log).

## FFmpeg CPU + H.264 software atau Quick Sync

30 dari 30 ulangan cocok dengan spesifikasi frame, dimensi, H.264, dan durasi AAC. Angka di bawah adalah median, kecuali RAM yaitu puncak terbesar dari tiga ulangan.

| Ukuran, FPS, durasi | Software s | Software RTF | QSV s | QSV RTF | RAM software / QSV |
|---|---:|---:|---:|---:|---:|
| 1280×720, 30, 10 s | 0,88 | 11,34× | 1,77 | 5,65× | 151 / 128 MiB |
| 1920×1080, 30, 30 s | 4,77 | 6,29× | 5,63 | 5,33× | 293 / 159 MiB |
| 1920×1080, 60, 30 s | 9,09 | 3,30× | 9,45 | 3,18× | 293 / 159 MiB |
| 1080×1920, 30, 30 s | 5,30 | 5,66× | 6,07 | 4,94× | 297 / 172 MiB |
| 1920×1080, 30, 60 s | 9,59 | 6,26× | 9,40 | 6,38× | 293 / 157 MiB |

Untuk 1080p30/30 s, software menggunakan sekitar 30,7% CPU dengan output 840.603 byte. Quick Sync menggunakan sekitar 11,4% CPU dengan output 1.386.615 byte. [Data FFmpeg JSON](../benchmarks/results.json), [CSV](../benchmarks/results.csv).

Dalam enam ulangan tambahan untuk PDH pada 1080p30/30 s, median RTF masing-masing 5,76× dan 5,62×. Jalur Quick Sync mencapai puncak per-engine GPU 64,35%. Windows menampilkan nama counter `3D` dan `VideoDecode` untuk aktivitas PID pada jalur ini. Komposisi storyboard tetap dikerjakan filtergraph CPU. Jalur software tidak memiliki sampel GPU per-PID yang terbaca dalam enam ulangan tambahan. [Data PDH](../benchmarks/gpu-telemetry.json).

## Native fframes + H.264 software

30 dari 30 ulangan komposisi CPU dan Skia/Vulkan menghasilkan stream yang cocok. RTF 1080p30/30 s naik dari 1,26× pada CPU menjadi 6,11× pada Skia/Vulkan. Untuk 1080p60/30 s, RTF native CPU 0,69× dan native Vulkan 3,43×.

Mode Skia CPU lulus smoke Hello World 5 detik. Kolom CPU pada matriks berikut memakai backend tiny-skia CPU bawaan. [MP4 smoke Skia CPU](../output/upstream/hello-skia-cpu.mp4).

| Ukuran, FPS, durasi | CPU s | CPU RTF | Vulkan s | Vulkan RTF | RAM CPU / Vulkan | Puncak GPU Vulkan |
|---|---:|---:|---:|---:|---:|---:|
| 1280×720, 30, 10 s | 4,02 | 2,49× | 1,19 | 8,39× | 374 / 594 MiB | 25,91% |
| 1920×1080, 30, 30 s | 23,74 | 1,26× | 4,91 | 6,11× | 768 / 1.258 MiB | 27,59% |
| 1920×1080, 60, 30 s | 43,37 | 0,69× | 8,75 | 3,43× | 775 / 1.287 MiB | 28,23% |
| 1080×1920, 30, 30 s | 22,68 | 1,32× | 4,91 | 6,11× | 781 / 1.274 MiB | 27,69% |
| 1920×1080, 30, 60 s | 44,45 | 1,35× | 9,56 | 6,28× | 769 / 1.280 MiB | 28,64% |

Pada baseline 1080p30/30 s, Vulkan merender 183,2 fps, sedangkan CPU 37,9 fps. Keduanya mengenkode dengan x264 software. Sampel Vulkan dan CPU menunjukkan layout dan keterbacaan yang konsisten, dengan perbedaan kecil warna pada latar serta ukuran file. Native Vulkan masih memakai CPU yang cukup tinggi untuk pembangunan frame, transfer dan host encoder. [Data native JSON](../benchmarks/native-results.json), [CSV](../benchmarks/native-results.csv), [frame CPU](../screenshots/benchmark/cpu-software.png), [frame Vulkan](../screenshots/benchmark/gpu-software.png).

## Native fframes + Intel Quick Sync

Dua percobaan awal dengan YUV420P ditolak oleh codec. Setelah pipeline mengirim NV12, 20 uji berhasil. Ini mencakup enam uji capability 720p tiga detik, tiga ulangan 1080p30/30 s per backend, dan satu ulangan per backend untuk empat kombinasi format lain. Kegagalan awal tetap tersimpan di dataset.

| Ukuran, FPS, durasi | CPU + QSV s | CPU + QSV RTF | Vulkan + QSV s | Vulkan + QSV RTF |
|---|---:|---:|---:|---:|
| 1280×720, 30, 10 s | 5,96 | 1,68× | 6,23 | 1,61× |
| 1920×1080, 30, 30 s | 21,90 | 1,37× | 18,58 | 1,61× |
| 1920×1080, 60, 30 s | 30,20 | 0,99× | 22,68 | 1,32× |
| 1080×1920, 30, 30 s | 22,43 | 1,34× | 18,45 | 1,63× |
| 1920×1080, 30, 60 s | 43,60 | 1,38× | 37,05 | 1,62× |

Vulkan + Quick Sync memakai median CPU **12,7%** pada baseline 1080p30/30 s. Vulkan + x264 software menyelesaikan pekerjaan yang sama lebih cepat pada perangkat ini, dengan median CPU **69,6%**. Uji tambahan HEVC lulus pada adapter FFmpeg melalui x265 dan Quick Sync. [Uji HEVC](../logs/media-smoke.log).

## Verifikasi visual dan audio

Keenam demo H.264 dan AAC didecode penuh. Durasi video dan audio cocok pada FFprobe. Semua 18 cue narasi yang diperiksa mencapai korelasi minimum 0,984 terhadap WAV sumber dan selisih onset maksimum 21,3 ms. QA juga memeriksa sampel 22 scene. Perbandingan visual bersifat pengamatan frame, dengan fokus pada layout, keterbacaan, kontinuitas shot dan artefak yang terlihat. Workload native tidak berisi narasi atau musik. [Contact sheet](../screenshots/demo-contact-sheet.jpg), [hasil QA](../screenshots/demo-qa.json).

## Menjalankan ulang

Setelah build pada [Gate 2](02_INSTALLATION.md), jalankan benchmark secara berurutan agar pekerjaan render tidak bertumpuk. CLI benchmark menulis ulang hasil FFmpeg. Runner native menulis ulang hasil software pada perintah pertama, lalu menambah matriks Quick Sync NV12.

```powershell
.\arkus-video.cmd benchmark
python -m benchmarks.run_native
python -m benchmarks.run_native --qsv-matrix --append
python -m benchmarks.run_native --telemetry
```
