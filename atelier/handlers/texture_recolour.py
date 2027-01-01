# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Recolour a part by baking a colour into its base-colour texture with a blend mode.

The game's shader applies a material colour one fixed way (it multiplies over the map), so any
other blend has to be baked into the texture for the game to show what Atelier shows. The result
is an ordinary edited PNG in the project: it ships, compares and restores like any texture edit.

Every bake starts from the game's original texture, never from the project's edited copy, so
adjusting a recolour replaces it instead of stacking on top of the last one. The recipe is kept in
project.json with the PNG's digest. A PNG that no longer matches its recipe was changed some other
way (painted, replaced) and is not overwritten without the caller saying so.

Blend formulas follow the W3C Compositing and Blending spec, in sRGB, as image editors apply them.
An optional curve then remaps the result's brightness, the same on every channel, through a monotone
cubic (Fritsch-Carlson) so it never overshoots between points; gui/viewport-recolour.js draws it
with the same maths.
"""
import hashlib
import io
import json
import math
import os
import re

import numpy as np

MODES = ("multiply", "screen", "overlay", "soft_light", "hue", "color")
PREVIEW_SIZE = 1024
MAX_CURVE_POINTS = 8
MAX_REGIONS = 6
MIN_TOLERANCE = 0.05
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _hex_to_rgb01(colour):
    return np.array([int(colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5)], dtype=np.float32)


def _rgb01_to_hex(rgb):
    r, g, b = (int(np.clip(round(float(c) * 255.0), 0, 255)) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _region(entry):
    if not isinstance(entry, dict):
        raise ValueError("Each colour region must be an object")
    source = entry.get("source")
    colour = entry.get("colour")
    mode = entry.get("mode", "hue")
    strength = entry.get("strength", 1.0)
    tolerance = entry.get("tolerance", 0.35)
    if not isinstance(source, str) or not _HEX.match(source):
        raise ValueError("Choose a source colour as #RRGGBB")
    if not isinstance(colour, str) or not _HEX.match(colour):
        raise ValueError("Choose a target colour as #RRGGBB")
    if mode not in MODES:
        raise ValueError("Choose a blend mode")
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not 0 <= strength <= 1:
        raise ValueError("Strength runs from 0 to 1")
    if (isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
            or not MIN_TOLERANCE <= tolerance <= 1):
        raise ValueError(f"Tolerance runs from {MIN_TOLERANCE} to 1")
    return {
        "source": source.upper(),
        "colour": colour.upper(),
        "mode": mode,
        "strength": round(float(strength), 3),
        "tolerance": round(float(tolerance), 3),
    }


def recipe(colour=None, mode=None, strength=None, curve=None, regions=None):
    """A validated recipe, or ValueError naming what is wrong. A curve that changes nothing is left out."""
    points = _curve(curve)
    if regions is not None:
        if not isinstance(regions, list) or not 1 <= len(regions) <= MAX_REGIONS:
            raise ValueError(f"Choose 1 to {MAX_REGIONS} colour regions")
        spec = {"regions": [_region(entry) for entry in regions]}
        if points:
            spec["curve"] = points
        return spec
    if not isinstance(colour, str) or not _HEX.match(colour):
        raise ValueError("Choose a colour as #RRGGBB")
    if mode not in MODES:
        raise ValueError("Choose a blend mode")
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not 0 <= strength <= 1:
        raise ValueError("Strength runs from 0 to 1")
    spec = {"colour": colour.upper(), "mode": mode, "strength": round(float(strength), 3)}
    if points:
        spec["curve"] = points
    return spec


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1


def _curve(points):
    if points is None:
        return None
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_CURVE_POINTS:
        raise ValueError(f"A curve has 2 to {MAX_CURVE_POINTS} points")
    if not all(isinstance(p, (list, tuple)) and len(p) == 2 and all(map(_number, p)) for p in points):
        raise ValueError("Curve points run from 0 to 1")
    points = [[round(float(x), 3), round(float(y), 3)] for x, y in points]
    xs = [x for x, _ in points]
    if xs[0] != 0 or xs[-1] != 1 or any(b <= a for a, b in zip(xs, xs[1:])):
        raise ValueError("Curve points run left to right from 0 to 1")
    return None if all(x == y for x, y in points) else points


def curve_lut(points):
    """256 output levels (0..1) for the curve through `points`."""
    xs = np.array([p[0] for p in points], dtype=np.float64)
    ys = np.array([p[1] for p in points], dtype=np.float64)
    n = len(xs)
    d = np.diff(ys) / np.diff(xs)
    m = np.empty(n)
    m[0], m[-1] = d[0], d[-1]
    m[1:-1] = np.where(d[:-1] * d[1:] > 0, (d[:-1] + d[1:]) / 2, 0)
    for k in range(n - 1):
        if d[k] == 0:
            m[k] = m[k + 1] = 0
            continue
        a, b = m[k] / d[k], m[k + 1] / d[k]
        if a * a + b * b > 9:
            t = 3 / np.sqrt(a * a + b * b)
            m[k], m[k + 1] = t * a * d[k], t * b * d[k]
    x = np.linspace(0, 1, 256)
    k = np.clip(np.searchsorted(xs, x, side="right") - 1, 0, n - 2)
    h = xs[k + 1] - xs[k]
    t = (x - xs[k]) / h
    y = ((2 * t ** 3 - 3 * t ** 2 + 1) * ys[k] + (t ** 3 - 2 * t ** 2 + t) * h * m[k]
         + (3 * t ** 2 - 2 * t ** 3) * ys[k + 1] + (t ** 3 - t ** 2) * h * m[k + 1])
    return np.clip(y, 0, 1).astype(np.float32)


def _lum(c):
    return c[..., 0:1] * .3 + c[..., 1:2] * .59 + c[..., 2:3] * .11


def _clip(c):
    l = _lum(c)
    n = c.min(axis=-1, keepdims=True)
    x = c.max(axis=-1, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        c = np.where(n < 0, l + (c - l) * l / np.where(l - n == 0, 1, l - n), c)
        c = np.where(x > 1, l + (c - l) * (1 - l) / np.where(x - l == 0, 1, x - l), c)
    return c


def _set_lum(c, l):
    return _clip(c + (l - _lum(c)))


def _sat(c):
    return c.max(axis=-1, keepdims=True) - c.min(axis=-1, keepdims=True)


def _set_sat(c, s):
    # Scale the colour's spread to s while keeping its channel order (the spec's min/mid/max form).
    n = c.min(axis=-1, keepdims=True)
    spread = c.max(axis=-1, keepdims=True) - n
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(spread > 0, (c - n) * s / np.where(spread == 0, 1, spread), 0.0)


def _smoothstep(edge0, edge1, x):
    t = np.clip((x - edge0) / max(edge1 - edge0, 1e-6), 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _rgb_to_hsv(rgb):
    """Vectorized sRGB (..., 3) in 0..1 -> (H, S, V) each (..., 1) in 0..1."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    diff = mx - mn
    with np.errstate(divide="ignore", invalid="ignore"):
        safe = np.where(diff > 0, diff, 1.0)
        h = np.where(
            diff == 0,
            0.0,
            np.where(
                mx == r,
                ((g - b) / safe) % 6.0,
                np.where(mx == g, ((b - r) / safe) + 2.0, ((r - g) / safe) + 4.0),
            ) / 6.0,
        )
        s = np.where(mx > 0, diff / np.where(mx > 0, mx, 1.0), 0.0)
    return h[..., None].astype(np.float32), s[..., None].astype(np.float32), mx[..., None].astype(np.float32)


