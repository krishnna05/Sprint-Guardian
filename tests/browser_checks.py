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
    page.locator("summary").click()
    expect(page.locator(".advice small")).to_contain_text("Manual review")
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
            events.append(
                dict(move, **route.request.post_data_json, actor="Test", decided_at="Today")
            )
            route.fulfill(status=201, json=events[0])
        else:
            route.fulfill(json={"pending": [] if events else [move], "history": events})

    page.route("**/demo/runs/**/reviews**", mock_review)

    def save_run(route):
        assert route.request.headers["authorization"] == "Bearer test-only"
        route.fulfill(json={"id": "00000000-0000-4000-8000-000000000001", "status": "completed"})

    page.route("**/demo/runs", save_run)
    page.locator("#token").fill("test-only")
    page.locator("#create").click()
    expect(page.locator("#message")).to_contain_text("Run saved")
    expect(page.locator("#token")).to_have_value("")
    page.get_by_text("Open inbox").click()
    page.locator("#inbox button").click()
    page.locator("#reason").fill("<b>Capacity checked</b>")
    page.get_by_text("Approve", exact=True).click()
    expect(page.locator("#inbox")).to_contain_text("<b>Capacity checked</b>")
    page.locator("#clear").click()
    expect(page.locator("#inbox")).to_be_empty()
    page.locator('nav a[href="#jira"]').click()
    expect(page.locator("#metrics")).to_be_hidden()
    expect(page.locator(".badge")).to_have_text("Synced Jira")
    page.route(
        "**/jira/project?*",
        lambda route: route.fulfill(
            json={
                "project": "TEST",
                "synced_through": "2026-06-10T12:00:00Z",
                "statuses": {"Open": 1},
                "unassigned": 1,
                "matches": 1,
                "issues": [
                    {
                        "issue_key": "TEST-1",
                        "summary": "<i>Example</i>",
                        "assigned": False,
                        "story_points": None,
                        "updated_at": "2026-06-10T12:00:00Z",
                        "status": "Open",
                    }
                ],
            }
        ),
    )
    page.locator("#viewer").fill("test-only")
    page.get_by_text("Open project").click()
    expect(page.locator("#tickets")).to_contain_text("<i>Example</i>")
    page.locator("#statusChart button").click()
    expect(page.locator("#jiraStatus")).to_have_value("Open")
    page.locator("#disconnect").click()
    expect(page.locator("#tickets")).to_be_empty()

    def monitor(route):
        assert route.request.headers["authorization"] == "Bearer test-monitor"
        route.fulfill(
            json={
                "worker_up": True,
                "heartbeat_seconds": 1,
                "due": 0,
                "oldest_seconds": 0,
                "delayed": 0,
                "failed_runs": 0,
                "steps": [],
                "sampled_at": "2026-06-10T12:00:00Z",
            }
        )

    page.route("**/operations/summary", monitor)
    page.get_by_text("Operations ↗").click()
    page.locator("#token").fill("test-monitor")
    page.get_by_text("Connect", exact=True).click()
    expect(page.locator("#metrics article")).to_have_count(4)
    expect(page.locator("#status")).to_contain_text("Updated")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.route("**/operations/summary", lambda route: route.fulfill(status=503))
    page.locator("#reload").click()
    expect(page.locator("#status")).to_contain_text("unavailable")
    expect(page.locator("#metrics")).to_be_empty()
    page.locator("#logout").click()
    expect(page.locator("#token")).to_have_value("")
    assert not errors, errors


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        for width in (1366, 390):
            check(browser.new_page(viewport={"width": width, "height": 900}))
            print(f"Passed at {width}px")
        browser.close()
