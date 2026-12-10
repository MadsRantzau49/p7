import asyncio
import sys
from statistics import median
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright

CASES = {
    "Porto": (
        [
            (41.16185546825105, -8.658943176269533),
            (41.188472641161425, -8.561439514160158),
            (41.12048695593398, -8.652420043945314),
            (41.14246722711796, -8.561782836914064),
        ],
        "2013-07-01",
        "2013-07-10",
        1055,
    ),
    "Beijing": (
        [(39.897, 116.398), (39.910, 116.415), (39.923, 116.430), (39.940, 116.449)],
        "2008-02-07",
        "2008-02-07",
        1191,
    ),
}


async def _select_area(page, name, corners):
    await page.get_by_role("button", name=f"Select {name} area on map").click()
    prompt = page.get_by_text("Click the opposite corner.", exact=True)
    for corner, prompt_state in zip(corners, ("visible", "hidden"), strict=True):
        await page.evaluate("([lat,lng]) => benchMap.fire('click', {latlng:{lat,lng}})", corner)
        await prompt.wait_for(state=prompt_state)


async def _prepare_page(browser, url, corners, start, end):
    # Each user has an independent browser context and HTTP connections.
    page = await browser.new_page(viewport={"width": 1920, "height": 1080})
    await page.add_init_script("""Object.defineProperty(window, 'L', {configurable:true, set(L) {
        Object.defineProperty(window, 'L', {value:L, configurable:true, writable:true});
        L.Map.addInitHook(function() {window.benchMap = this});
    }})""")
    await page.goto(url)
    await page.wait_for_function("""() =>
        window.benchMap && !document.querySelector('.left-column-controls').inert""")
    await page.evaluate("bounds => benchMap.fitBounds(bounds, {animate:false, padding:[120,120]})", corners)
    await _select_area(page, "starting", corners[:2])
    await _select_area(page, "destination", corners[2:])
    await page.get_by_label("From date", exact=True).fill(start)
    await page.get_by_label("To date", exact=True).fill(end)
    await page.wait_for_function("""() => document.querySelector('.leaflet-tile-loaded') &&
        [...document.querySelectorAll('.leaflet-tile')].every(t => t.complete && t.naturalWidth)""")
    return page


async def _search(page):
    async with page.expect_response(lambda r: "/api/subtrajectories/get?" in r.url, timeout=120_000) as reply:
        # A previous search may still be visible. Wait for its labels to be replaced.
        await page.evaluate("""() => {
            const oldLabel = document.querySelector('.count-label');
            const start = performance.now();
            document.querySelector('.find-button').click();
            window.paint = null;
            function waitForRoutes() {
                const labels = document.querySelectorAll('.count-label').length;
                const routes = document.querySelectorAll('.leaflet-overlay-pane path[fill="none"]').length;
                const busy = document.querySelector('.map-busy');
                if (oldLabel?.isConnected || busy || !labels || routes !== labels) {
                    requestAnimationFrame(waitForRoutes);
                    return;
                }
                requestAnimationFrame(() => {
                    window.paint = [performance.timeOrigin + start, (performance.now() - start) / 1000];
                });
            }
            requestAnimationFrame(waitForRoutes);
        }""")
    response = await reply.value
    if not response.ok:
        raise RuntimeError(f"Search failed: HTTP {response.status}")
    paint = await page.wait_for_function("() => window.paint", timeout=120_000)
    start, seconds = await paint.json_value()
    return start, seconds, response


def _check_query(url, expected):
    params = parse_qs(urlsplit(url).query)
    if params.keys() != expected.keys():
        raise ValueError(f"Unexpected search parameters: {url}")
    for key, value in expected.items():
        actual = params[key][0]
        # Compare coordinates numerically even if the browser formats them differently.
        if isinstance(value, float):
            actual = float(actual)
        if actual != value:
            raise ValueError(f"Unexpected search parameters: {url}")


async def _burst(pages, expected_count, query):
    results = await asyncio.gather(*(_search(page) for page in pages))
    # Verify the full responses after all clocks have stopped.
    for _, _, response in results:
        _check_query(response.url, query)
        routes = await response.json()
        if sum(len(route["members"]) for route in routes) != expected_count:
            raise ValueError(f"Expected {expected_count} traversals")
    starts = [start for start, _, _ in results]
    return [seconds for _, seconds, _ in results], max(starts) - min(starts)


async def _measure_rounds(city, loads, expected_count, query):
    samples = {load: [] for load in loads}
    order = list(loads)
    for round_number in range(1, 6):
        for users, servers in order:
            times, spread_ms = await _burst(loads[users, servers], expected_count, query)
            samples[users, servers].extend(times)
            durations = " ".join(f"{t:.3f}" for t in times)
            print(
                f"{city} users={users} servers={servers} round={round_number} "
                f"start spread={spread_ms:.0f} ms: {durations}",
                flush=True,
            )
        order.append(order.pop(0))  # Start the next round at the next load level.

    for (users, servers), times in samples.items():
        within_limit = sum(t <= 10 for t in times)
        print(
            f"{city} users={users} servers={servers}: median={median(times):.3f}s "
            f"max={max(times):.3f}s within 10s={within_limit}/{len(times)}"
        )


async def _benchmark_city(browser, city, url, second_url):
    corners, start, end, expected_count = CASES[city]
    query: dict[str, str | float] = {"start_date": start, "end_date": end, "epsilon": "100"}
    for prefix, (lat, lon) in zip(("a_", "a_max_", "b_", "b_max_"), corners, strict=True):
        query[prefix + "latitude"] = lat
        query[prefix + "longitude"] = lon

    first = [await _prepare_page(browser, url, corners, start, end) for _ in range(16)]
    await _burst(first[:1], expected_count, query)  # Warm up each API process once.
    loads = {(users, 1): first[:users] for users in (1, 2, 4, 8, 16)}
    second = []
    if second_url:
        second = [await _prepare_page(browser, second_url, corners, start, end) for _ in range(8)]
        await _burst(second[:1], expected_count, query)
        for users in (8, 16):
            half = users // 2
            loads[users, 2] = first[:half] + second[:half]

    await _measure_rounds(city, loads, expected_count, query)
    for page in first + second:
        await page.context.close()


async def run(url="http://localhost:5173", second_url=None):
    """Run the same load levels for each city in one Chromium browser."""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        for city in CASES:
            await _benchmark_city(browser, city, url, second_url)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(run(*sys.argv[1:]))
