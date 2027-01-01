#!/usr/bin/env python3
# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Generate the default and page-specific artwork for the native Atelier installer.

The approved accent images live in packaging/artwork. The installer keeps its text and progress
native and uses the same Paper and Charcoal field colours. Use --check to verify its artwork.
"""
import argparse
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageOps

import brand_mark

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'gui' / 'brand' / 'installer'
ARTWORK = ROOT / 'packaging' / 'artwork'
WORDMARK = ROOT / 'gui' / 'brand' / 'atelier-wordmark.svg'
# Field and wordmark ink for each theme.
THEMES = {'light': (brand_mark.PAPER, brand_mark.CHARCOAL), 'dark': (brand_mark.CHARCOAL, brand_mark.PAPER)}
WIDTH, HEIGHT = 164, 314
MARK_WIDTH = 106
WORD_WIDTH = 94
GAP = 21                 # between the mark's foot and the wordmark's cap line
LOCKUP_CENTRE_Y = 148    # a little above the middle, where the eye puts the centre of a tall plate
SCALE = 4                # 4x output supplies crisp edges well beyond 200% Windows scaling
SS = 4                   # supersampling on top of that, reduced away
ACCENT_WIDTH, ACCENT_HEIGHT = 110, 33
ACCENT_GAP = 20
HEADER_SIZE, HEADER_MARK_WIDTH, HEADER_GAP = 58, 45, 4


def _wordmark():
    """The wordmark's outlines as flattened subpaths, its view box size and its disc."""
    svg = WORDMARK.read_text(encoding='utf-8')
    _, _, vw, vh = (float(v) for v in re.search(r'viewBox="([^"]+)"', svg).group(1).split())
    d = re.search(r' d="([^"]+)"', svg).group(1)
    disc = re.search(r'<circle fill="([^"]+)" cx="([^"]+)" cy="([^"]+)" r="([^"]+)"', svg)
    subpaths, point, start = [], (0.0, 0.0), (0.0, 0.0)
    for command, args in re.findall(r'([MLHVCZ])([^MLHVCZ]*)', d):
        n = [float(v) for v in re.findall(r'-?\d+(?:\.\d+)?', args)]
        if command == 'M':
            point = start = (n[0], n[1])
            subpaths.append([point])
            for i in range(2, len(n), 2):
                point = (n[i], n[i + 1]); subpaths[-1].append(point)
        elif command == 'L':
            for i in range(0, len(n), 2):
                point = (n[i], n[i + 1]); subpaths[-1].append(point)
        elif command == 'H':
            for x in n:
                point = (x, point[1]); subpaths[-1].append(point)
        elif command == 'V':
            for y in n:
                point = (point[0], y); subpaths[-1].append(point)
        elif command == 'C':
            for i in range(0, len(n), 6):
                (x1, y1), (x2, y2), (x3, y3), (x0, y0) = (n[i], n[i + 1]), (n[i + 2], n[i + 3]), (n[i + 4], n[i + 5]), point
                for k in range(1, 25):
                    t = k / 24; u = 1 - t
                    subpaths[-1].append((u**3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3,
                                         u**3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3))
                point = (x3, y3)
        elif command == 'Z':
            point = start
    return subpaths, (vw, vh), (disc.group(1), *(float(disc.group(i)) for i in (2, 3, 4)))


def _layout(with_accent=False):
    """Top left and scale of the mark and the wordmark, in plate units."""
    mw, mh = brand_mark._mark_size(brand_mark.MASTER)
    _, (vw, vh), _ = _wordmark()
    mark_h, word_h = MARK_WIDTH * mh / mw, WORD_WIDTH * vh / vw
    gap = ACCENT_GAP if with_accent else GAP
    centre_y = HEIGHT / 2 if with_accent else LOCKUP_CENTRE_Y
    accent_h = ACCENT_GAP + ACCENT_HEIGHT if with_accent else 0
    top = centre_y - (mark_h + gap + word_h + accent_h) / 2
    return ((WIDTH - MARK_WIDTH) / 2, top, MARK_WIDTH / mw), ((WIDTH - WORD_WIDTH) / 2, top + mark_h + gap, WORD_WIDTH / vw)


def _draw_accent(image, name, width, height, top, scale):
    """Centre the transparent accent inside its box, preserving the approved proportions."""
    with Image.open(ARTWORK / (name + '.png')) as source:
        accent = ImageOps.contain(source.convert('RGBA'), (round(width * scale), round(height * scale)),
                                  Image.Resampling.LANCZOS)
    image.alpha_composite(accent, ((image.width - accent.width) // 2,
                                   round((top + height / 2) * scale - accent.height / 2)))


