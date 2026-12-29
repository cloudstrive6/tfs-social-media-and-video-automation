"""A post that may have gone out is never sent again by a rerun.

Each publisher has one request that makes a post public. When it ends without a clear answer (a timeout, a dropped
connection, a server fault, a reply that can't be read), the post may be out although we only saw an error. Those
end as Unclear. A clear refusal stays an ordinary error, and so does everything that fails before that request:
nothing went out, so a rerun is safe."""
from __future__ import annotations

from contextlib import contextmanager

import requests

MAYBE = "MAY BE OUT: "           # how such a post's error starts in the posts table; `tfs retry` refuses these


class Unclear(RuntimeError):
    """The post may have gone out: the owner checks the platform by hand before anything is sent again."""

    def __init__(self, where: str, why: object):
        super().__init__(f"{where} gave no clear answer, so it may have gone out ({why})")


@contextmanager
def last_step(where: str):
    """Put this around the request that makes a post public, and only that one. An error passes through as it is only
    when it says it was refused (`refused` is True on it); every other one is Unclear."""
    try:
        yield
    except Unclear:
        raise
    except Exception as e:                       # noqa: BLE001 - an error nobody thought of is unclear too
        if getattr(e, "refused", False) is True:
            raise
        # a RuntimeError is worded by us; a library's own text can hold a signed link or a token, so only its name
        raise Unclear(where, str(e)[:200] if isinstance(e, RuntimeError) else type(e).__name__) from e


@contextmanager
def no_link_in_errors(what: str):
    """Put this around a request whose address carries a key. A dropped connection's own text shows the whole address,
    and error texts go to Telegram, the state and the public log. The error keeps its type, not its text."""
    try:
        yield
    except requests.RequestException as e:
        text = f"{what}: {type(e).__name__}"
        try:
            clean = type(e)(text)
        except TypeError:                        # some types need more than a text
            clean = requests.RequestException(text)
        raise clean from None
