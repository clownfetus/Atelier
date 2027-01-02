# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Sending reports, follow-ups and My reports, against an in-process stand-in for the service.

The stand-in follows service/reports (whose own tests check the real Worker code): a report
starts, its ZIP is uploaded with its exact size, then it is submitted. Nothing leaves the PC.
"""
import base64
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import report_client as C
from atelier import reports as R

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64
SYSTEM = {'atelier_version': '1.3.1', 'install_type': 'source', 'os': 'Test OS'}


class Reply(io.BytesIO):
    def __init__(self, status, value):
        super().__init__(json.dumps(value).encode())
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeService:
    """Just enough of service/reports to check what Atelier sends and keeps."""

    def __init__(self):
        self.tickets, self.requests, self.down = {}, [], False
        self.replies = {}

    def __call__(self, request, timeout=None):
        if self.down:
            raise urllib.error.URLError('offline')
        url = urllib.parse.urlsplit(request.full_url)
        method, parts = request.get_method(), url.path.strip('/').split('/')
        headers = {k.lower(): v for k, v in request.header_items()}
        data = request.data.read() if hasattr(request.data, 'read') else request.data
        self.requests.append((method, url.path, headers))
        body = json.loads(data) if headers.get('content-type') == 'application/json' else None
        auth = headers.get('authorization', '')
        if method == 'POST' and url.path == '/v1/reports':
            number = len(self.tickets) + 1
            ticket = {'id': f'{number:020x}', 'secret': f'secret-{number:04d}-abcdefghijklmnop', 'state': 'uploading',
                      'files': {f['name']: f['bytes'] for f in body['files']}, 'got': {}, 'report': body['report'],
                      'install': headers['x-atelier-install'], 'messages': []}
            self.tickets[ticket['id']] = ticket
            return Reply(201, {'ok': True, 'id': ticket['id'], 'secret': ticket['secret'], 'upload': [
                {'name': n, 'bytes': b, 'path': f"/v1/reports/{ticket['id']}/files/{n}"} for n, b in ticket['files'].items()]})
        if method == 'POST' and url.path == '/v1/reports/status':
            out = []
            for item in body['reports']:
                ticket = self.tickets.get(item['id'])
                if not ticket or item['secret'] != ticket['secret']:
                    out.append({'id': item['id'], 'state': 'not_found'})
                    continue
                out.append({'id': ticket['id'], 'state': ticket['state'], **self.replies.get(ticket['id'], {
                    'status': 'sent', 'messages': []}), 'updated': '2027-01-02T00:00:00Z'})
            return Reply(200, {'ok': True, 'reports': out})
        ticket = self.tickets.get(parts[2]) if len(parts) > 2 else None
        if not ticket or auth != f"Bearer {ticket['secret']}":
            return Reply(404, {'ok': False, 'error': 'That report was not found.'})
        if method == 'PUT' and parts[3] == 'files':
            assert int(headers['content-length']) == len(data) == ticket['files'][parts[4]]
            ticket['got'][parts[4]] = data
            return Reply(200, {'ok': True})
        if method == 'POST' and parts[3] == 'submit':
            if set(ticket['got']) != set(ticket['files']):
                return Reply(409, {'ok': False, 'error': 'Still waiting for files.'})
            ticket['state'] = 'filed'
            return Reply(200, {'ok': True, 'state': 'filed'})
        if method == 'POST' and parts[3] == 'messages' and len(parts) == 4:
            message = {'id': f'{len(ticket["messages"]) + 1:012x}', 'text': body['text'], 'files': body['files'], 'got': {}}
            ticket['messages'].append(message)
            return Reply(201, {'ok': True, 'message_id': message['id'], 'upload': [
                {'name': f['name'], 'bytes': f['bytes'],
                 'path': f"/v1/reports/{ticket['id']}/messages/{message['id']}/files/{f['name']}"} for f in body['files']]})
        if method == 'PUT' and parts[3] == 'messages':
            message = next(m for m in ticket['messages'] if m['id'] == parts[4])
            message['got'][parts[6]] = data
            return Reply(200, {'ok': True})
        if method == 'POST' and parts[3] == 'messages' and parts[5] == 'submit':
            return Reply(200, {'ok': True, 'state': 'posted'})
        return Reply(404, {'ok': False, 'error': 'Not found.'})


class ReportClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='atelier-report-client-')
        self.addCleanup(self.tmp.cleanup)
        self.data = self.tmp.name
        self.bundles = os.path.join(self.data, '_cache', 'report_bundles')
        self.logs = os.path.join(self.data, '_logs')
        os.makedirs(self.logs)
        with open(os.path.join(self.logs, '2027-01-01_10-00-00.txt'), 'w', encoding='utf-8') as log:
            log.write('[atelier] Atelier 1.3.1\nexport failed\n')
        self.store = C.Store(self.data)
        self.service = FakeService()

    def bundle(self, **fields):
        request = R.clean_request({'what_happened': 'Export failed\nsecond line', **fields})
        return R.build_bundle(self.bundles, request, system=SYSTEM, redactor=lambda t: t, logs_dir=self.logs,
                              project_archive=lambda name: None)

    def send(self, **fields):
        manifest = self.bundle(**fields)
        return C.send_bundle(self.store, self.bundles, manifest['id'], version='1.3.1', base='https://reports.test',
                             opener=self.service)

    def test_sends_the_previewed_zip_as_one_file_and_keeps_only_the_secret_here(self):
        entry = self.send(log_days=2, screenshots=[{'data': 'data:image/png;base64,' + base64.b64encode(PNG).decode()}])
        self.assertEqual((entry['state'], entry['status'], entry['title']), ('filed', 'sent', 'Export failed'))
        self.assertNotIn('secret', entry)
        ticket = self.service.tickets[entry['id']]
        self.assertEqual(list(ticket['got']), ['report.zip'])
        zip_path, _ = R.bundle_path(self.bundles, os.listdir(self.bundles)[0])
        self.assertEqual(ticket['got']['report.zip'], Path(zip_path).read_bytes())
        self.assertEqual(ticket['report']['attachments']['screenshots'], ['screenshot-1.png'])
        self.assertEqual(self.store.get(entry['id'])['secret'], ticket['secret'])
        self.assertRegex(ticket['install'], r'^[a-f0-9]{32}$')
        self.assertEqual(self.store.identity()['install_id'], ticket['install'])

    def test_an_idea_without_files_sends_no_upload(self):
        entry = self.send(kind='idea')
        self.assertEqual(self.service.tickets[entry['id']]['files'], {})
        self.assertEqual(entry['kind'], 'idea')

    def test_offline_keeps_nothing_and_offers_a_public_issue(self):
        self.service.down = True
        with self.assertRaises(C.ServiceError) as caught:
            self.send()
        self.assertTrue(caught.exception.offline)
        self.assertEqual(self.store.entries(), [])
        url = C.public_issue_url({'kind': 'problem', 'what_happened': 'Export failed', 'system': SYSTEM})
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        self.assertTrue(url.startswith(C.PUBLIC_NEW_ISSUE))
        self.assertEqual(query['title'], ['Problem: Export failed'])
        self.assertIn('Atelier 1.3.1', query['body'][0])

    def test_refresh_reads_replies_and_marks_them_unread_until_seen(self):
        entry = self.send()
        C.refresh(self.store, version='1.3.1', base='https://reports.test', opener=self.service)
        self.assertFalse(C.public_entry(self.store.get(entry['id']))['unread'])
        self.service.replies[entry['id']] = {'status': 'need_info', 'messages': [{'id': 5, 'at': 'x', 'text': 'Which hero?'}],
                                             'experiment': {'url': 'https://evil.test/x', 'name': 'x'}}
        rows = C.refresh(self.store, version='1.3.1', base='https://reports.test', opener=self.service)
        self.assertEqual(rows[0]['status_label'], 'Need more from you')
        self.assertTrue(rows[0]['unread'])
        self.assertIsNone(rows[0]['experiment'])
        C.mark_seen(self.store, entry['id'])
        self.assertFalse(C.public_entry(self.store.get(entry['id']))['unread'])
        self.service.replies[entry['id']] = {'status': 'fixed', 'fixed_in': '1.3.2', 'messages': [
            {'id': 5, 'at': 'x', 'text': 'Which hero?'}]}
        rows = C.refresh(self.store, version='1.3.1', base='https://reports.test', opener=self.service)
        self.assertEqual((rows[0]['status_label'], rows[0]['unread']), ('Fixed in 1.3.2', True))

    def test_a_report_the_service_no_longer_has(self):
        entry = self.send()
        self.store.update(entry['id'], lambda row: {**row, 'secret': 'wrong-secret-abcdefghijk'})
        rows = C.refresh(self.store, version='1.3.1', base='https://reports.test', opener=self.service)
        self.assertEqual(rows[0]['status'], 'not_found')

    def test_followup_with_files(self):
        entry = self.send()
        extra = self.bundle(log_days=1)
        updated = C.send_followup(self.store, entry['id'], 'It was Black Queen', version='1.3.1',
                                  bundle_root=self.bundles, bundle_id=extra['id'], base='https://reports.test',
                                  opener=self.service)
        message = self.service.tickets[entry['id']]['messages'][0]
        self.assertEqual((message['text'], list(message['got'])), ('It was Black Queen', ['followup.zip']))
        self.assertEqual(updated['followups'][0]['text'], 'It was Black Queen')
        with self.assertRaises(C.ServiceError):
            C.send_followup(self.store, entry['id'], '  ', version='1.3.1', base='https://reports.test',
                            opener=self.service)

    def test_export_and_import_move_reports_to_another_pc(self):
        entry = self.send()
        exported = C.export_identity(self.store)
        other = C.Store(os.path.join(self.data, 'other'))
        self.assertEqual(C.import_identity(other, exported), 1)
        self.assertEqual(C.import_identity(other, exported), 0)
        self.assertEqual(other.get(entry['id'])['secret'], self.store.get(entry['id'])['secret'])
        self.assertNotEqual(other.identity()['install_id'], self.store.identity()['install_id'])
        with self.assertRaises(ValueError):
            C.import_identity(other, {'reports': []})

    def test_the_store_is_outside_what_reset_data_removes(self):
        self.store.identity()
        self.assertTrue(self.store.root.startswith(os.path.join(self.data, '_preferences')))


class ScreenshotTest(unittest.TestCase):
    def test_only_real_pictures_within_limits(self):
        good = 'data:image/png;base64,' + base64.b64encode(PNG).decode()
        self.assertEqual(R.clean_screenshots([good]), [('png', PNG)])
        self.assertEqual(R.clean_screenshots([]), [])
        for bad, message in [
            (['data:image/png;base64,' + base64.b64encode(b'<svg/>').decode()], 'PNG, JPEG or WebP'),
            (['not a data url'], 'too large'),
            ([good] * (R.MAX_SCREENSHOTS + 1), 'at most'),
            ('x', 'list'),
        ]:
            with self.assertRaisesRegex(ValueError, message):
                R.clean_screenshots(bad)

    def test_ideas_can_carry_screenshots(self):
        good = 'data:image/png;base64,' + base64.b64encode(PNG).decode()
        request = R.clean_request({'kind': 'idea', 'what_happened': 'A darker theme', 'screenshots': [good]})
        self.assertEqual(len(request['screenshots']), 1)


if __name__ == '__main__':
    unittest.main()
