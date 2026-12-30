import pytest


@pytest.mark.parametrize("path", ["/number", "/counter", "/admin", "/tv"])
def test_page_route_serves_html(client, path):
    res = client.get(path)
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert '<div id="app">' in res.text


def test_number_page_has_issue_button(client):
    page = client.get("/number")
    assert "/frontend/number/number.js" in page.text

    script = client.get("/frontend/number/number.js")
    assert script.status_code == 200
    assert 'id="issue-btn"' in script.text


def test_counter_page_has_call_next_button(client):
    page = client.get("/counter")
    assert "/frontend/counter/counter.js" in page.text

    script = client.get("/frontend/counter/counter.js")
    assert script.status_code == 200
    assert 'id="call-next-btn"' in script.text
    assert "/api/counter/whoami" in script.text


def test_admin_page_has_ticket_table(client):
    page = client.get("/admin")
    assert "/frontend/admin/admin.js" in page.text

    script = client.get("/frontend/admin/admin.js")
    assert script.status_code == 200
    assert 'id="ticket-table"' in script.text


def test_tv_page_has_counter_tiles(client):
    page = client.get("/tv")
    assert "/frontend/tv/tv.js" in page.text

    script = client.get("/frontend/tv/tv.js")
    assert script.status_code == 200
    assert "renderCounterTiles" in script.text
    assert "counter-tile" in script.text


def test_pin_inputs_have_labels_and_errors_have_live_regions(client):
    pin_pad = client.get("/frontend/shared/pin-pad.js").text
    assert '<label for="pin-input">Enter PIN</label>' in pin_pad
    assert 'aria-describedby="pin-error"' in pin_pad
    assert 'id="pin-error" class="error" role="alert"' in pin_pad

    admin = client.get("/frontend/admin/admin.js").text
    assert '<label for="counter-pin-${i}">Counter ${i + 1} PIN</label>' in admin
    assert 'id="counter-pin-${i}"' in admin
    for message in (
        "ticket-action-message",
        "issue-bulk-message",
        "settings-message",
        "sound-message",
    ):
        assert f'id="{message}" role="status"' in admin


def test_ticket_action_buttons_have_clear_accessible_names(client):
    admin = client.get("/frontend/admin/admin.js").text
    assert 'aria-label="Move ticket #${ticket.number} up"' in admin
    assert 'aria-label="Move ticket #${ticket.number} down"' in admin
    assert 'id="new-day-btn">Start a new day</button>' in admin

    counter = client.get("/frontend/counter/counter.js").text
    assert 'id="call-again-btn" disabled>Call again</button>' in counter
    assert 'id="counter-message" role="status"' in counter


@pytest.mark.parametrize("page", ["/number", "/counter", "/admin", "/tv"])
def test_pages_load_nothing_from_the_internet(client, page):
    html = client.get(page, follow_redirects=True).text
    assert "https://" not in html
    assert "http://" not in html


def test_bundled_fonts_are_served_with_their_licenses(client):
    stylesheet = client.get("/frontend/shared/style.css").text
    assert "url(" in stylesheet
    assert "https://" not in stylesheet
    for name in ("Manrope.woff2", "JetBrainsMono.woff2"):
        assert f'url("/frontend/shared/fonts/{name}")' in stylesheet
        response = client.get(f"/frontend/shared/fonts/{name}")
        assert response.status_code == 200
        assert response.content[:4] == b"wOF2"
    for name in ("Manrope-OFL.txt", "JetBrainsMono-OFL.txt"):
        response = client.get(f"/frontend/shared/fonts/{name}")
        assert "SIL Open Font License" in response.text
