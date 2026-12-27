# -*- coding: utf-8 -*-
#
# This file is part of urlwatch (https://thp.io/2008/urlwatch/).
# Copyright (c) 2008-2026 Thomas Perl <m@thp.io>
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions
# are met:
#
# 1. Redistributions of source code must retain the above copyright
#    notice, this list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
# 3. The name of the author may not be used to endorse or promote products
#    derived from this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE AUTHOR ``AS IS'' AND ANY EXPRESS OR
# IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES
# OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED.
# IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT,
# INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT
# NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
# DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
# THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF
# THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.


import email.utils
import hashlib
import http
import logging
import os
import re
import subprocess
import textwrap
from typing import FrozenSet, Iterable, Optional, Set

import requests
from requests.packages.urllib3.exceptions import InsecureRequestWarning

import urlwatch

from . import context_dev
from .filters import FilterBase
from .util import TrackSubClasses, should_ignore_http_code

requests.packages.urllib3.disable_warnings(InsecureRequestWarning)

logger = logging.getLogger(__name__)


class ShellError(Exception):
    """Exception for shell commands with non-zero exit code"""

    def __init__(self, result, stdout_data, stderr_data, stderr_config):
        Exception.__init__(self)
        self.result = result
        self.stdout_data = stdout_data
        self.stderr_data = stderr_data
        self.stderr_config = stderr_config

    def __str__(self):
        stdout = '\n'.join(('=' * 30, 'stdout from failed process:', repr(self.stdout_data), '=' * 30))
        stderr = '\n'.join(('=' * 30, 'stderr from failed process:', repr(self.stderr_data), '=' * 30))
        return '%s: Exit status %d\nstderr behavior: %r\n%s\n%s' % (
            self.__class__.__name__,
            self.result,
            self.stderr_config,
            stdout,
            stderr,
        )


class NotModifiedError(Exception):
    """Exception raised on HTTP 304 responses"""
    ...


class BrowserHttpError(Exception):
    """Exception raised on non-ok HTTP status codes returned by browser"""
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


class JobBase(object, metaclass=TrackSubClasses):
    __subclasses__ = {}

    __required__ = ()
    __optional__ = ()

    def __init__(self, **kwargs):
        # Set optional keys to None
        for k in self.__optional__:
            if k not in kwargs:
                setattr(self, k, None)

        # Fail if any required keys are not provided
        for k in self.__required__:
            if k not in kwargs:
                raise ValueError('Required field %s missing: %r' % (k, kwargs))

        for k, v in list(kwargs.items()):
            setattr(self, k, v)

    @classmethod
    def job_documentation(cls):
        result = []
        for sc in TrackSubClasses.sorted_by_kind(cls):
            if sc.__doc__:
                result.append('  * %s - %s' % (sc.__kind__, sc.__doc__))
            else:
                result.append('  * %s' % (sc.__kind__,))

            for msg, value in (('    Required keys: ', sc.__required__), ('    Optional keys: ', sc.__optional__)):
                if value:
                    values = ('\n' + (len(msg) * ' ')).join(textwrap.wrap(', '.join(value), 79 - len(msg)))
                    result.append('%s%s' % (msg, values))
            result.append('')
        return '\n'.join(result)

    def get_location(self):
        raise NotImplementedError()

    def set_base_location(self):
        raise NotImplementedError()

    def pretty_name(self):
        raise NotImplementedError()

    def serialize(self):
        d = {'kind': self.__kind__}
        d.update(self.to_dict())
        return d

    @classmethod
    def unserialize(cls, data):
        if 'kind' not in data:
            # Try to auto-detect the kind of job based on the available keys
            kinds = [subclass.__kind__ for subclass in list(cls.__subclasses__.values())
                     if all(required in data for required in subclass.__required__) and not any(
                     key not in subclass.__required__ and key not in subclass.__optional__ for key in data)]

            if len(kinds) == 1:
                kind = kinds[0]
            elif len(kinds) == 0:
                raise ValueError('Kind is not specified, and no job matches: %r' % (data,))
            else:
                raise ValueError('Multiple kinds of jobs match %r: %r' % (data, kinds))
        else:
            kind = data['kind']

        return cls.__subclasses__[kind].from_dict(data)

    def to_dict(self):
        return {k: getattr(self, k) for keys in (self.__required__, self.__optional__) for k in keys
                if getattr(self, k) is not None}

    @classmethod
    def from_dict(cls, data):
        return cls(**{k: v for k, v in list(data.items()) if k in cls.__required__ or k in cls.__optional__})

    def __repr__(self):
        return '<%s %s>' % (self.__kind__, ' '.join('%s=%r' % (k, v) for k, v in list(self.to_dict().items())))

    def _set_defaults(self, defaults):
        if isinstance(defaults, dict):
            for key, value in defaults.items():
                if key in self.__optional__ and getattr(self, key) is None:
                    setattr(self, key, value)

    def with_defaults(self, config):
        new_job = JobBase.unserialize(self.serialize())
        cfg = config.get('job_defaults')
        if isinstance(cfg, dict):
            new_job._set_defaults(cfg.get(self.__kind__))
            new_job._set_defaults(cfg.get('all'))
        return new_job

    def get_guid(self):
        location = self.get_location()
        sha_hash = hashlib.new('sha1')
        sha_hash.update(location.encode('utf-8'))
        return sha_hash.hexdigest()

    def retrieve(self, job_state):
        raise NotImplementedError()

    def main_thread_enter(self):
        """Called from the main thread before running the job"""
        ...

    def main_thread_exit(self):
        """Called from the main thread after running the job"""
        ...

    def format_error(self, exception, tb):
        return tb

    def should_ignore_error(self, exception) -> bool:
        return False


