# API dan kesiapan integrasi

Base URL lokal `http://127.0.0.1:8765`. [OpenAPI 3.1](../api/openapi.json) menjelaskan payload, error, job, dan unduhan. Artefak yang sama tersedia pada `GET /api/openapi.json`.

| Operasi | Endpoint |
|---|---|
| Liveness, kapabilitas & events | `GET /api/health`, `GET /api/capabilities`, `GET /api/hardware`, `GET /api/events` (SSE) |
| Aset dan template | `GET /api/assets`, `DELETE /api/assets?src=...`, `GET /api/templates` |
| Media lokal | `POST /api/assets/upload?filename=...`, `GET /api/assets/thumbnail?src=...`, `GET /api/assets/preview?src=...` |
| Wikimedia Commons | `GET /api/assets/commons?q=...&type=image`, `POST /api/assets/commons/import` |
| Simpan, muat, hapus, validasi | `GET /api/projects`, `POST /api/projects`, `GET/DELETE /api/projects/{id}`, `POST /api/validate` |
| Pratinjau frame instan | `POST /api/preview/frame?t=1.5` (PNG) |
| Impor naskah (sync & async) | `POST /api/script/import`, `POST /api/script/jobs`, `GET /api/script/jobs/{id}`, `POST /api/script/jobs/{id}/cancel` |
| Antre render atau preview | `POST /api/render`, `POST /api/render?preview=1` |
| Status, riwayat & hapus job | `GET /api/jobs`, `GET /api/jobs/{id}`, `DELETE /api/jobs/{id}` |
| Batalkan antrean atau proses | `POST /api/jobs/{id}/cancel` |
| Preview dan unduh hasil | `GET /api/jobs/{id}/output` dengan HTTP Range atau `?download=1` |
| Benchmark dan skema | `GET /api/benchmark`, `GET /api/benchmark/native`, `GET /api/project.schema.json` |

Payload POST adalah objek storyboard JSON yang sama dengan CLI. Simpan ID job dari HTTP 202, lalu polling status. Ambil MP4 setelah status berubah menjadi `completed`. Untuk batch, kirim storyboard satu per satu sampai antrean penuh dan kirim ulang ketika kapasitas tersedia. Server mengembalikan 429 pada antrean penuh. Job yang masih aktif saat server berhenti dipulihkan sebagai dibatalkan.

`export.backend` memilih FFmpeg CPU atau adapter fframes CPU/Vulkan. Render preview memakai FFmpeg H.264 software dengan sisi terpanjang 640 px. Payload native menerima teks dan bentuk dengan H.264; media dan H.265 tersedia melalui adapter FFmpeg. Nilai yang tidak didukung mendapatkan error validasi sebelum antrean.

Impor naskah menerima JSON berisi `text` (TXT/Markdown) atau `docx` (base64), dengan opsi `title`, `filename`, `layout` dan `voice`. Hasil `result.project` adalah storyboard yang bisa dikirim ke render. Mode `auto` memilih F1 jika tersedia atau menghasilkan storyboard caption dengan peringatan. Preset `F1` atau `M1` membutuhkan Supertonic lokal; gunakan `none` untuk caption tanpa narasi.

Upload media menerima isi file mentah sebagai `application/octet-stream` dengan query `filename` dan `tags` opsional. Media lolos FFprobe sebelum muncul di pustaka. Pengambilan media Commons menerima `{"id":123}` dari hasil pencarian. Importer membaca ulang metadata sumber dan mengambil file melalui host media resmi Wikimedia. File eksternal yang terpilih menyimpan metadata kredit bersama salinan lokal.

## Batas operasi lokal

- Listener hanya IPv4 loopback. Host dan header Origin diverifikasi. Operasi administrasi shutdown membutuhkan token yang disimpan lokal untuk launcher.
- Body JSON maksimal 512 KiB dan aset maksimal 128 MiB per file serta 256 MiB total unik. Media dibatasi ke demuxer lokal yang terdaftar. Durasi proyek maksimal 120 detik. Server tidak menerima URL aset atau perintah dalam JSON.
- Renderer menjalankan satu job pada satu waktu dengan 32 slot antrean, maksimum thread FFmpeg per tahap, dan timeout per proses. Gunakan akun Windows dengan izin workspace yang tepat. Prototipe belum menyediakan user isolation, batas RAM keras, atau pembersihan kuota disk lintas job.
- Argumen FFmpeg dikirim tanpa shell. Input teks memakai file temporer. Setiap job memiliki folder UUID dan mempublikasikan output secara atomik. Log lokal berputar pada 1 MiB, dengan dua cadangan.

## Pemetaan integrasi berikutnya

| Aplikasi | Kontrak yang dapat diuji pada tahap berikutnya |
|---|---|
| ARKUS Studio AI | Susun storyboard versi 1 dan pantau job render |
| Topikini Video Factory | Pakai template berita, narasi WAV lokal, dan cue subtitle |
| Open World Secrets | Masukkan footage gameplay berizin ke layer video |
| ARKUS Edu | Isi template diagram, kuis, dan cue narasi |
| ARKUS Crypto Analyze | Ubah dataset yang tervalidasi menjadi layer chart berlabel |
| ARKUS Keluarga Podcast | Masukkan audio lokal, waveform, dan judul episode |
