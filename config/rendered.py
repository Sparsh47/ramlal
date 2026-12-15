"""Optional, anonymous Playwright MCP rendering for public job descriptions."""

import asyncio
import json
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

_SERVER = (
    Path(__file__).resolve().parents[1]
    / ".venv/render/node_modules/.bin/playwright-mcp"
)
_LISTING = re.compile(
    r"https://(?:wellfound\.com/jobs/[0-9]+(?:-[a-zA-Z0-9_-]+)?|www\.linkedin\.com/jobs/view/[0-9]+)/?"
)
_READ_POSTING = """async () => {
    const status = performance.getEntriesByType('navigation')[0]?.responseStatus;
    if (status !== 200) return null;
    for (let attempt = 0; attempt < 8; attempt++) {
        const section = document.querySelector('.show-more-less-html__markup, [itemprop=description]')
            || document.querySelector('main, [role=main]');
        const text = section?.innerText?.trim();
        if (text?.length >= 300) return { url: location.href, text: text.slice(0, 16000) };
        await new Promise(resolve => setTimeout(resolve, 250));
    }
    return null;
}"""


async def _request(process, method, params, request_id=None):
    message = {"jsonrpc": "2.0", "method": method, "params": params}
    if request_id is not None:
        message["id"] = request_id
    process.stdin.write(json.dumps(message).encode() + b"\n")
    await process.stdin.drain()
    if request_id is None:
        return
    # The server can emit tools/list_changed notifications between responses.
    while line := await process.stdout.readline():
        response = json.loads(line)
        if response.get("id") == request_id:
            result = response.get("result")
            if not isinstance(result, dict) or result.get("isError"):
                raise ValueError("MCP request failed")
            return result
    raise EOFError("MCP process closed")


async def _read(process, url):
    await _request(
        process,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "ramlal", "version": "1.0"},
        },
        1,
    )
    await _request(process, "notifications/initialized", {})
    await _request(
        process,
        "tools/call",
        {
            "name": "browser_navigate",
            "arguments": {"url": url},
        },
        2,
    )
    result = await _request(
        process,
        "tools/call",
        {
            "name": "browser_evaluate",
            "arguments": {"function": _READ_POSTING, "format": "json"},
        },
        3,
    )
    # Pinned Playwright MCP returns a JSON value followed by a code transcript.
    body = result["content"][0]["text"].removeprefix("### Result\n")
    posting, _ = json.JSONDecoder().raw_decode(body)
    if not posting or posting["url"].rstrip("/") != url.rstrip("/"):
        return ""
    return posting["text"].strip()


async def _render(url: str, chromium: str, directory: str) -> str:
    # Never inherit saved MCP profiles, extension tokens, or application secrets.
    env = {
        key: value
        for key, value in os.environ.items()
        if key.lower()
        in {
            "path",
            "lang",
            "https_proxy",
            "http_proxy",
            "no_proxy",
            "ssl_cert_file",
            "node_extra_ca_certs",
        }
    }
    env.update(HOME=directory, XDG_CACHE_HOME=directory, XDG_CONFIG_HOME=directory)
    proxy = env.get("HTTPS_PROXY") or env.get("https_proxy")
    if proxy:
        env["PLAYWRIGHT_MCP_PROXY_SERVER"] = proxy
    process = await asyncio.create_subprocess_exec(
        str(_SERVER),
        "--headless",
        "--isolated",
        "--block-service-workers",
        "--no-webmcp",
        "--executable-path",
        chromium,
        "--snapshot-mode",
        "none",
        "--timeout-navigation",
        "8000",
        "--timeout-action",
        "4000",
        "--allowed-origins",
        "https://wellfound.com;https://www.linkedin.com;https://static.licdn.com",
        cwd=directory,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=256 * 1024,
    )
    try:
        return await asyncio.wait_for(_read(process, url), timeout=15)
    finally:
        if process.stdin:
            process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=2)
        except TimeoutError:
            process.kill()
            await process.wait()


def render_listing(url: str) -> str:
    """Render one canonical search result in a worker, falling back on any failure."""
    if (
        os.getenv("PLAYWRIGHT_MCP") != "1"
        or not isinstance(url, str)
        or not _LISTING.fullmatch(url)
    ):
        return ""
    chromium = (
        os.getenv("CHROMIUM_PATH")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )
    if not chromium or not _SERVER.is_file():
        return ""
    try:
        with TemporaryDirectory(prefix="ramlal-render-") as directory:
            return asyncio.run(_render(url, chromium, directory))
    except (
        OSError,
        EOFError,
        ValueError,
        RuntimeError,
        LookupError,
        TypeError,
        AttributeError,
    ):
        return ""
