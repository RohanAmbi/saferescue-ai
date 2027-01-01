"""FAIL-038: the VLM client's errors never carry the server's address (Cloudflare's error pages name the tunnel)."""
import httpx
import pytest

from saferescue import vlm_client
from saferescue.vlm_client import HttpVLMClient, VLMError

HOST = "example-tunnel.trycloudflare.com"   # made up
URL = f"https://{HOST}"
PAGE = (f'<!DOCTYPE html> <html class="no-js" lang="en-US"> <head> <title>Cloudflare Tunnel error | {HOST} | '
        f"Cloudflare</title></head><body>Error 1033 at {URL}/infer</body></html>")


def _error(call) -> VLMError:
    with pytest.raises(VLMError) as info:
        call()
    return info.value


def test_an_error_page_leaves_only_the_status(monkeypatch):
    monkeypatch.setattr(vlm_client.httpx, "post", lambda *a, **k: httpx.Response(530, text=PAGE))
    e = _error(lambda: HttpVLMClient(URL, "key").infer("system", "prompt", "image"))
    assert str(e) == "VLM returned HTTP 530"


def test_a_network_error_keeps_its_kind_but_not_the_address(monkeypatch):
    def fail(*a, **k):
        raise httpx.ConnectError(f"certificate is not valid for '{HOST}' ({URL}/infer)")
    monkeypatch.setattr(vlm_client.httpx, "post", fail)
    e = _error(lambda: HttpVLMClient(URL, "key").infer("system", "prompt", "image"))
    assert str(e).startswith("VLM request failed: ConnectError: ")
    assert "example-tunnel" not in str(e) and "trycloudflare" not in str(e)
    assert e.__cause__ is None and e.__suppress_context__   # the original text is not chained into tracebacks either


def test_the_health_check_leaves_no_address_either(monkeypatch):
    monkeypatch.setattr(vlm_client.httpx, "get", lambda *a, **k: httpx.Response(530, text=PAGE))
    assert str(_error(lambda: HttpVLMClient(URL, "key").health())) == "VLM health check returned HTTP 530"

    def fail(*a, **k):
        raise httpx.ConnectError(f"[Errno 11001] getaddrinfo failed for {HOST}")
    monkeypatch.setattr(vlm_client.httpx, "get", fail)
    e = _error(lambda: HttpVLMClient(URL, "key").health())
    assert "ConnectError" in str(e) and "example-tunnel" not in str(e)


def test_any_configured_host_is_replaced_not_only_cloudflare(monkeypatch):
    def fail(*a, **k):
        raise httpx.ReadTimeout("read timed out talking to my-colab.example.org:8000")
    monkeypatch.setattr(vlm_client.httpx, "post", fail)
    e = _error(lambda: HttpVLMClient("http://my-colab.example.org:8000", "key").infer("s", "p", "i"))
    assert "my-colab" not in str(e) and "<vlm-host>" in str(e)


def test_a_good_answer_is_unchanged(monkeypatch):
    monkeypatch.setattr(vlm_client.httpx, "post",
                        lambda *a, **k: httpx.Response(200, json={"text": "{}", "latency_s": 1.5, "model": "m"}))
    r = HttpVLMClient(URL, "key").infer("system", "prompt", "image")
    assert (r.text, r.latency_s, r.model) == ("{}", 1.5, "m")