class Job(JobBase):
    __required__ = ()
    __optional__ = ('name', 'comment', 'filter', 'max_tries', 'diff_tool', 'compared_versions', 'diff_filter', 'enabled', 'user_visible_url', 'tags')

    def matching_tags(self, tags: Iterable[str]) -> Set[str]:
        return self.tags.intersection(tags)

    # determine if hyperlink "a" tag is used in HtmlReporter
    def location_is_url(self):
        return re.match("^([a-zA-Z0-9+.-]+)://", self.get_location())

    def pretty_name(self):
        return self.name if self.name else self.get_location()

    def is_enabled(self):
        return self.enabled is None or self.enabled

    @property
    def tags(self) -> Optional[FrozenSet[str]]:
        return self._tags

    @tags.setter
    def tags(self, value: Optional[Iterable[str]]):
        if value is None:
            self._tags = None
        elif isinstance(value, str):
            self._tags = frozenset([value])
        else:
            self._tags = frozenset(value)


class ContextJob(Job):
    """Collect a public HTTPS page as Markdown via Context.dev"""

    __kind__ = 'context'
    __required__ = ('context_url',)

    def is_enabled(self):
        # A quoted YAML "false" must never trigger a paid request.
        return self.enabled is None or self.enabled is True

    def get_location(self):
        return self.user_visible_url or self.context_url

    def set_base_location(self, location):
        self.context_url = location

    def get_guid(self):
        # Keep raw URL and Markdown snapshots separate for the same page.
        return hashlib.sha1(('context:' + self.context_url).encode('utf-8')).hexdigest()

    def retrieve(self, job_state):
        if not self.is_enabled():
            raise ValueError('Context.dev job disabled')
        return context_dev.collect(self.context_url)


