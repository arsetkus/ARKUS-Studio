# Gate 1 · Audit repository

**PARTIAL · 2 Desember 2026 WIB.** Evaluasi lokal dapat dilanjutkan dengan source terpin dan aset tepercaya. Inventaris dan pemeriksaan advisori menunjukkan pekerjaan yang masih diperlukan sebelum distribusi atau pemrosesan input asing melalui adapter native.

## Upstream dan aktivitas

| Pemeriksaan | Hasil |
|---|---|
| Rilis stabil terbaru di GitHub | `v1.3.0`, 20 Oktober 2026, commit `69174f0187b5d8e92329246898f70250b59f08f2` |
| Commit yang dibangun | Commit rilis tersebut, checkout detached di `upstream/` |
| HEAD main saat audit | `356429f82b16cc0d7e615e1ee8305a43ba672435`, 1 Desember 2026 07.42 WIB, perbaikan override FPS |
| Dukungan Windows | PR #135 digabung 27 September 2026. CI Windows melakukan build dan tes render pada FFmpeg 9 shared |
| Issue representatif | #273 untuk path, #275 untuk batas bitrate pada x264 tersegmentasi, #277 untuk impor audio panjang, dan #280 untuk parser VTT |

Sumber resmi [Rilis v1.3.0](https://github.com/dmtrKovalenko/fframes/releases/tag/v1.3.0), [commit evaluasi](https://github.com/dmtrKovalenko/fframes/commit/69174f0187b5d8e92329246898f70250b59f08f2), [HEAD teramati](https://github.com/dmtrKovalenko/fframes/commit/356429f82b16cc0d7e615e1ee8305a43ba672435), [Windows PR](https://github.com/dmtrKovalenko/fframes/pull/135), [issues](https://github.com/dmtrKovalenko/fframes/issues).

## Arsitektur dan jalur ekspor

Proyek native mengimplementasikan trait Rust `Video` dan membuat pohon SVG per frame. Konstanta trait menentukan resolusi dan FPS nominal. Scene, durasi, dan sumber media diatur aplikasi. Backend CPU memakai tiny-skia. Skia CPU tersedia lewat crate Skia. Backend GPU memakai Vulkan pada Windows dan Metal pada macOS. Encoder FFmpeg menerima frame dari backend dan menulis segmen yang digabung ke MP4. CPU dan Skia/Vulkan diuji pada host Intel di misi ini. Skia CPU tersedia di binary contoh, di luar matriks utama.

H.264/H.265 tersedia lewat library FFmpeg yang ditautkan. Feature `h264`, `h265`, dan `qsv` pada upstream mengaktifkan opsi build-from-source. Untuk Windows, gunakan codec yang tersedia dalam SDK shared dan pilih encoder di `EncoderOptions`. Ketersediaan binary dan kemampuan fframes mengirim format frame yang diterima encoder adalah dua pemeriksaan terpisah. Hasil per jalur ada di [benchmark](03_BENCHMARK.md). [README versi terpin](https://github.com/dmtrKovalenko/fframes/blob/v1.3.0/README.md).

## Dependencies, lisensi, dan supply chain

- **Rust.** Inventaris mencakup 534 entri lockfile (486 koordinat registry dan 48 entri workspace). Cargo metadata terfilter Windows mengembalikan 393 paket. Lisensi yang bisa dibaca dari manifest disertakan. Lisensi deklaratif kosong pada beberapa contoh internal dan paket di luar metadata Windows. Dependensi yang benar-benar dipilih build Windows tercatat terpisah. [Inventaris CSV](fframes-dependencies.csv), [pohon build](fframes-windows-build-tree.txt).
- **Komponen native.** fframes dan wrapper Skia berlisensi MIT. Library Rust-Skia memakai MIT. Engine Skia dan komponen native yang dibawanya mempunyai notice tersendiri. SDK Windows menggunakan komponen Microsoft. SDK FFmpeg full GPL mengaktifkan codec GPL seperti x264 dan x265. Distribusi binary memerlukan review notice dan source obligations pada paket yang akan dikirim. [Lisensi fframes](https://github.com/dmtrKovalenko/fframes/blob/v1.3.0/LICENSE.txt), [lisensi rust-skia](https://github.com/rust-skia/rust-skia/blob/master/LICENSE), [FFmpeg legal](https://www.ffmpeg.org/legal.html).
- **Advisori.** Pemeriksaan OSV atas 486 koordinat crates.io menemukan 11 versi paket yang cocok. Pohon build mencakup beberapa padanan yang relevan secara maintenance atau unsafe API, termasuk `memmap`, `memmap2`, `anyhow`, `crossbeam-epoch`, `paste`, `pin-utils`, `ttf-parser`, dan `rustybuzz`. Ruang lingkup lokal menggunakan proyek serta font tepercaya. Reachability dan kelayakan upgrade belum diuji. Pertahankan pemisahan dari input bebas sampai audit dan pembaruan dependensi selesai. [Ringkasan data OSV](fframes-osv.json), [detail advisori](fframes-osv-details.json), [metode OSV](https://google.github.io/osv.dev/post-v1-querybatch/).
- **Script instalasi.** `scripts/new-video.sh` memeriksa Cargo, dapat mengambil generator dari crates.io atau branch Git, lalu menjalankan scaffolder. Site juga mendokumentasikan installer paket `npx skills`, dan CI menggunakan paket yang mengikuti latest. Untuk reproduksi ini digunakan Git tag, lockfile Cargo, dan instalasi komponen lokal dengan pemeriksaan checksum atau signature. Generator shell dari URL main hanya dibaca. [Script rilis](https://github.com/dmtrKovalenko/fframes/blob/v1.3.0/scripts/new-video.sh), [workflow CI](https://github.com/dmtrKovalenko/fframes/blob/v1.3.0/.github/workflows/main.yml).
- **Binary pihak ketiga.** Installer Rust diperiksa terhadap SHA-256 resmi. Bootstrap MSVC punya tanda tangan Microsoft valid. Arsip SDK FFmpeg dan LLVM diperiksa terhadap SHA-256 di aset rilis. Build Skia menggunakan cache binary upstream standar Cargo. Ini memberi jejak asal dan versi. Audit independen terhadap seluruh binary, build script transitif, dan dependency editor Node/ReScript belum dilakukan.

## Skill resmi

Website resminya memang mencantumkan `npx skills add https://fframes.studio`. Manifest layanan menyebut `fframes-video` dan daftar Markdown. Versi live memiliki referensi tambahan dibanding tag, jadi misi ini menyalin skill resmi dari checkout rilis ke `skills/fframes-video/` beserta lisensi. SHA-256 SKILL.md identik dengan source checkout, `632B2993A77CDDD7CB8E286D6EA69152624A1DAE368B1F034B64F4F33B4C55FA`. Instalasi bersifat salinan proyek dan tidak mendaftarkan skill ke cache global agent. Folder `skills/arkus-video-engine/` mendeskripsikan workflow aplikasi ARKUS.

[Website resmi](https://fframes.studio/), [manifest yang dibaca](fframes-official-skill-index.json), [sumber skill terpin](https://github.com/dmtrKovalenko/fframes/tree/v1.3.0/skills/fframes-video).
