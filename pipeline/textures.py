"""Procedural, seamlessly tileable surface textures (1024 px, numpy + PIL).
Each texture covers TILE_M metres when mapped with world-space UVs in build_track.py."""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

N = 1024
TILE_M = {"asphalt_new": 8, "asphalt_arterial": 8, "asphalt_worn": 16, "chipseal": 6, "gravel": 6, "dirt": 8,
          "sidewalk": 6, "curb": 4}

def _noise(rng, sigma, n=N):
    """periodic gaussian-filtered noise, unit std"""
    f = np.fft.fftfreq(n)[:, None] ** 2 + np.fft.fftfreq(n)[None, :] ** 2
    x = np.real(np.fft.ifft2(np.fft.fft2(rng.standard_normal((n, n))) * np.exp(-f / sigma)))
    return (x - x.mean()) / (x.std() + 1e-9)

def _wrap_draw(img, fn):
    """draw on a 3x3 tiled canvas, keep the centre tile -> seamless"""
    big = Image.new(img.mode, (N * 3, N * 3), 0)
    d = ImageDraw.Draw(big); fn(d, N)
    big = big.crop((N, N, 2 * N, 2 * N))
    tiles = [big]
    return big

def _tiled_layer(fn, mode="L"):
    big = Image.new(mode, (N * 3, N * 3), 0); d = ImageDraw.Draw(big)
    for ox in (0, N, 2 * N):
        for oy in (0, N, 2 * N):
            fn(d, ox, oy)
    return np.asarray(big.crop((N, N, 2 * N, 2 * N)), dtype=float) / 255.0

def _cracks(rng, count, length, px_per_m):
    walks = []
    for _ in range(count):
        x, y = rng.uniform(0, N, 2); a = rng.uniform(0, 2 * np.pi); pts = [(x, y)]
        for _ in range(int(length * px_per_m / 6)):
            a += rng.normal(0, 0.35); x += 6 * np.cos(a); y += 6 * np.sin(a); pts.append((x, y))
            if rng.random() < 0.02:   # branch
                walks.append([(x, y), (x + 40 * np.cos(a + 1.2), y + 40 * np.sin(a + 1.2))])
        walks.append(pts)
    def fn(d, ox, oy):
        for w in walks:
            d.line([(p[0] + ox, p[1] + oy) for p in w], fill=255, width=2)
    return _tiled_layer(fn)

def _patches(rng, count, px_per_m):
    rects = []
    for _ in range(count):
        w, h = rng.uniform(0.8, 3.5, 2) * px_per_m; x, y = rng.uniform(0, N, 2)
        rects.append((x, y, x + w, y + h, rng.uniform(-0.18, 0.12)))
    def fill(d, ox, oy):
        for x0, y0, x1, y1, tone in rects:
            d.rectangle([x0 + ox, y0 + oy, x1 + ox, y1 + oy], fill=int(128 + tone * 255))
    def edge(d, ox, oy):
        for x0, y0, x1, y1, _ in rects:
            d.rectangle([x0 + ox, y0 + oy, x1 + ox, y1 + oy], outline=255, width=3)
    big = Image.new("L", (N * 3, N * 3), 128); d = ImageDraw.Draw(big)
    for ox in (0, N, 2 * N):
        for oy in (0, N, 2 * N): fill(d, ox, oy)
    tone = (np.asarray(big.crop((N, N, 2 * N, 2 * N)), float) - 128) / 255
    return tone, _tiled_layer(edge)

def _save(rgb, path):
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(path, quality=92)

def asphalt(path, rng, base, contrast, crack_n, patch_n, tile_m, tint=(1.0, 0.99, 0.97), stains=0.0):
    ppm = N / tile_m
    g = base + contrast * (0.45 * _noise(rng, 0.002) + 0.25 * _noise(rng, 0.02) + 0.9 * _noise(rng, 0.3))
    g += stains * np.clip(_noise(rng, 0.0008), 0, None)          # oil / tyre stains, darker
    if patch_n:
        tone, edge = _patches(rng, patch_n, ppm); g += tone * 45; g -= np.asarray(Image.fromarray((edge * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)), float) / 255 * 14
    if crack_n:
        c = _cracks(rng, crack_n, 6, ppm)
        c = np.asarray(Image.fromarray((c * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2)), float) / 255
        g -= c * 30                                              # sealed cracks are darker
    spk = rng.random((N, N)); g[spk > 0.996] += 45; g[spk < 0.002] -= 30
    _save(np.stack([g * tint[0], g * tint[1], g * tint[2]], -1), path)