class ShellJob(Job):
    """Run a shell command and get its standard output"""

    __kind__ = 'shell'

    __required__ = ('command',)
    __optional__ = ('stderr',)

    def get_location(self):
        return self.user_visible_url or self.command

    def set_base_location(self, location):
        self.command = location

    def retrieve(self, job_state):
        if not self.stderr or self.stderr == 'ignore':
            # Report stderr output for non-zero exit code,
            # but ignore stderr output with zero exit code
            stderr = subprocess.PIPE
        elif self.stderr == 'urlwatch':
            # Legacy behavior, forward stderr output to urlwatch's stderr
            stderr = None
        elif self.stderr == 'fail':
            # Treat any output on stderr as failure (even with zero exit code)
            stderr = subprocess.PIPE
        elif self.stderr == 'stdout':
            # Combine stderr into stdout (kind of like "2>&1" on the shell)
            stderr = subprocess.STDOUT
        else:
            raise ValueError('Invalid value for "stderr": %s' % (self.stderr,))

        process = subprocess.Popen(self.command, stdout=subprocess.PIPE, stderr=stderr, shell=True)
        stdout_data, stderr_data = process.communicate()
        result = process.wait()
        if result != 0:
            raise ShellError(result, stdout_data, stderr_data, self.stderr)
        elif self.stderr == 'fail' and stderr_data:
            # Exit code zero, but stderr contains data, and we want to fail
            raise ShellError(result, stdout_data, stderr_data, self.stderr)

        if FilterBase.filter_chain_needs_bytes(self.filter):
            return stdout_data

        return stdout_data.decode('utf-8')


class UrlJob(Job):
    """Retrieve an URL from a web server"""

    __kind__ = 'url'

    __required__ = ('url',)
    __optional__ = ('cookies', 'data', 'json', 'method', 'ssl_no_verify', 'ignore_cached', 'http_proxy',
                    'https_proxy', 'headers', 'ignore_connection_errors', 'ignore_http_error_codes', 'encoding',
                    'timeout', 'ignore_timeout_errors', 'ignore_too_many_redirects', 'ignore_incomplete_reads')

    CHARSET_RE = re.compile('text/(html|plain); charset=([^;]*)')

    def get_location(self):
        return self.user_visible_url or self.url

    def set_base_location(self, location):
        self.url = location

    def retrieve(self, job_state):
        headers = {
            'User-agent': urlwatch.__user_agent__,
        }

        proxies = {
            'http': os.getenv('HTTP_PROXY'),
            'https': os.getenv('HTTPS_PROXY'),
        }

        if job_state.etag is not None:
            headers['If-None-Match'] = job_state.etag

        if job_state.timestamp is not None:
            headers['If-Modified-Since'] = email.utils.formatdate(job_state.timestamp)

        if self.ignore_cached or job_state.tries > 0:
            headers['If-None-Match'] = None
            headers['If-Modified-Since'] = email.utils.formatdate(0)
            headers['Cache-Control'] = 'max-age=172800'
            headers['Expires'] = email.utils.formatdate()

        if self.data is not None:
            if self.method is None:
                self.method = "POST"
            if self.json:
                headers['Content-type'] = 'application/json'
            else:
                headers['Content-type'] = 'application/x-www-form-urlencoded'
            logger.info('Sending %s request to %s', self.method, self.url)

        if self.method is None:
            self.method = "GET"

        if self.http_proxy is not None:
            proxies['http'] = self.http_proxy
        if self.https_proxy is not None:
            proxies['https'] = self.https_proxy

        file_scheme = 'file://'
        if self.url.startswith(file_scheme):
            logger.info('Using local filesystem (%s URI scheme)', file_scheme)
            with open(self.url[len(file_scheme):], 'rt') as f:
                return f.read()

        if self.headers:
            self.add_custom_headers(headers)

        if self.timeout is None:
            # default timeout
            timeout = 60
        elif self.timeout == 0:
            # never timeout
            timeout = None
        else:
            timeout = self.timeout

        response = requests.request(url=self.url,
                                    data=None if self.json else self.data,
                                    json=self.data if self.json else None,
                                    headers=headers,
                                    method=self.method,
                                    verify=(not self.ssl_no_verify),
                                    cookies=self.cookies,
                                    proxies=proxies,
                                    timeout=timeout)

        response.raise_for_status()
        if response.status_code == requests.codes.not_modified:
            raise NotModifiedError()

        # Save ETag from response into job_state, which will be saved in cache
        job_state.etag = response.headers.get('ETag')

        if FilterBase.filter_chain_needs_bytes(self.filter):
            return response.content

        # If we can't find the encoding in the headers, requests gets all
        # old-RFC-y and assumes ISO-8859-1 instead of UTF-8. Use the old
        # urlwatch behavior and try UTF-8 decoding first.
        content_type = response.headers.get('Content-type', '')
        content_type_match = self.CHARSET_RE.match(content_type)
        if not content_type_match and not self.encoding:
            try:
                try:
                    try:
                        return response.content.decode('utf-8')
                    except UnicodeDecodeError:
                        return response.content.decode('latin1')
                except UnicodeDecodeError:
                    return response.content.decode('utf-8', 'ignore')
            except LookupError:
                # If this is an invalid encoding, decode as ascii (Debian bug 731931)
                return response.content.decode('ascii', 'ignore')
        if self.encoding:
            response.encoding = self.encoding

        return response.text

    def add_custom_headers(self, headers):
        """
        Adds custom request headers from the job list (URLs) to the pre-filled dictionary `headers`.
        Pre-filled values of conflicting header keys (case-insensitive) are overwritten by custom value.
        """
        headers_to_remove = [x for x in headers if x.lower() in [y.lower() for y in self.headers]]
        for header in headers_to_remove:
            headers.pop(header, None)
        headers.update(self.headers)

    def format_error(self, exception, tb):
        if isinstance(exception, requests.exceptions.RequestException):
            # Instead of a full traceback, just show the HTTP error
            return str(exception)
        return super().format_error(exception, tb)

    def should_ignore_error(self, exception) -> bool:
        if isinstance(exception, requests.exceptions.ConnectionError) and self.ignore_connection_errors:
            return True
        if isinstance(exception, requests.exceptions.Timeout) and self.ignore_timeout_errors:
            return True
        if isinstance(exception, requests.exceptions.TooManyRedirects) and self.ignore_too_many_redirects:
            return True
        if isinstance(exception, requests.exceptions.ChunkedEncodingError) and self.ignore_incomplete_reads:
            return True
        elif isinstance(exception, requests.exceptions.HTTPError):
            status_code = exception.response.status_code
            return should_ignore_http_code(status_code, self.ignore_http_error_codes)
        return False


