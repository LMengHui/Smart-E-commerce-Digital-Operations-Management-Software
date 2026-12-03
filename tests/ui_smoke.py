import asyncio
from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 980})
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        response = await page.goto("http://127.0.0.1:8766")
        if response.status != 200:
            raise AssertionError("Application page did not load")
        await page.locator("#login-form button[type=submit]").click()
        await page.wait_for_selector("#page-content .kpi-card")
        desktop_cards = await page.locator("#page-content .kpi-card").count()
        await page.locator('[data-page="products"]').click()
        await page.wait_for_selector(".data-table tbody tr")
        product_rows = await page.locator(".data-table tbody tr").count()
        await page.locator('[data-page="tickets"]').click()
        await page.wait_for_selector(".data-table tbody tr")
        await page.locator('[data-action="ticket-sla"]').click()
        await page.wait_for_selector("#modal .modal-detail")
        await page.locator("#modal .close-modal").first.click()
        await page.locator('[data-page="orders"]').click()
        await page.wait_for_selector(".data-table tbody tr")
        await page.locator('[data-action="fulfillment-batches"]').click()
        await page.wait_for_selector("#modal #new-fulfillment-batch")
        await page.locator("#modal .close-modal").first.click()
        await page.locator('[data-page="inventory"]').click()
        await page.locator('[data-action="inventory-forecast"]').click()
        await page.wait_for_selector("#modal .data-table tbody tr")
        await page.locator("#modal .close-modal").first.click()
        await page.locator('[data-page="products"]').click()
        await page.locator('[data-action="price-change"]').first.click()
        await page.wait_for_selector("#modal-form [name=new_price]")
        await page.locator("#modal .close-modal").first.click()
        await page.locator('[data-page="campaigns"]').click()
        await page.locator('[data-action="campaign-pricing"]').first.click()
        await page.wait_for_selector("#modal .data-table tbody tr")
        await page.set_viewport_size({"width": 390, "height": 844})
        mobile_width = await page.locator("body").evaluate("node => node.scrollWidth")
        if failures:
            raise AssertionError("Browser errors: " + "; ".join(failures))
        if desktop_cards < 4 or product_rows == 0:
            raise AssertionError("Expected dashboard and product content")
        if mobile_width > 390:
            raise AssertionError("Mobile page width overflows the viewport")
        print(
            "UI smoke passed: %d dashboard cards, %d product rows, mobile width %d"
            % (desktop_cards, product_rows, mobile_width)
        )
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