def _region_mask(rgb, source_hex, tolerance, hsv_cache=None):
    """Soft 0..1 mask selecting pixels close to source_hex while protecting blacks & whites."""
    src_rgb = _hex_to_rgb01(source_hex)
    h_src, s_src, v_src = _rgb_to_hsv(src_rgb[None, None, :])
    s_val = float(s_src[0, 0, 0])
    v_val = float(v_src[0, 0, 0])
    if s_val >= 0.15 and v_val >= 0.14 and (s_val * v_val) >= 0.04:
        h, s, v = hsv_cache if hsv_cache is not None else _rgb_to_hsv(rgb)
        dh = np.abs(h - float(h_src[0, 0, 0]))
        dh = np.minimum(dh, 1.0 - dh)
        max_dh = 0.03 + float(tolerance) * 0.22
        inner = max_dh * 0.65
        hue_w = 1.0 - _smoothstep(inner, max_dh, dh)
        # Protect low-chroma neutrals (white goggles, grey highlights) and dark charcoal/black seams.
        chroma_guard = _smoothstep(0.08, 0.22, s)
        dark_guard = _smoothstep(0.05, 0.14, v)
        abs_chroma_guard = _smoothstep(0.035, 0.09, s * v)
        return (hue_w * chroma_guard * dark_guard * abs_chroma_guard).astype(np.float32)
    # Near-neutral or near-black source picked intentionally: match by Euclidean RGB distance.
    dist = np.linalg.norm(rgb - src_rgb[None, None, :], axis=-1, keepdims=True) / math.sqrt(3.0)
    max_d = 0.04 + float(tolerance) * 0.36
    return (1.0 - _smoothstep(max_d * 0.65, max_d, dist)).astype(np.float32)


