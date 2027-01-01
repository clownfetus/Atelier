# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Hero artwork refreshes use saved icons offline and discover additions at each launch."""
from collections import Counter
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from atelier.hero_artwork import HeroArtwork, PAGES, PREFIX, parse_assets


def page(kind, ids):
    if kind in ('lord', 'kill'):
        suffix = 'Deluxe Avatar' if kind == 'lord' else 'Deluxe KO Prompt 1'
        return ''.join(f'<img src="{PREFIX}{"lord-icons" if kind == "lord" else "kill-icons"}/'
                       f'{"Magik" if cid == "1029" else "Thor"}%20{suffix.replace(" ", "%20")}.png" '
                       f'alt="{"Magik" if cid == "1029" else "Thor"} {suffix}">' for cid in ids).encode()
    folder, filename = {'avatar':('hero-icons-avatars', 'img_squarehead_{}0010_avatar'),
        'logo':('hero-logos', 'img_herologo_{}_logo'), 'story':('hero-story-images', 'img_herostory_{}01_hover'),
        'prestige':('hero-prestige-images', 'img_prestige_{}0010_hero'),
        'signature':('hero-signatures', 'img_story_herosign_{}_sign')}[kind]
    return ''.join(f'<img src="{PREFIX}{folder}/{filename.format(cid)}.png">' for cid in ids).encode()


