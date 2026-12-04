# Atribusi aset demo

## Ilustrasi berita

- `news/nasa-earth.jpg` adalah foto *The Blue Marble* oleh awak Apollo 17, NASA. Sumber salinan dan status public domain ada di [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:The_Earth_seen_from_Apollo_17.jpg).
- `news/nasa-horizon.jpg` adalah foto pengamatan cakrawala dan matahari terbit dari ISS oleh awak Expedition 40, NASA ID `iss040e033340`. [NASA Image and Video Library](https://images.nasa.gov/details/iss040e033340).
- Foto arsip digunakan sebagai ilustrasi dalam buletin berlabel SIMULASI. NASA memberikan pedoman penggunaan medianya, termasuk batas pada penggunaan merek dan kesan dukungan resmi. [NASA Images and Media Usage Guidelines](https://www.nasa.gov/nasa-brand-center/images-and-media/).

## Artwork dan suara

- Orbit, grafis vertikal, lanskap simulasi, diagram, chart, dan musik merupakan materi asli yang dibuat oleh kode di `demos/build_assets.py` dan `demos/build_storyboards.py`.
- Ilustrasi layang-layang, gaya angkat, tali, dan ekor di `art/kite/` adalah gambar orisinal ARKUS yang dibuat oleh `tools/build_kite_art.py`.
- Narasi demo Topikini dan ARKUS Edu disintesis secara offline menggunakan suara Indonesia eSpeak NG 1.52.0. Binary dan data suara tetap berada di SDK lokal. [Sumber eSpeak NG](https://github.com/espeak-ng/espeak-ng/releases/tag/1.52.0).
- ARKUS memakai wordmark teks sementara. Demo Open World Secrets menggunakan salinan footage resmi ARKUS Open World yang dirender di Godot. Source tercatat sebagai footage bersih `empty.mp4`, `daylight.mp4`, dan `nighttime.mp4` pada `D:/ARKUS/open-world/productions/OWS_SHORT_003/footage`. Register lisensi dan release manifest pada proyek sumber mengidentifikasi aset yang dipakai dan atribusi data peta. Audio demo memakai musik orisinal dari misi ini. Generator menyediakan lanskap prosedural berlabel simulasi apabila folder footage lokal tidak tersedia.
- **© OpenStreetMap contributors.** Nama dan jaringan jalan pada footage berasal dari dataset OpenStreetMap berlisensi ODbL 1.0. Untuk publikasi selanjutnya, ikuti atribusi dan tawaran data turunan yang berlaku. Proyek sumber mencantumkan paket `map_data_odbl.zip`. [OSM copyright](https://www.openstreetmap.org/copyright), [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
- Font Segoe UI dan Consolas digunakan dari lisensi instalasi Windows untuk menghasilkan gambar berpiksel. File font tidak disertakan dalam deliverable media atau source. [Microsoft Font Redistribution FAQ](https://learn.microsoft.com/en-us/typography/fonts/font-faq).
