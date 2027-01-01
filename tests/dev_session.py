# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Credentials for clients of the isolated, opt-in source automation runner."""
import json
import os
from pathlib import Path
import re
from urllib.request import Request, urlopen


def browser_cookies(origin):
    origin = origin.rstrip('/')
    if not re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{0,4}', origin):
        raise ValueError('Automation requires the exact loopback origin from the development server.')
    path = os.environ.get('ATELIER_DEV_SESSION')
    if not path:
        raise ValueError('Start the source server with -Automation and set ATELIER_DEV_SESSION to the printed path.')
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data['origin'] != origin or not re.fullmatch('[0-9a-f]{64}', data['token']):
        raise ValueError('The development session does not match this server.')
    return [dict(name='atelier_' + origin.rsplit(':', 1)[1], value=data['token'],
                 domain='127.0.0.1', path='/api/', httpOnly=True, sameSite='Strict')]


def open_api(request: Request, *, timeout):
    origin = 'http://' + request.host
    if not request.full_url.startswith(origin + '/api/'):
        raise ValueError('Only local Atelier API requests can use a development session.')
    cookie, = browser_cookies(origin)
    request.add_unredirected_header('Cookie', cookie['name'] + '=' + cookie['value'])
    return urlopen(request, timeout=timeout)
