# Gate 2 · Instalasi Windows

**PASS · Native CPU, Skia/Vulkan, dan smoke render.**

## Host terdeteksi

Intel Core i7-1355U (10 core, 12 logical processors), Intel UHD Graphics dengan driver `31.0.101.5333`, RAM terlihat oleh OS 16.778.567.680 byte (15,63 GiB), dan SSD Kingston SNV2S1000G 1 TB. Python mendeteksi Windows 11 build 26300. [Inventaris host](../benchmarks/host-hardware.json).

Jalur kerja `D:\studio-ai\fframes` adalah directory junction ke workspace yang diberikan, `D:\ARKUS\Video-Engine`. Ini menyediakan kedua jalur ke source dan output yang sama. Source upstream berada di `upstream/` pada `v1.3.0` dan commit `69174f0187b5d8e92329246898f70250b59f08f2`.

| Komponen | Instalasi yang diuji |
|---|---|
| Rust/Cargo | Stabil x64 MSVC 1.100.1. `RUSTUP_HOME` dan `CARGO_HOME` di `.runtime/` |
| C++ | Visual Studio 2022 Build Tools 17.14.45 dan MSVC 14.44.35207 pada `.runtime/vs`. Windows SDK 10.0.26100 dipasang sebagai komponen sistem |
| LLVM | Clang dan libclang 23.1.7, dari rilis resmi ke `.runtime/sdk/llvm` |
| FFmpeg development | Gyan 9.0 full shared, header, import lib, dan DLL di `.runtime/sdk/ffmpeg` |
| FFmpeg dan FFprobe CLI | Gyan 9.0 full build yang sudah terpasang pada mesin |
| eSpeak NG | 1.52.0 diekstrak administratif ke `.runtime/espeak`, suara Indonesia `id` |
| Python dan Node.js | Python 3.13 untuk CLI/dashboard, Node 24 untuk QA Chrome. Keduanya sudah tersedia |
| Vulkan | Uji FFmpeg di sandbox menghasilkan exception. Uji ulang pada host Windows dan render fframes Skia/Vulkan berhasil |

Tidak ada penambahan PATH global. Build SDK Windows adalah penambahan yang dikelola installer Microsoft. Instalasi pertama mencoba paket FFmpeg BtbN yang dicantumkan CI; arsip latest cabang 9.0 sudah tidak tersedia pada URL tersebut, sehingga digunakan arsip Gyan FFmpeg 9.0 shared yang dipin.

## Reproduksi build pada workspace ini

```powershell
$env:CARGO_TARGET_DIR = Join-Path $PWD '.runtime/fframes-cold'
.\tools\build-fframes.bat
.\tools\build-fframes.bat build --manifest-path upstream\Cargo.toml --locked -j 2 -p hello-world-example --bin hello_world_example_bin
.\tools\build-fframes.bat build --manifest-path benchmarks\native\Cargo.toml --locked --offline -j 2
.\tools\build-fframes.bat build --manifest-path engine\native\Cargo.toml --locked --offline -j 2
# Build release (memakai cache tarball Skia lokal saat offline):
$env:SKIA_BINARIES_URL = "file://D:/ARKUS/Video-Engine/.runtime/fframes-cold/debug/build/skia-bindings/fe82486db05c34ed/out/.cache/skia-binaries-b7f043e0b1e2a850e702-x86_64-pc-windows-msvc-ganesh-jpegd-jpege-pdf-svg-textlayout-vulkan-webpd-webpe.tar.gz"
.\tools\build-fframes.bat build --manifest-path engine\native\Cargo.toml --release --locked --offline -j 2
$env:PATH = "$PWD\.runtime\sdk\ffmpeg\ffmpeg-9.0-full_build-shared\bin;$env:PATH"
.\.runtime\fframes-cold\debug\hello_world_example_bin.exe --renderer cpu render '0s..5s' -o output\upstream\hello-cpu.mp4
.\.runtime\fframes-cold\debug\hello_world_example_bin.exe --renderer gpu render '0s..5s' -o output\upstream\hello-gpu.mp4
```

## Bukti

- Build dingin dan tes resmi `renders_and_decodes_video` selesai dalam 164,19 s wall-clock. Tes membandingkan warna dua frame setelah encode/decode. [Log](../logs/upstream-smoke-build.log).
- Build contoh Hello World dengan Skia selesai dalam 211,11 s wall-clock, termasuk tunggu lock dan reuse cache build smoke. Keduanya memakai profil dev. [Log](../logs/upstream-hello-build.log).
- Uji contoh native memproduksi MP4 H.264 1920×1080, 150 frame pada 30 fps, 5 detik. Contoh upstream menyediakan video tanpa audio. [Tiny-skia CPU](../output/upstream/hello-cpu.mp4), [Skia CPU](../output/upstream/hello-skia-cpu.mp4), [Skia/Vulkan](../output/upstream/hello-gpu.mp4).
- Media POC dengan suara diuji terpisah dalam keenam demo. [Hasil decode](../screenshots/demo-qa.json).
