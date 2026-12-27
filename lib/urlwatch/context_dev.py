"""Opt-in Markdown collection for public HTTPS pages."""

import http.client
import ipaddress
import json
import os
import re
import socket
import time
from contextlib import closing
from urllib.parse import urlsplit

MAX_BYTES = 2 * 1024 * 1024


def check_destination(url):
    # Restrict the authority before parsing to exclude credentials, ports,
    # numeric IPs and ambiguous spellings. Never forward query strings.
    if not isinstance(url, str) or not re.fullmatch(
            r'https://(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}/[a-zA-Z0-9_./~-]*', url):
        raise ValueError('Expected a public HTTPS page with a simple path')
    addresses = socket.getaddrinfo(urlsplit(url).hostname, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError('No address')
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global or ip.is_multicast:
            raise ValueError('Non-public address')


def fetch(url, key):
    body = json.dumps({'url': url, 'formats': {'markdown': True},
                       'sharedParams': {'mainContentOnly': True}, 'maxAgeMs': 0})
    headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
    # No redirects, cookies, automatic retries or transparent decompression.
    deadline = time.monotonic() + 55
    with closing(http.client.HTTPSConnection('api.context.dev', timeout=45)) as client:
        client.request('POST', '/v1/web/scrape', body, headers)
        with client.getresponse() as response:
            if response.status != 200 or response.getheader('Content-Encoding', 'identity') != 'identity':
                raise ValueError('Unexpected response')
            data = bytearray()
            while chunk := response.read1(65536):
                if len(data) + len(chunk) > MAX_BYTES or time.monotonic() > deadline:
                    raise ValueError('Response limit exceeded')
                data.extend(chunk)
            if response.length:
                raise ValueError('Short response')
    return json.loads(data.decode('utf-8'))


def collect(url):
    key = os.environ.get('CONTEXT_DEV_API_KEY', '').strip()
    if not key:
        raise ValueError('Missing CONTEXT_DEV_API_KEY')
    try:
        check_destination(url)
        page = fetch(url, key)
        markdown = page['markdown']
        text = markdown['data']
        if (page['url'] == url and not page.get('error') and page.get('isPartial', False) is False
                and markdown['requested'] is True and markdown['success'] is True
                and markdown.get('isTruncated', False) is False and page.get('isTruncated', False) is False
                and isinstance(text, str) and text.strip() and key not in text):
            return text.strip()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException, RecursionError):
        # Never include transport exceptions or provider response bodies in reports.
        pass
    raise ValueError('Context.dev collection failed or returned incomplete Markdown')
