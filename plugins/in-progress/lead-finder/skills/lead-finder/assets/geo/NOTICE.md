# Geography data: sources and licences

`scripts/refresh.py` reads these files to place each lead on the map and to draw the dashboard's outlines.
`build_geo.py` in this folder makes them from the sources below; run it again to rebuild them. Every source is
public domain. Two reach us through packages under the ISC licence, whose notice is copied at the end.

| File | Holds | Source | Licence | Read |
|---|---|---|---|---|
| `countries.topo.json.gz` | Country outlines | [world-atlas](https://github.com/topojson/world-atlas) 2.0.2, `countries-50m.json`: Natural Earth 1:50m Admin 0 countries, version 4.1.0 | Natural Earth: public domain. Packaging: ISC | 2026-12-08 |
| `us.topo.json.gz` | US state and county outlines | [us-atlas](https://github.com/topojson/us-atlas) 3.0.1, `counties-10m.json`: US Census Bureau cartographic boundary files, 2017 edition | Census Bureau: public domain (a work of the US government). Packaging: ISC | 2026-12-08 |
| `admin1.topo.json.gz` | State and province outlines outside the US, with their names and postal codes | [Natural Earth](https://www.naturalearthdata.com/) 1:50m Admin 1 states and provinces, from the `natural-earth-vector` repository | Public domain | 2026-12-08 |
| `postcodes-us.tsv.gz` | Each US ZIP code (ZCTA) and its internal point | US Census Bureau 2024 Gazetteer, ZCTA file (`2024_Gaz_zcta_national.zip`) | Public domain (a work of the US government) | 2026-12-08 |
| `towns-us.tsv.gz` | Each US town, city, village and census-designated place, its state and internal point | US Census Bureau 2024 Gazetteer, places file (`2024_Gaz_place_national.zip`) | Public domain (a work of the US government) | 2026-12-08 |
| `index.json` | The layers above, the drawing settings, and where each source was read from | Made by `build_geo.py` | Same as the files it lists | 2026-12-08 |

Natural Earth's 1:50m Admin 1 layer covers eight countries besides the US: Australia, Brazil, Canada, China, India,
Indonesia, Russia and South Africa. Elsewhere a lead is placed by its country.

A run can correct or add a town with `RUN/places-fix.csv` (columns `town,state,lat,lon`), which `refresh.py` reads
before these tables.

## ISC licence of world-atlas and us-atlas

Copyright 2013-2019 Michael Bostock

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby
granted, provided that the above copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN
AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR
PERFORMANCE OF THIS SOFTWARE.
