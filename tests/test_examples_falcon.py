"""Smoke tests for the Falcon example. Falcon's ASGIConductor runs the
lifespan cycle (which is where the app connects), so each scenario is an
async block driven by asyncio.run — no external HTTP client involved."""

import asyncio

import pytest

import ikigai

falcon = pytest.importorskip("falcon", reason="examples extras not installed")

from falcon import testing  # noqa: E402

from examples.falcon_app import create_app  # noqa: E402


def scenario(fn):
    """Run one conductor scenario against a fresh app."""

    async def run():
        async with testing.ASGIConductor(create_app()) as conductor:
            await fn(conductor)

    asyncio.run(run())


def test_hello_path_param(examples_peer):
    async def check(conductor):
        result = await conductor.simulate_get("/hello/Ada")
        assert result.status_code == 200
        assert result.text == "Hello, Ada!"
        assert result.headers["x-ikigai-cache"] == "MISS"

    scenario(check)


def test_upper_and_reverse_query_params(examples_peer):
    async def check(conductor):
        assert (await conductor.simulate_get("/upper", params={"text": "abc"})).text == "ABC"
        assert (await conductor.simulate_get("/reverse", params={"text": "abc"})).text == "cba"

    scenario(check)


def test_missing_query_param_is_a_client_error(examples_peer):
    async def check(conductor):
        # required=True on get_param: Falcon 400s before the wire is touched.
        assert (await conductor.simulate_get("/upper")).status_code == 400

    scenario(check)


def test_catalog_lists_the_space(examples_peer):
    async def check(conductor):
        result = await conductor.simulate_get("/catalog")
        patterns = {entry["pattern"] for entry in result.json}
        assert {"urn:py:hello", "urn:py:upper", "urn:py:reverse"} <= patterns

    scenario(check)


def test_unresolved_maps_to_404(partial_peer):
    async def check(conductor):
        result = await conductor.simulate_get("/upper", params={"text": "abc"})
        assert result.status_code == 404
        assert "no endpoint resolved for urn:py:upper" in result.text

    scenario(check)


def test_peer_gone_maps_to_503(dying_peer):
    async def check(conductor):
        result = await conductor.simulate_get("/hello/Ada")
        assert result.status_code == 503
        assert "is the peer running?" in result.text

    scenario(check)


@pytest.mark.parametrize(
    "error,status",
    [
        (ikigai.DeniedError("needs urn:cap:demo"), 403),
        (ikigai.NotFoundError("no such row"), 404),
        (ikigai.ConflictError("square taken"), 409),
        (ikigai.MissingArgumentError("who"), 400),
        (ikigai.InvalidArgumentError("who", "not a name"), 400),
        (ikigai.TimeoutError("5s elapsed"), 504),
        (ikigai.EndpointError("handler fault"), 500),
        (ikigai.UnavailableError("upstream down"), 503),
    ],
    ids=lambda v: type(v).__name__ if isinstance(v, Exception) else str(v),
)
def test_wire_taxonomy_maps_to_http_status(typed_error_peer, error, status):
    # The wire v7 payoff: the peer's typed failure picks the HTTP status.
    typed_error_peer(error)

    async def check(conductor):
        result = await conductor.simulate_get("/hello/Ada")
        assert result.status_code == status
        assert error.message in result.text

    scenario(check)


def test_hello_negotiates_and_validates_head_and_get(examples_peer):
    async def check(conductor):
        refused = await conductor.simulate_get("/hello/Ada", headers={"Accept": "image/png"})
        assert refused.status_code == 406
        assert "text/plain" in refused.text
        result = await conductor.simulate_get("/hello/Ada")
        tag = result.headers["etag"]
        head = await conductor.simulate_head("/hello/Ada")
        assert head.status_code == 200
        assert head.headers["etag"] == tag
        assert head.headers["content-length"] == str(len(result.content))
        assert not head.content
        cached = await conductor.simulate_get("/hello/Ada", headers={"If-None-Match": "W/" + tag})
        assert cached.status_code == 304
        assert not cached.content
        options = await conductor.simulate_options("/hello/Ada")
        assert options.status_code == 204
        assert options.headers["allow"] == "GET, HEAD, OPTIONS"

    scenario(check)


def test_falcon_html_error_escapes_the_wire_message(typed_error_peer):
    error = ikigai.RetryAfterError(1500, "<script>alert(1)</script>")
    typed_error_peer(error)

    async def check(conductor):
        result = await conductor.simulate_get("/hello/Ada", headers={"Accept": "text/html"})
        assert result.status_code == 429
        assert result.headers["retry-after"] == "2"
        assert result.headers["cross-origin-opener-policy"] == "same-origin"
        assert "frame-ancestors 'none'" in result.headers["content-security-policy"]
        assert '<html lang="en">' in result.text
        assert '<meta name="viewport"' in result.text
        assert "<title>429 Too Many Requests</title>" in result.text
        assert "<main><h1>429 Too Many Requests</h1>" in result.text
        assert "retry after 1500 ms: &lt;script&gt;" in result.text
        assert "<script>" not in result.text

    scenario(check)


def test_falcon_merge_patch_preserves_unrelated_values():
    from examples.falcon_http import merge_patch

    before = {"name": "Ada", "prefs": {"old": True, "keep": 1}}
    patch = {"prefs": {"old": None, "items": [1, 2]}}
    assert merge_patch(before, patch) == {"name": "Ada", "prefs": {"keep": 1, "items": [1, 2]}}
    assert before["prefs"]["old"] is True
    assert merge_patch(before, None) is None


def test_falcon_keeps_json_error_fields(partial_peer):
    async def check(conductor):
        result = await conductor.simulate_get(
            "/upper?text=abc", headers={"Accept": "application/json"}
        )
        assert result.status_code == 404
        assert result.json["title"] == "404 Not Found"
        assert "no endpoint resolved for urn:py:upper" in result.json["description"]

    scenario(check)


@pytest.mark.parametrize("accept", [None, "*/*", "", ", ,", "unreadable"])
def test_falcon_default_kernel_error_remains_json(partial_peer, accept):
    async def check(conductor):
        headers = {"Accept": accept} if accept is not None else {}
        result = await conductor.simulate_get("/upper?text=abc", headers=headers)
        assert result.status_code == 404
        assert result.json["title"] == "404 Not Found"

    scenario(check)


def test_falcon_rate_limit_json_description(typed_error_peer):
    typed_error_peer(ikigai.RetryAfterError(1500, "quota reached"))

    async def check(conductor):
        result = await conductor.simulate_get("/hello/Ada", headers={"Accept": "application/json"})
        assert result.json["description"] == "retry after 1500 ms: quota reached"

    scenario(check)
