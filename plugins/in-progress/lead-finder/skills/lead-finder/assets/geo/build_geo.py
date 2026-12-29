#!/usr/bin/env python3
"""Build the geography tables refresh.py reads, from public-domain sources. Run by a maintainer, not during a run.

    python3 build_geo.py [--world FILE] [--us FILE] [--admin1 FILE] [--zcta FILE] [--places FILE] [--out DIR]

Each source is downloaded from its default address unless a local copy is given:

    --world   world-atlas countries-50m.json (TopoJSON of Natural Earth 1:50m countries)
    --us      us-atlas counties-10m.json (TopoJSON of the Census Bureau's cartographic county boundaries;
              its states are merged from the counties)
    --admin1  Natural Earth ne_50m_admin_1_states_provinces.geojson (states and provinces; the US ones are left
              out, since the Census boundaries cover them)
    --zcta    the Census Gazetteer ZCTA file, 2024_Gaz_zcta_national.zip
    --places  the Census Gazetteer places file, 2024_Gaz_place_national.zip

It writes into this folder (or --out DIR):

    countries.topo.json.gz  countries, named, as TopoJSON
    us.topo.json.gz         US states and counties, as TopoJSON
    admin1.topo.json.gz     states and provinces outside the US, as TopoJSON built here (shared borders are one arc)
    postcodes-us.tsv.gz     ZIP code (ZCTA), lat, lon: each ZCTA's internal point
    towns-us.tsv.gz         state, town, lat, lon: each Census place's internal point, its kind word dropped
                            ("Springfield city" is "Springfield"), one per name and state
    index.json              what each file is, how refresh.py simplifies each level for the map, and the sources

A country's town table goes in `towns` and `postcodes` of index.json under the country's name, as
towns-XX.tsv.gz and postcodes-XX.tsv.gz with the same columns; refresh.py places that country's towns then.

Standard library only; it needs the network unless every source is given as a file.
"""
import argparse
import csv
import gzip
import io
import json
import re
import sys
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from refresh import join_cut, town_key  # noqa: E402  (one town key and one topology builder for both)

SOURCES = {
    "world": "https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-50m.json",
    "us": "https://cdn.jsdelivr.net/npm/us-atlas@3.0.1/counties-10m.json",
    "admin1": "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
              "ne_50m_admin_1_states_provinces.geojson",
    "zcta": "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip",
    "places": "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_place_national.zip",
}
COUNTRY_NAMES = {"United States of America": "United States"}
# How refresh.py simplifies each level for the page: the share of points kept (by effective area), the decimals
# kept, and islands dropped below this share of a feature's largest part.
DRAW = {"countries": {"keep": 0.06, "dp": 2, "min_part": 0.004},
        "states": {"keep": 0.15, "dp": 3, "min_part": 0.002},
        "counties": {"keep": 0.35, "dp": 3}}
# Census place names end in the kind of place; the town is the name before it.
PLACE_KIND = re.compile(r"\s+(city and borough|metropolitan government|metro government|unified government|"
                        r"consolidated government|urban county|metro township|zona urbana|comunidad|municipality|"
                        r"corporation|borough|village|city|town|CDP)$")
CONSOLIDATED = {"00", "UG", "CG", "UC", "MG"}  # a city merged with its county: also known by its first part


def fetch(source: str) -> bytes:
    if re.match(r"^https?://", source):
        print(f"  reading {source}", file=sys.stderr)
        with urllib.request.urlopen(source, timeout=120) as response:
            return response.read()
    return Path(source).expanduser().read_bytes()


def gz(data: dict) -> bytes:
    return gzip.compress(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), mtime=0)


def gz_text(lines: list) -> bytes:
    return gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), mtime=0)


def zipped_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        name = next(n for n in z.namelist() if n.endswith(".txt"))
        return z.read(name).decode("utf-8")


# ---------------------------------------------------------------- TopoJSON

def geometry_arcs(geom: dict):
    if geom.get("type") == "Polygon":
        for ring in geom["arcs"]:
            yield from ring
    elif geom.get("type") == "MultiPolygon":
        for poly in geom["arcs"]:
            for ring in poly:
                yield from ring