def blend(backdrop, colour, mode):
    """Blend one colour over an (H, W, 3) array in 0..1."""
    b = backdrop
    s = np.broadcast_to(np.asarray(colour, dtype=np.float32), b.shape)
    if mode == "multiply":
        return b * s
    if mode == "screen":
        return b + s - b * s
    if mode == "overlay":
        return np.where(b <= .5, 2 * b * s, 1 - 2 * (1 - b) * (1 - s))
    if mode == "soft_light":
        d = np.where(b <= .25, ((16 * b - 12) * b + 4) * b, np.sqrt(b))
        return np.where(s <= .5, b - (1 - 2 * s) * b * (1 - b), b + (2 * s - 1) * (d - b))
    if mode == "hue":
        return _set_lum(_set_sat(s, _sat(b)), _lum(b))
    if mode == "color":
        return _set_lum(s, _lum(b))
    raise ValueError(mode)


def bake(image, spec):
    """The recoloured copy of a PIL image. Alpha is kept as it was."""
    from PIL import Image
    rgba = np.asarray(image.convert("RGBA"), dtype=np.float32) / 255
    rgb, alpha = rgba[..., :3], rgba[..., 3:]
    if "regions" in spec:
        hsv_cache = _rgb_to_hsv(rgb)
        alphas = []
        blended = []
        for reg in spec["regions"]:
            m = _region_mask(rgb, reg["source"], reg["tolerance"], hsv_cache=hsv_cache)
            a = m * float(reg["strength"])
            c = np.clip(blend(rgb, _hex_to_rgb01(reg["colour"]), reg["mode"]), 0.0, 1.0)
            alphas.append(a)
            blended.append(c)
        sum_a = np.sum(alphas, axis=0)
        denom = np.where(sum_a > 1.0, sum_a, 1.0)
        accum = np.zeros_like(rgb)
        for a, c in zip(alphas, blended):
            accum += (a / denom) * c
        total = np.clip(sum_a, 0.0, 1.0)
        mixed = rgb * (1.0 - total) + accum
    else:
        colour = [int(spec["colour"][i:i + 2], 16) / 255 for i in (1, 3, 5)]
        mixed = rgb + (np.clip(blend(rgb, colour, spec["mode"]), 0, 1) - rgb) * spec["strength"]
    if spec.get("curve"):
        mixed = curve_lut(spec["curve"])[np.rint(np.clip(mixed, 0.0, 1.0) * 255).astype(np.intp)]
    out = np.concatenate([np.clip(mixed, 0.0, 1.0), alpha], axis=-1)
    return Image.fromarray(np.rint(out * 255).astype(np.uint8), "RGBA")


