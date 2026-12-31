"""A cap on how much one request may send, so nobody can fill the memory or the disk."""

import re

from starlette.responses import JSONResponse

SMALL = 1024 * 1024
MAX_SONG = 500 * 1024 * 1024
MAX_SHEET = 40 * 1024 * 1024


class TooBig(Exception):
    pass


def allowance(path):
    if path == "/api/songs":
        return MAX_SONG + SMALL
    if re.fullmatch(r"/api/songs/[^/]+/sheet", path):
        return MAX_SHEET + SMALL
    return SMALL


class Limit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        most = allowance(scope["path"])
        total, answered = 0, False
        refusal = JSONResponse({"detail": "That's too big to send."}, 413)

        async def counted():
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > most:
                raise TooBig
            return message

        async def noted(message):
            nonlocal answered
            answered = True
            await send(message)

        said = dict(scope["headers"]).get(b"content-length", b"0")
        if not said.isdigit() or int(said) > most:
            return await refusal(scope, receive, send)
        try:
            await self.app(scope, counted, noted)
        except TooBig:
            if not answered:
                await refusal(scope, receive, send)
