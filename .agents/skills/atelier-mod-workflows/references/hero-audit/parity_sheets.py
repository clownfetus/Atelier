"""Build one contact sheet per hero from completed parity checkpoints."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

from capture import REFERENCE_KINDS, REFERENCE_UNAVAILABLE, reference_panel


def crop_image(path, viewport):
    with Image.open(path) as source:
        rgba = source.convert('RGBA')
        matte = Image.new('RGBA', rgba.size, '#15161b')
        image = Image.alpha_composite(matte, rgba).convert('RGB')
    if not viewport and (bounds := rgba.getchannel('A').getbbox()):
        image = image.crop(bounds)
    if viewport:
        background = Image.new('RGB', image.size, '#14161b')
        activity = ImageChops.difference(image, background).convert('L')
        bounds = activity.point(lambda value: 255 if value > 13 else 0).getbbox()
        if bounds:
            left, top, right, bottom = bounds
            image = image.crop((max(0, left - 7), max(0, top - 7),
                                min(image.width, right + 7), min(image.height, bottom + 7)))
    return image


def _load_font(path, size):
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default()


def sheet(hero, records, target):
    font_folder = Path('C:/Windows/Fonts') if sys.platform == 'win32' else Path('/usr/share/fonts/truetype/dejavu')
    if sys.platform == 'win32':
        normal, bold = ('segoeui.ttf', 'seguisb.ttf')
    else:
        normal, bold = ('DejaVuSans.ttf', 'DejaVuSans-Bold.ttf')
    title = _load_font(font_folder / bold, 26)
    label = _load_font(font_folder / bold, 19)
    text = _load_font(font_folder / normal, 16)
    groups = [(folder, record, key, form) for folder, record in records
              for key, form in record['forms'].items() if {'front', 'back'} <= form['views'].keys()]
    if not groups:
        return
    width, stride = 1120, 277
    canvas = Image.new('RGB', (width, 54 + len(groups)*stride), '#202530')
    draw = ImageDraw.Draw(canvas)
    draw.text((17, 11), hero, font=title, fill='#eef2fc')
    for row, (folder, record, key, form) in enumerate(groups):
        y = 53 + stride*row
        item = record['costume']
        if key == 'gameplay':
            label_name = 'Gameplay'
        elif key.startswith('lobby-'):
            label_name = f'Lobby {key.removeprefix("lobby-")} · {form.get("label", key).removeprefix("Lobby · ")}'
        else:
            label_name = form.get('label', key)
        draw.text((17, y), f'{item["name"]} · {item["id"]} · {label_name}', font=label, fill='#eef2fc')
        caption, reference_path, reference_gap = reference_panel(record, key)
        panels = [(caption, reference_path, False), ('Front', form['views']['front'], True),
                  ('Back', form['views']['back'], True)]
        for index, (caption, name, viewport) in enumerate(panels):
            x = 17 + index * 367
            draw.rounded_rectangle((x, y+30, x+351, y+229), radius=5, fill='#15161b')
            if name and (folder / name).is_file():
                image = ImageOps.contain(crop_image(folder / name, viewport), (343, 192), Image.Resampling.LANCZOS)
                canvas.paste(image, (x + (352-image.width)//2, y+30+(200-image.height)//2))
            else:
                empty_label = reference_gap or 'Reference file unavailable · not verified'
                if viewport:
                    empty_label = 'Capture unavailable'
                draw.text((x+12, y+116), empty_label, font=text, fill='#b9c7df')
            draw.text((x, y+232), caption, font=text, fill='#b9c7df')
        states = record.get('review', {}).get(key, {})
        if states:
            display = ['Shape', 'Equipment', 'Materials', 'Pose']
            summary = '   ·   '.join(f'{name} {states[name.lower()]}' for name in display if name.lower() in states)
            if key == 'gameplay' and record.get('reference', {}).get('kind') not in (
                    REFERENCE_KINDS | {REFERENCE_UNAVAILABLE}):
                summary = 'Earlier review: ' + summary
            draw.text((17, y+253), summary, font=text, fill='#d8e1ee')
    canvas.save(target, quality=94, subsampling=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--hero', action='append', default=[], help='Four-digit hero IDs to rebuild')
    parser.add_argument('--after', type=Path, action='append', default=[],
                        help='Use reviewed retakes for matching costume forms')
    args = parser.parse_args()
    groups = defaultdict(list)
    for path in sorted(args.out.glob('*/checkpoint.json')):
        record = json.loads(path.read_text(encoding='utf-8'))
        item = record['costume']
        hero_id = item['hero_path'].rsplit('/', 1)[-1]
        if not args.hero or hero_id in args.hero:
            for batch in args.after:
                retake = batch / item['id'] / 'checkpoint.json'
                if not retake.is_file():
                    continue
                update = json.loads(retake.read_text(encoding='utf-8'))
                if update.get('error'):
                    continue
                if not update.get('review'):
                    if update.get('forms'):
                        print(f'Warning: skipping unreviewed retake {retake} (populate review.<form> to include with --after)',
                              file=sys.stderr)
                    continue
                for key, review in update['review'].items():
                    form = update['forms'].get(key, {})
                    views = {angle: (retake.parent / name).resolve() for angle, name in form.get('views', {}).items()}
                    if {'front', 'back'} <= views.keys() and all(frame.is_file() for frame in views.values()):
                        record.setdefault('forms', {})[key] = {**form, 'views': views}
                        record.setdefault('review', {})[key] = review
                        if key == 'gameplay':
                            reference = dict(update.get('reference', {}))
                            if reference.get('path'):
                                reference['path'] = str((retake.parent / reference['path']).resolve())
                            record['reference'] = reference
            groups[(hero_id, item['hero'])].append((path.parent, record))
    output = args.out / 'contact-sheets'
    output.mkdir(exist_ok=True)
    for (hero_id, hero), records in groups.items():
        target = output / f'{hero_id}.jpg'
        sheet(hero, records, target)
        print(target)


if __name__ == '__main__':
    main()
