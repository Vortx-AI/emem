"""cell64 of a point: a port of crates/emem-codec (alphabet.rs, geo.rs)."""
CONS, VOWS = "bcdfghjklmnpqrstvwxyz", "aeiouAEIOU"
ALPHA = [a + b + c + d for a in CONS for b in VOWS for c in CONS for d in VOWS]
ALPHA += [f"z{i:04x}" for i in range(len(ALPHA), 65536)]
LAT_MAX, LNG_MAX = (1 << 21) - 1, (1 << 22) - 1
PREFIX = (1 << 60) | (21 << 52) | (0xAB << 44)


def cell64(lat, lng):
    a = round((lat + 90.0) / 180.0 * LAT_MAX)
    b = round((((lng + 180.0) % 360.0) / 360.0) * LNG_MAX)
    raw = PREFIX | (a << 22) | (0 if b == LNG_MAX else b)
    return ".".join(ALPHA[(raw >> s) & 0xFFFF] for s in (48, 32, 16, 0))
