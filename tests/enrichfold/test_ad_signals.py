"""Synthetic contracts. No real leads, credentials or automatic paid calls."""

from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from enrichfold import (
    AdyntelProvider,
    Entity,
    KeysSoProvider,
    KonturFocusProvider,
    RusprofileProvider,
    advertiser_inn,
    company_card,
)

INN = "0000000000"


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("ADYNTEL_API_KEY", "ADYNTEL_EMAIL", "KEYSSO_TOKEN", "KONTUR_FOCUS_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    file = tmp_path / "env"
    monkeypatch.setenv("SCRAPEFOLD_ENV_FILE", str(file))
    monkeypatch.setenv("ENRICHFOLD_ENV_FILE", str(tmp_path / "absent"))
    file.write_text(
        "ADYNTEL_API_KEY=synthetic\nADYNTEL_EMAIL=demo@example.org\nKEYSSO_TOKEN=synthetic\nKONTUR_FOCUS_API_KEY=synthetic\n"
    )
    file.chmod(0o600)
    return file


@pytest.mark.parametrize(
    ("platform", "path", "query", "field"),
    [
        ("linkedin", "linkedin", "domain", "ads"),
        ("google", "google", "domain", "ads"),
        ("meta", "facebook", "domain", "results"),
        ("tiktok", "tiktok", "domain", "brand_ads"),
        ("meta", "facebook_ad_search", "keyword", "results"),
        ("linkedin", "linkedin-keyword-search", "keyword", "ads"),
    ],
)
def test_adyntel(
    settings: Path, httpx_mock: HTTPXMock, platform: str, path: str, query: str, field: str
) -> None:
    row = {"title": "Synthetic"}
    value = "example.org" if query == "domain" else "demo"
    httpx_mock.add_response(
        url=f"https://api.adyntel.com/{path}",
        method="POST",
        match_json={
            "api_key": "synthetic",
            "email": "demo@example.org",
            "company_domain" if query == "domain" else "keyword": value,
        },
        json={field: [[row]] if field == "results" else [row]},
    )
    output = AdyntelProvider(platform).research(Entity.company(**{query: value}))
    assert next(iter(output.claims)).value == [row]


async def test_refuse_public_file(
    settings: Path, monkeypatch: pytest.MonkeyPatch, httpx_mock: HTTPXMock
) -> None:
    settings.chmod(0o644)
    with pytest.raises(ValueError, match="KEYSSO_TOKEN"):
        await KeysSoProvider().ads(keyword="test")
    with pytest.raises(ValueError, match="ADYNTEL"):
        await AdyntelProvider("meta").ads(domain="example.org")
    with pytest.raises(ValueError, match="KONTUR"):
        await KonturFocusProvider().lookup(INN)
    assert not httpx_mock.get_requests()


async def test_environment_first(
    settings: Path, monkeypatch: pytest.MonkeyPatch, httpx_mock: HTTPXMock
) -> None:
    monkeypatch.setenv("ADYNTEL_API_KEY", "ambient")
    httpx_mock.add_response(
        match_json={
            "api_key": "ambient",
            "email": "demo@example.org",
            "company_domain": "example.org",
        },
        json={"results": []},
    )
    await AdyntelProvider("meta").ads(domain="example.org")
    settings.unlink()
    monkeypatch.setenv("KEYSSO_TOKEN", "ambient")
    httpx_mock.add_response(match_headers={"X-Keyso-TOKEN": "ambient"}, json={"ads": []})
    await KeysSoProvider().ads(keyword="test")
    monkeypatch.setenv("KONTUR_FOCUS_API_KEY", "ambient")
    httpx_mock.add_response(
        url=f"https://focus-api.kontur.ru/api3/req?inn={INN}&key=ambient", json=[]
    )
    await KonturFocusProvider().lookup(INN)


async def test_keys_reports(settings: Path, httpx_mock: HTTPXMock) -> None:
    provider = KeysSoProvider(base="msk")
    for path, payload in [
        (
            "report/simple/keyword_dashboard?keyword=example&base=msk",
            {"ads": [{"domain": "example.org"}]},
        ),
        ("report/simple/direct/domain?domain=example.org&base=msk", {"data": [{"title": "Test"}]}),
        ("report/simple/domain_dashboard?domain=example.org&base=msk", {"adcost": {"average": 0}}),
        ("report/simple/organic/keywords?domain=example.org&base=msk", {"data": [{"pos": 4}]}),
        ("ai_tracker/1/report", {"data": [{"prompt_id": 42}]}),
    ]:
        httpx_mock.add_response(
            url="https://api.keys.so/" + path,
            match_headers={"X-Keyso-TOKEN": "synthetic"},
            json=payload,
        )
    assert (await provider.ads(keyword="example"))[0]["domain"] == "example.org"
    assert (await provider.ads(domain="example.org"))[0]["title"] == "Test"
    assert (await provider.budget("example.org"))["average"] == 0
    assert (await provider.organic("example.org"))[0]["pos"] == 4
    assert (await provider.ai_report(1))[0]["prompt_id"] == 42


def test_only_advertiser_marking() -> None:
    assert advertiser_inn("erid: 0123456789") is None
    assert advertiser_inn("ИНН 00000000000") is None
    assert advertiser_inn("ИНН 0000000000 ИНН 1111111111") is None
    assert advertiser_inn("ИНН рекламодателя: 000000000000") == "000000000000"


CARD = f"""<span id="clip_inn">{INN}</span><span id="clip_name-long">Later name</span>
<div><span class="company-info__title">Основной вид деятельности</span>
<span class="company-info__text">Test (01.23)</span></div>
<dl><dt class="company-info__title">Среднесписочная численность</dt>
<dd class="company-info__text">20 сотрудников</dd></dl>
<div class="finance-col"><div class="tab-opener">Выручка</div>
<span class="num">0</span><span class="num-text">₽</span></div>"""


async def test_chain(settings: Path, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"data": [{"title": "demo", "legal": "Реклама. ИНН " + INN}]})
    ads = await KeysSoProvider("rsya").ads(keyword="demo", region="Москва", ad_type="Видео")
    assert (
        httpx_mock.get_requests()[0].url.params["filter"]
        == "titleLIKEdemo^region_name=Москва^type=Видео"
    )
    httpx_mock.add_response(
        url="https://egrul.nalog.ru/",
        method="POST",
        match_content=b"query=0000000000",
        json={"t": "demo"},
    )
    httpx_mock.add_response(
        url="https://egrul.nalog.ru/search-result/demo",
        json={"rows": [{"i": "1", "n": "Wrong"}, {"i": INN, "n": "Fixture", "o": "0000000000000"}]},
    )
    httpx_mock.add_response(json={"ul": [{"inn": INN, "url": "/id/1"}]})
    httpx_mock.add_response(url="https://www.rusprofile.ru/id/1", text=CARD)
    httpx_mock.add_response(json=[{"inn": INN, "UL": {"heads": [{"fio": "Test Director"}]}}])
    output = await company_card(ads[0]["advertiser_inn"])
    assert not output.metadata
    fields = {c.field: c for c in output.claims}
    assert {k: c.value for k, c in fields.items()} == dict(
        inn=INN,
        name="Fixture",
        ogrn="0000000000000",
        director="Test Director",
        okved="01.23",
        headcount="20",
        revenue="0 ₽",
    )
    assert "egrul.nalog.ru" in fields["name"].evidence.source_url
    assert "rusprofile.ru/id/1" in fields["headcount"].evidence.source_url
    assert "focus-api.kontur.ru" in fields["director"].evidence.source_url
    assert "synthetic" not in repr(output)
    assert [r.url.host for r in httpx_mock.get_requests()] == [
        "api.keys.so",
        "egrul.nalog.ru",
        "egrul.nalog.ru",
        "www.rusprofile.ru",
        "www.rusprofile.ru",
        "focus-api.kontur.ru",
    ]


