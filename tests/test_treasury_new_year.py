# -*- coding: utf-8 -*-
"""年初財政部當年度檔案還沒公布(404)時，只在1/1~1/10放行；其他404一律要失敗。不打網路。"""
import time
from datetime import date

import pytest
import requests

import update_dashboard as ud


def _run(monkeypatch, today, missing_year):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return today

    def fake_get(url, **kwargs):
        year = int(url.split("daily-treasury-rates.csv/")[1][:4])
        resp = requests.Response()
        resp.status_code = 404 if year == missing_year else 200
        resp._content = f"Date,2 Yr,10 Yr\n12/31/{year},3.5,4.1\n".encode()
        return resp

    monkeypatch.setattr(ud, "date", FakeDate)
    monkeypatch.setattr(ud, "FETCH_START_DATE", "2025-01-01")
    monkeypatch.setattr(ud.requests, "get", fake_get)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    return ud.fetch_treasury_yield_curve()


def test_current_year_404_skipped_in_early_january(monkeypatch):
    ust10, _ = _run(monkeypatch, date(2027, 1, 2), 2027)
    assert ust10.index.max().year == 2026


@pytest.mark.parametrize("today,missing_year", [
    (date(2027, 1, 11), 2027),  # 過了寬限期
    (date(2027, 1, 2), 2026),   # 不是當年度
])
def test_other_404_still_fails(monkeypatch, today, missing_year):
    with pytest.raises(requests.HTTPError):
        _run(monkeypatch, today, missing_year)
