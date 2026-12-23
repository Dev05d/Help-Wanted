"""JD readers for sites whose job pages are JavaScript shells, and what happens when no reader gets the JD."""
import socket

import pytest
import requests
import urllib3
from urllib3.util.retry import Retry

from jobagent import http, jd

LONG = "<p>" + "Build and ship features with the team. " * 20 + "</p>"


@pytest.fixture
def fake_json(monkeypatch):
    """Answer http.get_json from a {url-substring: payload} map and record the URLs asked for."""
    asked, replies = [], {}

    def get_json(url, **kw):
        asked.append(url)
        for key, payload in replies.items():
            if key in url:
                return payload
        raise AssertionError(f"unexpected URL {url}")

    def no_page(url, **kw):  # the generic page reader must not be needed
        raise AssertionError(f"generic reader used for {url}")

    monkeypatch.setattr(http, "get_json", get_json)
    monkeypatch.setattr(http, "get_text", no_page)
    return asked, replies


def test_workable_reads_the_public_job_api(fake_json):
    asked, replies = fake_json
    replies["/api/v2/accounts/bask-health-1/jobs/E81C7F7D3B"] = {
        "description": LONG, "requirements": "<ul><li>Currently pursuing a CS degree</li></ul>", "benefits": "",
        "location": {"city": "", "region": None, "country": "United States"}, "workplace": "remote"}
    d = jd.fetch_detail("https://apply.workable.com/bask-health-1/j/E81C7F7D3B/", "other", "Bask")
    assert d is not None and d.via == "workable"
    assert "Currently pursuing a CS degree" in d.text and d.location == "Remote (United States)"
    assert asked == ["https://apply.workable.com/api/v2/accounts/bask-health-1/jobs/E81C7F7D3B"]


def test_bamboohr_reads_the_careers_detail_json(fake_json):
    asked, replies = fake_json
    replies["surepoint.bamboohr.com/careers/109/detail"] = {"result": {"jobOpening": {
        "description": LONG, "locationType": "0",
        "location": {"city": "Manhattan", "state": "Kansas", "addressCountry": "United States"}}}}
    d = jd.fetch_detail("https://surepoint.bamboohr.com/careers/109/", "other", "SurePoint")
    assert d is not None and d.via == "bamboohr" and d.location == "Manhattan, Kansas, United States"
    assert asked == ["https://surepoint.bamboohr.com/careers/109/detail"]


def test_dover_reads_the_application_portal_job(fake_json):
    asked, replies = fake_json
    jid = "a984ef07-3cd6-488b-9c66-ac95b6feb640"
    replies[f"/inbound/application-portal-job/{jid}"] = {
        "user_provided_description": LONG, "visa_support": True,
        "locations": [{"location_type": "REMOTE", "location_option": {"display_name": "United States"}},
                      {"location_type": "IN_OFFICE", "location_option": {"display_name": "Boston, MA"}}]}
    d = jd.fetch_detail(f"https://app.dover.io/apply/job/{jid}/", "other", "Rivet")
    assert d is not None and d.via == "dover"
    assert d.location == "Remote (United States); Boston, MA"
    assert "Visa sponsorship offered: yes" in d.text
    assert asked == [f"https://app.dover.com/api/v1/inbound/application-portal-job/{jid}"]


def test_other_hosts_still_use_the_page_reader(monkeypatch):
    seen = []
    monkeypatch.setattr(http, "get_text", lambda url, **kw: seen.append(url) or "<html></html>")
    assert jd.fetch_detail("https://careers.example.com/jobs/42", "other", "Example") is None
    assert seen == ["https://careers.example.com/jobs/42"]


def test_unread_jd_needs_a_look(monkeypatch):
    from jobagent import screen as sc
    monkeypatch.setattr(sc, "fetch_detail", lambda url, ats, company: None)
    row = {"url": "https://careers-example.icims.com/jobs/1/job", "ats": "icims", "company": "Example"}
    res = sc.screen(row, llm=None, profile={}, term="Summer 2027", jd_max_chars=1000)   # the LLM is never asked
    assert res.stage == "unsure" and res.reason == sc.JD_UNREAD and res.data == {"jd_missing": True}


def test_fit_scoring_leaves_unread_jds_alone():
    import json
    from jobagent import pipeline

    class FakeDB:
        def rows(self, where="1", params=(), **kw):
            return [{"screen_json": json.dumps({"jd_missing": True}), "company": "Example", "title": "SWE Intern"}]
    assert pipeline.score_fit(FakeDB(), llm=None) == 0   # nothing fetched, no LLM built


PUBLIC = "93.184.215.14"


