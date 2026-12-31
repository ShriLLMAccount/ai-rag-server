"""Starts ``airag serve`` (unmodified) after redirecting ONE invented host name to a server on this computer, so that a provider with locality "cloud"
can be tried without any outside contact. Used by harness.py. CLOUD_TO = http://127.0.0.1:PORT"""
import os, sys

import httpx

from airag.providers import openai_compatible as oc

TO = httpx.URL(os.environ["CLOUD_TO"])


class To(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request):
        if request.url.host != "cloud.example.invalid":
            raise httpx.ConnectError("no contact outside", request=request)
        request.url = request.url.copy_with(scheme="http", host=TO.host, port=TO.port)
        return await super().handle_async_request(request)


_init = oc.OpenAICompatibleProvider.__init__


def init(self, cfg, transport=None, **kw):
    _init(self, cfg, transport=To() if cfg.locality == "cloud" else transport, **kw)


oc.OpenAICompatibleProvider.__init__ = init
if __name__ == "__main__":
    from airag.cli import main
    sys.exit(main(sys.argv[1:]))