def make_all(outdir, seed=1630):
    outdir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    asphalt(outdir / "asphalt_new.jpg", rng, 58, 9, 0, 0, TILE_M["asphalt_new"], stains=-6)
    asphalt(outdir / "asphalt_arterial.jpg", rng, 72, 11, 6, 3, TILE_M["asphalt_arterial"], stains=-8)
    asphalt(outdir / "asphalt_worn.jpg", rng, 92, 13, 22, 9, TILE_M["asphalt_worn"], tint=(1.0, 0.98, 0.94), stains=-10)
    # chip seal: lighter, coarse visible stone
    g = 105 + 10 * _noise(rng, 0.02) + 22 * _noise(rng, 0.45)
    _save(np.stack([g, g * 0.97, g * 0.91], -1), outdir / "chipseal.jpg")
    # gravel: tan, pebbly
    pe = _noise(rng, 0.35); g = 135 + 18 * _noise(rng, 0.004) + 26 * pe
    _save(np.stack([g * 1.0, g * 0.92, g * 0.78], -1), outdir / "gravel.jpg")
    # dirt: brown, ruts are handled by the lidar
    g = 110 + 16 * _noise(rng, 0.002) + 10 * _noise(rng, 0.08) + 8 * _noise(rng, 0.4)
    _save(np.stack([g * 1.0, g * 0.85, g * 0.66], -1), outdir / "dirt.jpg")
    # sidewalk: light concrete, 1.5 m joint grid (6 m tile -> 4 x 4 slabs)
    g = 170 + 7 * _noise(rng, 0.004) + 6 * _noise(rng, 0.3)
    step = N // 4
    for k in range(4):
        g[:, k * step:k * step + 3] -= 45; g[k * step:k * step + 3, :] -= 45
    g -= 20 * np.clip(_noise(rng, 0.0015), 0.8, None)                # weathering blotches
    _save(np.stack([g, g * 0.99, g * 0.96], -1), outdir / "sidewalk.jpg")
    # granite curb: grey speckled stone
    g = 135 + 6 * _noise(rng, 0.01) + 18 * _noise(rng, 0.6)
    spk = rng.random((N, N)); g[spk > 0.97] -= 50; g[spk < 0.02] += 40
    _save(np.stack([g, g, g * 1.02], -1), outdir / "curb.jpg")
    # line paint (small): white and yellow
    Image.new("RGB", (64, 64), (225, 225, 215)).save(outdir / "paint_white.jpg")
    Image.new("RGB", (64, 64), (222, 170, 40)).save(outdir / "paint_yellow.jpg")
    return {k: outdir / f"{k}.jpg" for k in TILE_M} | {"paint_white": outdir / "paint_white.jpg", "paint_yellow": outdir / "paint_yellow.jpg"}

if __name__ == "__main__":
    import sys
    from pathlib import Path
    p = make_all(Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/tex"))
    print(p)

def tree_atlas(path, seed=7):
    """RGBA 1024x1024 atlas: left half = deciduous (summer canopy), right half = evergreen (conifer).
    Used on crossed vertical cards; alpha-tested in AC (ksPerPixelAT)."""
    rng = np.random.default_rng(seed)
    W, H = 512, 1024
    def card(kind):
        img = np.zeros((H, W, 4), float)
        yy, xx = np.mgrid[0:H, 0:W]
        cx = W / 2
        # trunk
        tw = 18 if kind == "deciduous" else 14
        trunk = (abs(xx - cx) < tw / 2) & (yy > H * 0.55)
        img[trunk] = [70, 55, 40, 255]
        n = _noise(rng, 0.02, n=1024)[:H, :W]; n2 = _noise(rng, 0.25, n=1024)[:H, :W]
        if kind == "deciduous":
            # canopy: union of soft blobs
            mask = np.zeros((H, W))
            for _ in range(18):
                bx = cx + rng.normal(0, 60); by = H * 0.33 + rng.normal(0, 70); br = rng.uniform(80, 130)
                mask = np.maximum(mask, 1 - np.hypot(xx - bx, yy - by) / br)
            mask = np.where(mask > 0, mask + 0.18 * n2 + 0.10 * n, mask)
            leaf = mask > 0.12
            g = 70 + 25 * n + 30 * n2 + 40 * np.clip(mask, 0, 1)
            col = np.stack([g * 0.55, g * 0.95, g * 0.40], -1)
        else:
            # conifer: stacked tapering cone with ragged edge
            rel = (yy - H * 0.04) / (H * 0.88)
            half = np.clip(rel, 0, 1) * W * 0.46 * (1 + 0.12 * np.sin(rel * 60))
            mask = (half - abs(xx - cx)) / 30 + 0.35 * n2 + 0.2 * n
            leaf = (mask > 0) & (rel > 0) & (rel < 1)
            g = 55 + 20 * n + 25 * n2
            col = np.stack([g * 0.45, g * 0.85, g * 0.50], -1)
        img[leaf, :3] = col[leaf]; img[leaf, 3] = 255
        return img
    atlas = np.concatenate([card("deciduous"), card("evergreen")], axis=1)
    Image.fromarray(np.clip(atlas, 0, 255).astype(np.uint8), "RGBA").save(path)
    return path
