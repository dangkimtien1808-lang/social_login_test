from playwright.sync_api import Error as PlaywrightError


def goto_with_retry(page, url, tag, attempts=3, delay_ms=5000, timeout=60000):
    # Mo trang, neu loi mang (mat DNS, timeout, rot ket noi...) thi thu lai vai lan
    for i in range(1, attempts + 1):
        try:
            return page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except PlaywrightError as e:
            if i == attempts or page.is_closed():
                raise
            reason = str(e).splitlines()[0]
            print(tag, f"Mo {url} loi (lan {i}/{attempts}): {reason}. Thu lai sau {delay_ms // 1000}s...")
            page.wait_for_timeout(delay_ms)
