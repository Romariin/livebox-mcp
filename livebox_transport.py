"""Direct connections to the configured router, without HTTP proxies or redirects."""
from liveboxapi import Credentials, Livebox, LiveboxSession
from requests import Session


class _DirectSession(Session):
    def __init__(self):
        super().__init__()
        self.trust_env = False
        self.max_redirects = 0


def router(url: str, password: str, *, readonly: bool) -> Livebox:
    session = LiveboxSession(Credentials(url=url, password=password), readonly=readonly,
                             session=_DirectSession(), timeout=(3, 8))
    return Livebox(session=session)