def remap(geom: dict, index: dict) -> dict:
    def ref(r):
        return index[r] if r >= 0 else ~index[~r]
    if geom.get("type") == "Polygon":
        return {**geom, "arcs": [[ref(r) for r in ring] for ring in geom["arcs"]]}
    if geom.get("type") == "MultiPolygon":
        return {**geom, "arcs": [[[ref(r) for r in ring] for ring in poly] for poly in geom["arcs"]]}
    return geom


def prune(topology: dict, objects: dict) -> dict:
    """A topology holding only `objects` and the arcs they use."""
    used = sorted({r if r >= 0 else ~r for obj in objects.values() for g in obj["geometries"]
                   for r in geometry_arcs(g)})
    index = {old: new for new, old in enumerate(used)}
    out = {"type": "Topology", "arcs": [topology["arcs"][i] for i in used], "objects": {}}
    if topology.get("transform"):
        out["transform"] = topology["transform"]
    for name, obj in objects.items():
        out["objects"][name] = {"type": "GeometryCollection",
                                "geometries": [remap(g, index) for g in obj["geometries"]]}
    return out


def build_topology(features: list, name: str, quantization: int = 1_000_000) -> dict:
    """A quantized TopoJSON topology from GeoJSON polygon features, with each border two features share kept as one
    arc (topojson's join, cut and dedup), so simplifying an arc moves both sides alike."""
    coords = [p for _, g in features for poly in polygons_of(g) for ring in poly for p in ring]
    x0, y0 = min(p[0] for p in coords), min(p[1] for p in coords)
    x1, y1 = max(p[0] for p in coords), max(p[1] for p in coords)
    kx = (x1 - x0) / (quantization - 1) or 1
    ky = (y1 - y0) / (quantization - 1) or 1

    def quant(ring):
        out = []
        for x, y in ring:
            q = (round((x - x0) / kx), round((y - y0) / ky))
            if not out or q != out[-1]:
                out.append(q)
        if out and out[0] != out[-1]:
            out.append(out[0])
        return out if len(out) >= 4 else None

    shapes = []  # per feature: list of polygons, each a list of quantized rings
    for props, geom in features:
        polys = []
        for poly in polygons_of(geom):
            rings = [r for r in (quant(ring) for ring in poly) if r]
            if rings:
                polys.append(rings)
        shapes.append((props, polys))

    arcs, refs = join_cut([polys for _, polys in shapes])
    geometries = []
    for (props, polys), shape_refs in zip(shapes, refs):
        if not polys:
            continue
        geom = ({"type": "Polygon", "arcs": shape_refs[0]} if len(shape_refs) == 1
                else {"type": "MultiPolygon", "arcs": shape_refs})
        geometries.append({**geom, "properties": props})

    def delta(seq):
        out, px, py = [], 0, 0
        for x, y in seq:
            out.append([x - px, y - py])
            px, py = x, y
        return out

    return {"type": "Topology", "transform": {"scale": [kx, ky], "translate": [x0, y0]},
            "arcs": [delta(a) for a in arcs],
            "objects": {name: {"type": "GeometryCollection", "geometries": geometries}}}


def polygons_of(geom: dict) -> list:
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    return []


# ---------------------------------------------------------------- the layers

def countries_layer(data: bytes) -> dict:
    topo = json.loads(data)
    geoms = []
    for g in topo["objects"]["countries"]["geometries"]:
        name = (g.get("properties") or {}).get("name", "")
        geoms.append({**g, "properties": {"name": COUNTRY_NAMES.get(name, name), "kind": "country"}})
    return prune(topo, {"countries": {"geometries": geoms}})


def us_layer(data: bytes) -> dict:
    topo = json.loads(data)
    states = []
    for g in topo["objects"]["states"]["geometries"]:
        name = g["properties"]["name"]
        states.append({**g, "properties": {"name": name, "kind": "district" if "District" in name else "state"}})
    counties = [{**g, "properties": {"name": g["properties"]["name"], "kind": "county"}}
                for g in topo["objects"]["counties"]["geometries"]]
    return prune(topo, {"states": {"geometries": states}, "counties": {"geometries": counties}})