def test_masked_or_mismatched() -> None:
    url = "https://www.rusprofile.ru/id/1"
    assert not RusprofileProvider.parse("1111111111", url, CARD)
    fields = RusprofileProvider.parse(INN, url, CARD.replace("20 сотрудников", "░ сотрудников"))
    assert "headcount" not in {c.field for c in fields}


async def test_partial_coverage(settings: Path, httpx_mock: HTTPXMock) -> None:
    settings.write_text("")
    httpx_mock.add_response(status_code=503)
    httpx_mock.add_response(json={"ul": [{"inn": INN, "url": "https://other.invalid"}]})
    result = await company_card(INN)
    assert not result.claims
    assert set(result.metadata) == {"EgrulProvider", "RusprofileProvider"}


@pytest.mark.paid
@pytest.mark.skip(reason="Requires explicit approval and funded accounts")
@pytest.mark.parametrize("provider", [KeysSoProvider(), AdyntelProvider("google")])
async def test_live_ads(provider: KeysSoProvider | AdyntelProvider) -> None:
    assert isinstance(await provider.ads(domain="example.org"), list)


@pytest.mark.paid
@pytest.mark.skip(reason="Requires explicit approval and an authorized lookup INN")
async def test_live_company() -> None:
    from enrichfold.config import setting

    result = await company_card(setting("ENRICHFOLD_TEST_INN"))
    assert any(c.field == "name" for c in result.claims)


async def test_skip_paid_for_complete_requisites(settings: Path, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"t": "lookup"})
    httpx_mock.add_response(json={"rows": [{"i": INN, "n": "Fixture", "o": "0000000000000"}]})
    httpx_mock.add_response(json={"ul": [{"inn": INN, "url": "/id/1"}]})
    httpx_mock.add_response(text=CARD + '<span class="company-info__ceo-name">Director</span>')
    result = await company_card(INN)
    assert not result.metadata
    assert len(httpx_mock.get_requests()) == 4


async def test_kontur_failure_omits_key(
    settings: Path, httpx_mock: HTTPXMock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    httpx_mock.add_response(status_code=401)
    with pytest.raises(ValueError, match="Kontur HTTP 401") as error:
        await KonturFocusProvider().lookup(INN)
    assert "synthetic" not in str(error.value) + caplog.text
