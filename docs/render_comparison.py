"""Compare two local PMTiles builds at identical Web Mercator coordinates."""
import argparse
import gzip
import json
from pathlib import Path
import statistics
import sys
from time import perf_counter

from mapbox_vector_tile.Mapbox import vector_tile_pb2
from pmtiles.reader import MmapSource, Reader, all_tiles

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from verify import xyz


def read_tile(reader, coordinate):
    data = reader.get(*coordinate)
    if not data:
        return dict(compressedBytes=0, decodedBytes=0, features=0, layers={}, hostDecodeMs=0)
    trials = []
    for _ in range(9):
        start = perf_counter()
        raw = gzip.decompress(data)
        message = vector_tile_pb2.tile.FromString(raw)
        trials.append((perf_counter() - start) * 1000)
    layers = {layer.name: len(layer.features) for layer in message.layers}
    return dict(compressedBytes=len(data), decodedBytes=len(raw),
                features=sum(layers.values()), layers=layers,
                hostDecodeMs=round(statistics.median(trials), 3))


def archive(path, reader, byte_source):
    tiles = (len(data) for _, data in all_tiles(byte_source))
    return dict(bytes=path.stat().st_size, largestCompressedTile=max(tiles),
                maxzoom=reader.header()["max_zoom"])


def compare(old, new, zooms):
    locations = {
        "Eilat": (29.557, 34.950),
        "Aqaba outside coverage": (29.533, 35.006),
        "Beer Sheva": (31.252, 34.790),
        "Tel Aviv": (32.080, 34.780),
    }
    rows = []
    with old.open("rb") as old_file, new.open("rb") as new_file:
        old_source, new_source = MmapSource(old_file), MmapSource(new_file)
        old_reader, new_reader = Reader(old_source), Reader(new_source)
        for name, (lat, lon) in locations.items():
            for zoom in zooms:
                location = xyz(lon, lat, zoom)
                before = read_tile(old_reader, location)
                after = read_tile(new_reader, location)
                rows.append(dict(place=name, tile=location, before=before, after=after))
        assert all(row["after"]["layers"].get("roads", 0) > 0
                   for row in rows if row["place"] == "Eilat")
        for row in rows:
            if row["place"].startswith("Aqaba") and row["tile"][0] >= 12:
                assert row["before"]["layers"].get("roads", 0) > 0
                assert row["after"]["features"] == 0, row
        return dict(
            scope="Actual local 0.1.5 country archive and 0.1.7 rendered tile sample. Decode times are gzip+protobuf on the build host, not Android rendering.",
            before=archive(old, old_reader, old_source),
            sample=archive(new, new_reader, new_source),
            probes=rows,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    arguments = parser.parse_args()
    print(json.dumps(compare(arguments.old, arguments.new, (11, 12, 14)), indent=2))