def admin1_layer(data: bytes) -> dict:
    features = []
    for f in json.loads(data)["features"]:
        p = f["properties"]
        if p.get("admin") == "United States of America":
            continue
        alt = [a.strip() for a in (p.get("name_alt") or "").split("|") if a.strip()]
        alt += [n for n in (p.get("name_en"), p.get("woe_name"), p.get("gn_name")) if n and n != p["name"]]
        props = {"name": p["name"], "country": COUNTRY_NAMES.get(p["admin"], p["admin"]),
                 "kind": (p.get("type_en") or "region").lower(),
                 "codes": sorted({c for c in (p.get("postal"), re.sub(r"[^A-Za-z]", "", p.get("abbrev") or ""),
                                              (p.get("iso_3166_2") or "").partition("-")[2]) if c}),
                 "alt": sorted(set(alt))}
        features.append((props, f["geometry"]))
    return build_topology(features, "admin1")


def postcodes_table(text: str) -> list:
    rows = csv.reader(io.StringIO(text), delimiter="\t")
    header = [h.strip() for h in next(rows)]
    at = {h: i for i, h in enumerate(header)}
    out = []
    for r in rows:
        if len(r) < len(header):
            continue
        out.append(f"{r[at['GEOID']].strip()}\t{float(r[at['INTPTLAT']]):.4f}\t{float(r[at['INTPTLONG']]):.4f}")
    return sorted(out)


def towns_table(text: str) -> list:
    """One town per name and state: an incorporated place before a census-designated one, then the larger."""
    rows = csv.reader(io.StringIO(text), delimiter="\t")
    header = [h.strip() for h in next(rows)]
    at = {h: i for i, h in enumerate(header)}
    best = {}
    for r in rows:
        if len(r) < len(header):
            continue
        st, full, lsad = r[at["USPS"]].strip(), r[at["NAME"]].strip(), r[at["LSAD"]].strip()
        name = re.sub(r"\s*\(balance\)$", "", full)
        name = PLACE_KIND.sub("", name).strip()
        lat, lon = float(r[at["INTPTLAT"]]), float(r[at["INTPTLONG"]])
        rank = (lsad != "57", int(r[at["ALAND"]] or 0))  # 57: census-designated place
        names = [name]
        if lsad in CONSOLIDATED or full.endswith("(balance)"):
            names += [n.strip() for n in re.split(r"[/-]", name)[:1]]
        for n in names:
            key = (st, town_key(n))
            if key[1] and (key not in best or rank > best[key][0]):
                best[key] = (rank, n, lat, lon)
    # a place named "X City" is often written "X": the name without "City" too, where no place has it already
    for (st, _), (rank, n, lat, lon) in list(best.items()):
        short = re.sub(r"\s+City$", "", n)
        if short != n and (st, town_key(short)) not in best:
            best[(st, town_key(short))] = ((False, 0), short, lat, lon)
    return sorted(f"{st}\t{n}\t{lat:.4f}\t{lon:.4f}" for (st, _), (_, n, lat, lon) in best.items())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for key in SOURCES:
        parser.add_argument(f"--{key}", default=SOURCES[key], help=f"file or URL (default {SOURCES[key]})")
    parser.add_argument("--out", default=str(HERE))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()

    written = {
        "countries.topo.json.gz": gz(countries_layer(fetch(args.world))),
        "us.topo.json.gz": gz(us_layer(fetch(args.us))),
        "admin1.topo.json.gz": gz(admin1_layer(fetch(args.admin1))),
        "postcodes-us.tsv.gz": gz_text(postcodes_table(zipped_text(fetch(args.zcta)))),
        "towns-us.tsv.gz": gz_text(towns_table(zipped_text(fetch(args.places)))),
    }
    for name, data in written.items():
        (out / name).write_bytes(data)
        print(f"{name}: {len(data):,} bytes")
    index = {
        "layers": {"countries": {"file": "countries.topo.json.gz", "objects": ["countries"]},
                   "us": {"file": "us.topo.json.gz", "objects": ["states", "counties"]},
                   "admin1": {"file": "admin1.topo.json.gz", "objects": ["admin1"]}},
        "draw": DRAW,
        "towns": {"United States": {"file": "towns-us.tsv.gz", "columns": ["state", "town", "lat", "lon"]}},
        "postcodes": {"United States": {"file": "postcodes-us.tsv.gz", "columns": ["zip", "lat", "lon"]}},
        "sources": {k: {"from": (getattr(args, k) if re.match(r"^https?://", getattr(args, k)) else SOURCES[k]),
                        "built": today} for k in SOURCES},
    }
    (out / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    print("index.json written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