def _open_rgba(image_or_path):
    from PIL import Image
    if isinstance(image_or_path, (str, os.PathLike)):
        with Image.open(image_or_path) as opened:
            return opened.convert("RGBA")
    return image_or_path.convert("RGBA")


def sample_uv(image_or_path, u, v):
    """Sample a 5x5 median RGB patch around wrapped (u, v) on an unlit diffuse texture (flipY=False)."""
    if isinstance(u, bool) or isinstance(v, bool) or not isinstance(u, (int, float)) or not isinstance(v, (int, float)):
        raise ValueError("UV coordinates must be finite numbers")
    if not (math.isfinite(u) and math.isfinite(v)):
        raise ValueError("UV coordinates must be finite numbers")
    img = _open_rgba(image_or_path)
    arr = np.asarray(img, dtype=np.uint8)[..., :3]
    h, w = arr.shape[:2]
    # Wrap tiled UVs cleanly; map exact 1.0 to the far edge rather than wrapping back to 0.
    uu = 1.0 if u == 1.0 else (float(u) % 1.0)
    vv = 1.0 if v == 1.0 else (float(v) % 1.0)
    cx = min(w - 1, max(0, int(round(uu * (w - 1)))))
    cy = min(h - 1, max(0, int(round(vv * (h - 1)))))
    x0, x1 = max(0, cx - 2), min(w, cx + 3)
    y0, y1 = max(0, cy - 2), min(h, cy + 3)
    patch = arr[y0:y1, x0:x1].reshape(-1, 3)
    med = np.median(patch, axis=0) / 255.0
    return _rgb01_to_hex(med)


def detect_colours(image_or_path, limit=4):
    """Find up to `limit` well-separated dominant non-neutral colours in a diffuse texture."""
    from PIL import Image
    img = _open_rgba(image_or_path)
    small = img.copy()
    small.thumbnail((128, 128), Image.Resampling.BILINEAR)
    rgba = np.asarray(small, dtype=np.float32) / 255.0
    rgb, alpha = rgba[..., :3], rgba[..., 3]
    h, s, v = _rgb_to_hsv(rgb)
    h = h[..., 0]
    s = s[..., 0]
    v = v[..., 0]
    valid = (alpha > 0.25) & (s >= 0.20) & (v >= 0.12)
    if not np.any(valid):
        return []
    vh, vs, vv = h[valid], s[valid], v[valid]
    vrgb = rgb[valid]
    weights = vs * vv
    total_w = float(weights.sum())
    if total_w <= 0:
        return []

    bins = 36  # 10-degree bins
    bin_idx = np.clip((vh * bins).astype(np.intp) % bins, 0, bins - 1)
    hist = np.bincount(bin_idx, weights=weights, minlength=bins).astype(np.float64)
    # Circular 3-bin smoothing so peaks near bin edges merge cleanly.
    smooth = 0.25 * np.roll(hist, 1) + 0.50 * hist + 0.25 * np.roll(hist, -1)

    picked_bins = []
    min_sep = 5  # >= 50 degrees apart (~45 deg spec separation)
    for b in np.argsort(-smooth):
        if len(picked_bins) >= limit:
            break
        # Check cluster weight within +/-2 bins (~25 deg window)
        d = np.minimum(np.abs(np.arange(bins) - b), bins - np.abs(np.arange(bins) - b))
        cluster_w = float(hist[d <= 2].sum())
        if cluster_w < total_w * 0.02:
            continue
        if any(min(abs(b - pb), bins - abs(b - pb)) < min_sep for pb in picked_bins):
            continue
        picked_bins.append(int(b))

    colours = []
    for b in picked_bins:
        center_h = (b + 0.5) / bins
        dh = np.abs(vh - center_h)
        dh = np.minimum(dh, 1.0 - dh)
        members = dh <= (2.5 / bins)
        if not np.any(members):
            continue
        mw = weights[members]
        rep = np.sum(vrgb[members] * mw[:, None], axis=0) / max(float(mw.sum()), 1e-6)
        hx = _rgb01_to_hex(rep)
        if hx not in colours:
            colours.append(hx)
    return colours


