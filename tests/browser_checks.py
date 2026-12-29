"""Optional Playwright smoke check against the running Compose stack."""

from playwright.sync_api import expect, sync_playwright


def check(page):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("http://127.0.0.1:8000/")
    expect(page.locator("#metrics article")).to_have_count(4)
    expect(page.locator("#riskTitle")).to_contain_text("33")
    page.locator(".bar").first.click()
    expect(page.locator("#riskTitle")).to_contain_text("20")
    page.locator("summary").first.click()
    expect(page.locator("details[open]")).to_have_count(1)
    page.locator('nav a[href="#risks"]').click()
    expect(page.locator("h1")).to_have_text("Delivery risks")
    page.locator("#search").fill("ENG-356")
    expect(page.locator("summary")).to_have_count(1)
    page.locator('a[href="#workload"]').click()
    expect(page.locator("tbody tr")).to_have_count(10)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.locator('a[href="#reviews"]').click()
    expect(page.locator("h1")).to_have_text("Approval center")
    move = page.request.get("http://127.0.0.1:8000/demo/balance").json()["moves"][0]
    events = []

    def mock_review(route):
        if route.request.method == "POST":
            assert route.request.post_data_json["decision"] == "approved"
            events.append(dict(move, **route.request.post_data_json, actor="Test", decided_at="Today"))
            route.fulfill(status=201, json=events[0])
        else:
            route.fulfill(json={"pending": [] if events else [move], "history": events})

    page.route("**/demo/runs/**/reviews**", mock_review)
    page.locator("#run").fill("00000000-0000-4000-8000-000000000001")
    page.locator("#token").fill("test-only")
    page.get_by_text("Open inbox").click()
    page.locator("#inbox button").click()
    page.locator("#reason").fill("<b>Capacity checked</b>")
    page.get_by_text("Approve", exact=True).click()
    expect(page.locator("#inbox")).to_contain_text("<b>Capacity checked</b>")
    page.locator("#clear").click()
    expect(page.locator("#inbox")).to_be_empty()
    assert not errors, errors


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        for width in (1366, 390):
            check(browser.new_page(viewport={"width": width, "height": 900}))
            print(f"Passed at {width}px")
        browser.close()