@pytest.fixture
def web(monkeypatch):
    """A resolver and a transport standing in for the network: {host: [addresses]}, {url: (status, headers, body)}."""
    hosts, pages, asked = {}, {}, []

    def getaddrinfo(host, port, **kw):
        return [(2, 1, 6, "", (a, port)) for a in hosts.get(host, [PUBLIC])]

    class Session:
        def get(self, url, **kw):
            assert kw["allow_redirects"] is False
            asked.append(url)
            r = requests.Response()
            r.status_code, headers, body = pages.get(url, (200, {}, "ok"))
            r.headers.update(headers)
            r._content, r.url = body.encode(), url
            return r

    monkeypatch.setattr(http.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(http, "session", lambda: Session())
    return hosts, pages, asked


@pytest.mark.parametrize("url", [
    "http://example.com/job", "ftp://example.com/x", "https://127.0.0.1/", "https://192.168.1.1/admin", "https://127.1/",
    "https://0x7f.0x1/", "https://[::1]/", "https://8.8.8.8/", "https://router/", "https://localhost/",
    "https://nas.local/", "https://a.internal/", "https://printer.home/", "https://tv.lan/", "https://x.localhost/",
    "https://example.com:8080/", "https://user@example.com/", "https://example.com\\@10.0.0.1/",
])
def test_local_and_odd_addresses_are_never_fetched(web, url):
    with pytest.raises(http.Refused):
        http.get(url)
    assert web[2] == []


@pytest.mark.parametrize("address", ["10.0.0.5", "127.0.0.1", "192.168.0.1", "172.16.3.4", "169.254.169.254", "100.64.0.1",
                                     "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fd00::1", "::ffff:192.168.0.1"])
def test_a_name_that_resolves_inward_is_refused(web, address):
    web[0]["jobs.example.com"] = [PUBLIC, address]  # one bad address is enough
    with pytest.raises(http.Refused):
        http.get("https://jobs.example.com/1")
    assert web[2] == []


def test_each_redirect_is_checked(web):
    hosts, pages, asked = web
    pages["https://a.example.com/1"] = (302, {"Location": "/2"}, "")
    pages["https://a.example.com/2"] = (301, {"Location": "https://b.example.com/3"}, "")
    assert http.get_text("https://a.example.com/1", allow_redirects=True) == "ok"
    assert asked == ["https://a.example.com/1", "https://a.example.com/2", "https://b.example.com/3"]
    hosts["b.example.com"] = ["192.168.1.1"]
    asked.clear()
    with pytest.raises(http.Refused):
        http.get("https://a.example.com/1")
    assert asked == ["https://a.example.com/1", "https://a.example.com/2"]


def test_at_most_five_redirects(web):
    web[1]["https://a.example.com/"] = (302, {"Location": "https://a.example.com/"}, "")
    with pytest.raises(http.Refused):
        http.get("https://a.example.com/")
    assert len(web[2]) == 6


def test_public_job_apis_still_work(web):
    url = "https://boards-api.greenhouse.io/v1/boards/acme/jobs/1?questions=true"
    web[1][url] = (200, {}, '{"content": "x"}')
    assert http.get_json(url) == {"content": "x"}


def test_a_name_that_does_not_resolve_is_retried_not_refused(monkeypatch):
    def fail(*a, **kw):
        raise OSError("no such host")
    monkeypatch.setattr(http.socket, "getaddrinfo", fail)
    with pytest.raises(requests.ConnectionError) as e:
        http.get("https://gone.example.com/")
    assert not isinstance(e.value, http.Refused)


def test_a_refused_listing_reads_as_no_description(web):
    assert jd.fetch_detail("https://192.168.1.1/jobs/1", "other", "Example") is None
    assert web[2] == []


@pytest.fixture
def real_client(monkeypatch):
    """The real session and connection classes, with only the resolver and the socket replaced. Returns the answers the
    resolver will give, one per lookup, and the addresses connected to."""
    answers, connected = [], []

    def getaddrinfo(host, port, **kw):
        return [(2, 1, 6, "", (answers.pop(0) if len(answers) > 1 else answers[0], port))]

    def create_connection(address, *a, **kw):
        connected.append(address[0])
        return socket.socket()

    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.com:3128")
    monkeypatch.setattr(http.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(urllib3.util.connection, "create_connection", create_connection)
    session = http.session.__wrapped__()
    session.get_adapter("https://").max_retries = Retry(0, read=False)
    monkeypatch.setattr(http, "session", lambda: session)
    return answers, connected


def test_the_connection_goes_to_the_checked_address_under_the_real_name(real_client, monkeypatch):
    answers, connected = real_client
    answers.append(PUBLIC)
    names = []

    def handshake(*a, **kw):
        names.append(kw["server_hostname"])
        raise OSError("stop before any traffic")

    monkeypatch.setattr(urllib3.connection, "_ssl_wrap_socket_and_match_hostname", handshake)
    with pytest.raises(requests.RequestException):
        http.get("https://jobs.example.com/1")
    assert connected == [PUBLIC] and names == ["jobs.example.com"]  # no proxy, no second lookup by name


def test_a_name_that_changes_after_the_check_is_not_connected_to(real_client):
    answers, connected = real_client
    answers += [PUBLIC, "192.168.1.1"]
    with pytest.raises(requests.ConnectionError, match="non-public"):
        http.get("https://rebind.example.com/1")
    assert connected == []


def test_the_client_says_what_it_is():
    agent = http.session().headers["User-Agent"]
    assert agent == "jobagent/0.1" and "Mozilla" not in agent