def plate(theme, accent=None):
    field, ink = THEMES[theme]
    k = SCALE * SS
    (mx, my, ms), (wx, wy, ws) = _layout(with_accent=accent is not None)
    image = Image.new('RGBA', (WIDTH * k, HEIGHT * k), brand_mark._rgb(field) + (255,))
    brand_mark.draw_mark(ImageDraw.Draw(image), brand_mark.MASTER, mx * k, my * k, ms * k)
    # Even-odd fill: letters never overlap, so each outline toggles the pixels it covers.
    subpaths, (_, word_height), (disc_fill, cx, cy, r) = _wordmark()
    mask = Image.new('L', image.size, 0)
    for poly in subpaths:
        shape = Image.new('L', image.size, 0)
        ImageDraw.Draw(shape).polygon([((wx + x * ws) * k, (wy + y * ws) * k) for x, y in poly], fill=255)
        mask = ImageChops.difference(mask, shape)
    image.paste(brand_mark._rgb(ink) + (255,), (0, 0), mask)
    x, y, rr = (wx + cx * ws) * k, (wy + cy * ws) * k, r * ws * k
    ImageDraw.Draw(image).ellipse([x - rr, y - rr, x + rr, y + rr], fill=brand_mark._rgb(disc_fill) + (255,))
    if accent is not None:
        _draw_accent(image, accent, ACCENT_WIDTH, ACCENT_HEIGHT, wy + word_height * ws + ACCENT_GAP, k)
    return image.reduce(SS).convert('RGB')


def installing_header():
    """The official mark and Fold accent in the installer’s square header slot."""
    k = SCALE * SS
    image = Image.new('RGBA', (HEADER_SIZE * k, HEADER_SIZE * k))
    mw, mh = brand_mark._mark_size(brand_mark.MASTER)
    mark_height = HEADER_MARK_WIDTH * mh / mw
    accent_width = ACCENT_WIDTH / 2
    accent_height = ACCENT_HEIGHT / 2
    top = (HEADER_SIZE - mark_height - HEADER_GAP - accent_height) / 2
    brand_mark.draw_mark(ImageDraw.Draw(image), brand_mark.MASTER, (HEADER_SIZE - HEADER_MARK_WIDTH) * k / 2,
                         top * k, HEADER_MARK_WIDTH * k / mw)
    _draw_accent(image, 'fold', accent_width, accent_height, top + mark_height + HEADER_GAP, k)
    return image.reduce(SS)


def vector(theme):
    field, ink = THEMES[theme]
    art, (x0, y0, _, _), _, _ = brand_mark.mark_svg(brand_mark.MASTER)
    (mx, my, ms), (wx, wy, ws) = _layout()
    pieces = art[art.index('>') + 1:art.rindex('</svg>')]
    word = WORDMARK.read_text(encoding='utf-8')
    word = word[word.index('>') + 1:word.rindex('</svg>')].replace(f'fill="{brand_mark.PAPER}"', f'fill="{ink}"')
    return ('<!-- Generated by scripts/installer_art.py; text stays native. -->\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}">'
            f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{field}"/>'
            f'<g transform="translate({mx - x0 * ms:.3f} {my - y0 * ms:.3f}) scale({ms:.5f})">{pieces}</g>'
            f'<g transform="translate({wx:.3f} {wy:.3f}) scale({ws:.6f})">{word}</g></svg>\n')


def outputs():
    result = {}
    for theme in THEMES:
        result[f'wizard-{theme}.png'] = brand_mark.png_bytes(plate(theme))
        result[f'wizard-{theme}.svg'] = vector(theme).encode()
        result[f'wizard-welcome-{theme}.png'] = brand_mark.png_bytes(plate(theme, 'registration'))
        result[f'wizard-finished-{theme}.png'] = brand_mark.png_bytes(plate(theme, 'proof-strip'))
        result[f'wizard-update-{theme}.png'] = brand_mark.png_bytes(plate(theme, 'update'))
        result[f'wizard-repair-{theme}.png'] = brand_mark.png_bytes(plate(theme, 'repair'))
    result['wizard-mark.png'] = brand_mark.png_bytes(brand_mark.raster(224, canvas=(256, 256)))
    result['wizard-installing.png'] = brand_mark.png_bytes(installing_header())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    options = parser.parse_args()
    expected = outputs()
    if options.check:
        stale = [name for name, data in expected.items() if not (OUT/name).exists() or (OUT/name).read_bytes() != data]
        if stale:
            raise SystemExit('Installer artwork is out of date: '+', '.join(stale))
        print('Installer artwork up to date')
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        for name, data in expected.items():
            (OUT/name).write_bytes(data)
        print(f'Wrote {len(expected)} installer artwork files')


if __name__ == '__main__':
    main()
