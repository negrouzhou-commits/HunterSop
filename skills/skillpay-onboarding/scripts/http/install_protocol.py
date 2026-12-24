"""URL validation shared by the Python ZIP installer."""
import ipaddress
import re
from urllib import parse


class FulfillmentError(Exception):
    def __init__(self, code: str, stage: str):
        self.code = code
        self.stage = stage
        super().__init__(code)


def checked_url(value: str, *, proxy_only: bool = False) -> str:
    parsed = parse.urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise FulfillmentError("URL_INVALID", "INPUT") from exc
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise FulfillmentError("URL_INVALID", "INPUT")
    host = parsed.hostname
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise FulfillmentError("URL_INVALID", "INPUT")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise FulfillmentError("URL_INVALID", "INPUT")
    if proxy_only and (parsed.hostname != "agentpay.alipay.com" or
                       port not in (None, 443) or parsed.query or
                       not re.fullmatch(r"/ai-pay/proxy/[0-9]+/[A-Za-z0-9_-]+", parsed.path)):
        raise FulfillmentError("RESOURCE_URL_INVALID", "INPUT")
    return value