class Artwork(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        worker = patch.object(HeroArtwork, '_start_sharpening')
        self.workers = worker.start()
        self.addCleanup(worker.stop)
        raw = BytesIO()
        Image.new('RGBA', (136,136), (10,100,200,120)).save(raw, 'PNG')
        self.raw = raw.getvalue()

    def test_parser_uses_default_numeric_avatar_and_ignores_navigation_and_alternate_forms(self):
        html = f'''<img src="https://rivalskins.com/wp-content/uploads/marvel-assets/ui/heroes/avatar/magik_avatar.png">
          <img src="{PREFIX}hero-icons-avatars/magik_avatar.png">
          <img src="{PREFIX}hero-icons-avatars/img_squarehead_10290011_avatar.png">
          <img src="{PREFIX}hero-icons-avatars/img_squarehead_10290010_avatar.png">'''
        result = parse_assets(html, 'avatar', {'magik':'1029'})
        self.assertEqual(list(result), ['1029'])
        self.assertTrue(result['1029'].endswith('10290010_avatar.png'))

    def test_lord_and_kill_ownership_requires_an_exact_page_label(self):
        for kind, folder, filename, suffix in (
                ('lord', 'lord-icons', 'item_herohead_21029020', 'Deluxe Avatar'),
                ('kill', 'kill-icons', 'item_kill_2102912', 'Deluxe KO Prompt 1')):
            url = f'{PREFIX}{folder}/{filename}.png'
            html = f'<img src="{url}" alt="Magik {suffix}">'
            self.assertEqual(parse_assets(html, kind, {'magik': '1029'}), {'1029': url})
            self.assertEqual(parse_assets(f'<img src="{url}" alt="{filename}">', kind, {'magik': '1029'}), {})
            self.assertEqual(parse_assets(html, kind, {'magneto': '1037'}), {})
            self.assertEqual(parse_assets(html.replace('Magik ', 'Dark Magik '), kind, {'magik': '1029'}), {})
            self.assertEqual(parse_assets(html + html.replace(filename, filename+'1'), kind, {'magik': '1029'}), {})
            self.assertEqual(parse_assets(html.replace('rivalskins.com/', 'rivalskins.com.evil/'), kind, {'magik': '1029'}), {})

    def test_hero_names_exclude_npcs_and_ambiguous_ids(self):
        art = HeroArtwork(self.root)
        entries = {'1029': {'name': 'Magik'}, '2029': {'name': 'Magik'},
                   '1035': {'name': 'Thor'}, '1099': {'name': 'Thor'}}
        with patch('atelier.hero_artwork.threading.Thread') as worker:
            art.start_update(entries)
        self.assertEqual(worker.call_args.kwargs['args'], ({'magik': '1029'}, set()))

    def test_each_launch_checks_all_pages_and_downloads_only_new_artwork(self):
        ids, calls = ['1029'], []
        def fetch(url):
            calls.append(url)
            kind = next((k for k,v in PAGES.items() if v==url), None)
            return (page(kind, ids) if kind else self.raw), {}
        with patch('atelier.hero_artwork.fetch', side_effect=fetch):
            first = HeroArtwork(self.root)
            first.update({'magik': '1029', 'thor': '1035'})
            self.assertIsNotNone(first.image('1029', 'prestige'))
            self.assertIsNotNone(first.image('1029', 'signature'))
            self.assertIsNotNone(first.image('1029', 'avatar'))
            self.assertIsNotNone(first.image('1029', 'logo'))
            ids.append('1035')
            second = HeroArtwork(self.root)
            second.update({'magik': '1029', 'thor': '1035'})
            self.assertIsNotNone(second.image('1035', 'prestige'))
            self.assertIsNotNone(second.image('1035', 'signature'))
        for kind, url in PAGES.items():
            self.assertEqual(Counter(calls)[url], 2, kind)
            self.assertIsNotNone(second.image('1035', kind), kind)
        self.assertIsNone(second.status()['error'])
        self.assertEqual(len([url for url in calls if url not in PAGES.values()]), 14)
        self.assertEqual(second.status()['avatars'], 2)
        self.assertEqual(second.status()['logos'], 2)
        self.assertIsNotNone(second.image('1035','avatar'))
        self.assertIsNotNone(second.image('1035','story'))

    def test_primary_artwork_keeps_rivalskins_avatar_available_on_demand(self):
        art = HeroArtwork(self.root)
        entries = {'1029': {'name': 'Magik',
                            'avatar': 'https://cdn.starsong.dev/marvel-rivals/objects/aa/' + 'a' * 64 + '?width=342'}}
        self.assertEqual(art.status(entries)['avatars'], 1)

        def fetch(url):
            kind = next((key for key, page_url in PAGES.items() if page_url == url), None)
            return (page(kind, ['1029']) if kind else self.raw), {}

        with patch('atelier.hero_artwork.threading.Thread') as worker:
            art.start_update(entries)
        with patch('atelier.hero_artwork.fetch', side_effect=fetch):
            art.update(*worker.call_args.kwargs['args'])
            avatar = art._path(art.entries['1029']['avatar'])
            self.assertEqual(art.status(entries)['avatars'], 1)
            self.assertFalse(avatar.is_file())
            self.assertEqual(art.image('1029', 'avatar'), avatar)
            self.assertTrue(avatar.is_file())

    def test_story_matches_only_url_character_codes_and_prefers_first_story(self):
        urls=[f'{PREFIX}hero-story-images/img_herostory_105702_hover.png',
              f'{PREFIX}hero-story-images/img_herostory_105701_hover.png',
              f'{PREFIX}hero-story-images/img_herostory_102901_hover.png',
              f'{PREFIX}hero-story-images/Deadpool%20Story.png']
        for order in (urls,urls[::-1]):
            result=parse_assets(''.join(f'<img src="{url}" alt="Wrong hero">' for url in order),'story',{'deadpool story':'1111'})
            self.assertEqual(result,{'1057':urls[1],'1029':urls[2]})

    def test_signatures_use_verified_numeric_hero_ids_and_cache_on_demand(self):
        base = PREFIX+'hero-signatures/'
        url = base+'img_story_herosign_1036_sign.png'
        html = f'<img src="{base}Spider-Man%20Signature.png"><img src="{url}"><img src="{base}img_story_herosign_9999_sign.png">'
        self.assertEqual(parse_assets(html, 'signature', {'spiderman': '1029'}), {'1036': url})
        self.assertEqual(parse_assets(html.replace('rivalskins.com/', 'rivalskins.com.evil/'), 'signature', {}), {})
        artwork = HeroArtwork(self.root)
        artwork.entries = {'1036': {'signature': url}}
        with patch('atelier.hero_artwork.fetch', return_value=(self.raw, {})) as get:
            image = artwork.image('1036', 'signature')
            self.assertTrue(image.is_file())
            self.assertEqual(artwork.image('1036', 'signature'), image)
            get.assert_called_once_with(url)
        artwork.entries['1029'] = {'signature': base+'img_story_herosign_1029_sign.png'}
        with patch('atelier.hero_artwork.fetch', side_effect=OSError('offline')) as get:
            self.assertEqual(artwork.image('1036', 'signature'), image)
            self.assertIsNone(artwork.image('1029', 'signature'))
            self.assertIsNone(artwork.image('1029', 'signature'))
            get.assert_called_once()

    def test_prestige_uses_explicit_ids_and_downloads_only_when_requested(self):
        base = PREFIX+'hero-prestige-images/'
        urls = [base+'spider-man_prestige.png', base+'img_prestige_10360010_hero.png',
                base+'img_prestige_10110013_hero.png', base+'img_prestige_99990010_hero.png']
        parsed = parse_assets(''.join(f'<img src="{url}">' for url in urls), 'prestige', {})
        self.assertEqual(parsed, {'1036': urls[1], '1011': urls[2]})
        artwork = HeroArtwork(self.root)
        artwork.entries = {'1036': {'prestige': urls[1]}}
        with patch('atelier.hero_artwork.fetch', return_value=(self.raw, {})) as get:
            first = artwork.image('1036', 'prestige')
            self.assertTrue(first.is_file())
            self.assertEqual(artwork.image('1036', 'prestige'), first)
            get.assert_called_once_with(urls[1])
        offline = HeroArtwork(self.root)
        offline.entries = artwork.entries
        with patch('atelier.hero_artwork.fetch', side_effect=OSError('offline')) as get:
            self.assertEqual(offline.image('1036', 'prestige'), first)
            get.assert_not_called()

    def test_hood_uses_published_portrait_instead_of_silhouette_in_either_page_order(self):
        urls=[f'{PREFIX}hero-icons-avatars/img_squarehead_10660010_avatar.png',
              f'{PREFIX}hero-icons-avatars/img_squarehead_10660011_avatar.png']
        for order in (urls,urls[::-1]):
            html=''.join(f'<img src="{url}">' for url in order)
            self.assertEqual(parse_assets(html,'avatar',{}),{'1066':urls[1]})
        self.assertEqual(parse_assets(f'<img src="{PREFIX}hero-icons-avatars/img_squarehead_10290011_avatar.png">','avatar',{}),{})

    def test_offline_launch_keeps_cached_icons_and_transparency(self):
        def fetch(url):
            kind = next((k for k,v in PAGES.items() if v==url), None)
            return (page(kind, ['1029']) if kind else self.raw), {}
        with patch('atelier.hero_artwork.fetch', side_effect=fetch):
            artwork = HeroArtwork(self.root)
            artwork.update({'magik': '1029', 'thor': '1035'})
        offline = HeroArtwork(self.root)
        with patch('atelier.hero_artwork.fetch', side_effect=OSError('offline')):
            offline.update({'magik': '1029', 'thor': '1035'})
            icon = offline.image('1029','avatar')
            self.assertIsNotNone(icon)
            with Image.open(icon) as image:
                self.assertEqual(image.getpixel((0,0))[3],120)
        self.assertIn('offline', offline.status()['error'])
        self.assertFalse(offline.status()['updating'])

    def test_story_banners_are_served_upscaled_and_sharpened_even_offline(self):
        def fetch(url):
            kind = next((k for k,v in PAGES.items() if v==url), None)
            return (page(kind, ['1029']) if kind else self.raw), {}
        with patch('atelier.hero_artwork.fetch', side_effect=fetch):
            artwork = HeroArtwork(self.root)
            artwork.update({'magik': '1029', 'thor': '1035'})
        original = artwork.image('1029', 'story')
        self.assertFalse(original.name.endswith('-x4.webp'))
        self.assertEqual(artwork.sharp_pending, [original])
        artwork._sharpen_banners()
        story = artwork.image('1029', 'story')
        self.assertTrue(story.name.endswith('-x4.webp'), story)
        with Image.open(story) as image:
            self.assertEqual(image.size, (544, 544))
            self.assertEqual(image.mode, 'RGBA')
        # A banner cached before sharpening existed is upscaled on the next launch, offline too.
        story.unlink()
        self.assertFalse(artwork.image('1029', 'story').name.endswith('-x4.webp'))
        offline = HeroArtwork(self.root)
        with patch('atelier.hero_artwork.fetch', side_effect=OSError('offline')):
            offline.update({'magik': '1029', 'thor': '1035'})
        self.assertEqual(offline.image('1029', 'story'), original)
        offline._sharpen_banners()
        self.assertTrue(offline.image('1029', 'story').name.endswith('-x4.webp'))

    def test_a_failed_upscale_keeps_serving_the_original_banner(self):
        def fetch(url):
            kind = next((k for k,v in PAGES.items() if v==url), None)
            return (page(kind, ['1029']) if kind else self.raw), {}
        with patch('atelier.hero_artwork.fetch', side_effect=fetch), \
             patch('atelier.upscale.upscale', side_effect=MemoryError('no room')):
            artwork = HeroArtwork(self.root)
            artwork.update({'magik': '1029', 'thor': '1035'})
            artwork.image('1029', 'story')
            artwork._sharpen_banners()
        story = artwork.image('1029', 'story')
        self.assertIsNotNone(story)
        self.assertFalse(story.name.endswith('-x4.webp'))
        self.assertIsNone(artwork.status()['error'])
        self.assertEqual(artwork.sharp_pending, [])
        self.assertFalse(artwork.sharp_running)

    def test_only_requested_stories_are_queued_once_without_blocking_navigation(self):
        artwork = HeroArtwork(self.root)
        artwork.entries = {cid: {'story': f'{PREFIX}hero-story-images/img_herostory_{cid}01_hover.png'}
                           for cid in ('1029', '1035')}
        for entry in artwork.entries.values():
            path = artwork._path(entry['story'])
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.new('RGBA', (8, 8)).save(path, 'WEBP')
        path = artwork.image('1035', 'story')
        self.assertEqual(artwork.image('1035', 'story'), path)
        self.assertEqual(artwork.sharp_pending, [path])
        self.assertEqual(self.workers.call_count, 1)
        with patch('atelier.upscale.upscale', side_effect=lambda image: image.resize((32,32))):
            artwork._sharpen_banners()
        self.assertEqual(artwork.image('1035', 'story'), artwork._sharp_path(path))
        self.assertEqual(artwork.sharp_pending, [])
        self.assertFalse(artwork._sharp_path(artwork._path(artwork.entries['1029']['story'])).exists())


if __name__ == '__main__':
    unittest.main()