def preview(source_png, spec, cache_dir, size=PREVIEW_SIZE, *, source_revision=None):
    """Path of a reduced-size preview, cached by source contents and recipe."""
    return reviewed_preview(source_png, spec, cache_dir, size, source_revision=source_revision)[0]


def reviewed_preview(source_png, spec, cache_dir, size=PREVIEW_SIZE, *, source_revision=None):
    """Return the preview path and digest of the exact source bytes shown."""
    from PIL import Image
    with open(source_png, "rb") as stream:
        data = stream.read()
    digest = hashlib.sha256(data).hexdigest()
    spec_key = json.dumps(spec, sort_keys=True, separators=(",", ":"))
    identity = (os.path.realpath(source_png), digest, size, spec_key)
    if source_revision is not None:
        identity += (source_revision,)
    key = hashlib.sha256(repr(identity).encode()).hexdigest()
    os.makedirs(cache_dir, exist_ok=True)
    target = os.path.join(cache_dir, key + ".png")
    if not os.path.isfile(target):
        import tempfile
        with Image.open(io.BytesIO(data)) as source:
            source.thumbnail((size, size), Image.Resampling.LANCZOS)
            result = bake(source, spec)
        fd, temporary = tempfile.mkstemp(prefix=".recolour-", suffix=".png", dir=cache_dir)
        os.close(fd)
        try:
            result.save(temporary, "PNG", compress_level=1)
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                try: os.remove(temporary)
                except OSError: pass
        _trim(cache_dir, keep=target)
    return target, digest


def _trim(cache_dir, keep, limit=24):
    files = sorted((os.path.join(cache_dir, f) for f in os.listdir(cache_dir) if f.endswith(".png")),
                   key=lambda p: os.path.getmtime(p), reverse=True)
    for path in files[limit:]:
        if path != keep:
            try:
                os.remove(path)
            except OSError:
                pass


def stamp(path):
    st = os.stat(path)
    return [st.st_mtime_ns, st.st_size]


def is_current(path, recipe):
    """Read old stamp-only recipes as well as direct and batch bakes identified by content."""
    if recipe.get('sha256'):
        with open(path, 'rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest() == recipe['sha256']
    return recipe.get('stamp') == stamp(path)


def matches_bake(source_bytes, target, digest, saved):
    """A legacy stamp alone cannot authorise replacement. Recreate that bake only on save."""
    from PIL import Image
    if not saved:
        return False
    if 'sha256' in saved:
        return saved['sha256'] == digest
    if saved.get('stamp') != stamp(target):
        return False
    try:
        spec = recipe(saved.get('colour'), saved.get('mode'), saved.get('strength'),
                      saved.get('curve'), saved.get('regions'))
    except ValueError:
        return False
    encoded = io.BytesIO()
    with Image.open(io.BytesIO(source_bytes)) as source:
        bake(source, spec).save(encoded, 'PNG')
    return hashlib.sha256(encoded.getbuffer()).hexdigest() == digest


def save(source_png, target_png, spec, *, before_replace=None):
    """Write the full-size bake to the project PNG atomically; returns its stamp."""
    from PIL import Image
    with Image.open(source_png) as source:
        result = bake(source, spec)
    import tempfile
    parent = os.path.dirname(os.path.abspath(target_png))
    os.makedirs(parent, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".recolour-", suffix=".png", dir=parent)
    os.close(fd)
    try:
        result.save(temporary, "PNG")
        if before_replace is not None:
            before_replace()
        os.replace(temporary, target_png)
    finally:
        if os.path.exists(temporary):
            try: os.remove(temporary)
            except OSError: pass
    return stamp(target_png)