class BrowserJob(Job):
    """Retrieve an URL, emulating a real web browser"""

    __kind__ = 'browser'

    __required__ = ('navigate',)

    __optional__ = ('wait_until', 'wait_for', 'useragent', 'browser', 'executable_path', 'ignore_http_error_codes')

    def get_location(self):
        return self.user_visible_url or self.navigate

    def set_base_location(self, location):
        self.navigate = location

    def retrieve(self, job_state):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            launch_kwargs = {}
            if self.executable_path:
                launch_kwargs['executable_path'] = self.executable_path
            browser = playwright[self.browser or "chromium"].launch(**launch_kwargs)
            page = browser.new_page(user_agent=self.useragent)

            if self.wait_until in ('networkidle0', 'networkidle2'):
                logger.warning(f'wait_until has deprecated value of {self.wait_until}, see docs')
                # Pyppetteer -> Playwright migration
                self.wait_until = 'networkidle'

            response = page.goto(self.navigate, wait_until=self.wait_until)
            if not response.ok:
                status = http.HTTPStatus(response.status)
                raise BrowserHttpError(f'{status.value} {status.phrase}: {status.description}', status)

            if self.wait_for:
                locator = page.locator(self.wait_for)
                locator.wait_for()

            return page.content()

    def format_error(self, exception, tb):
        if isinstance(exception, BrowserHttpError):
            # A full traceback is not necessary for this type of error.
            return str(exception)
        return super().format_error(exception, tb)

    def should_ignore_error(self, exception) -> bool:
        if isinstance(exception, BrowserHttpError):
            return should_ignore_http_code(exception.status.value, self.ignore_http_error_codes)
        return False
