"""Share one bounded GitHub release check across signed-in clients."""
import re
from threading import Lock
from time import monotonic

import httpx

from . import __version__


def stable_version(tag):
    if not isinstance(tag, str) or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag):
        return None
    return tuple(map(int, tag[1:].split('.')))


class ReleaseCheck:
    def __init__(self):
        self.lock = Lock()
        self.expires = 0
        self.available = False

    def status(self):
        with self.lock:
            if monotonic() >= self.expires:
                self.expires = monotonic() + 3600
                try:
                    response = httpx.get(
                        'https://api.github.com/repos/raedmansour/SCRIPT/releases/latest',
                        headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'SCRIPT'},
                        timeout=3, follow_redirects=False, trust_env=False,
                    )
                    response.raise_for_status()
                    release = response.json()
                    latest = stable_version(release['tag_name'])
                    self.available = bool(
                        latest and not release['draft'] and not release['prerelease']
                        and latest > stable_version('v' + __version__)
                    )
                    self.expires = monotonic() + 86400
                except (httpx.HTTPError, ValueError, TypeError, KeyError):
                    pass
            return {'version': __version__, 'update_available': self.available}
