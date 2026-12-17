"""Offline unit tests for Phase 2 Garmin Connect incremental fetching pipeline."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest
from garminconnect import (
    Garmin,
    GarminConnectNotFoundError,
    GarminConnectTooManyRequestsError,
)

from src.config import load_settings
from src.fetch.activities import NON_FIT_INDEX_FILENAME, extract_fit_bytes, sync_activities
from src.fetch.daily import DAILY_ENDPOINTS, sync_daily_metrics
from src.fetch.rate_limit import RateLimiter


def _make_zip_with_fit(fit_bytes: bytes, member_name: str = "activity.fit") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, fit_bytes)
    return buf.getvalue()


def _make_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_lines: list[str] | None = None):
    for key in (
        "GARMIN_EMAIL",
        "GARMIN_PASSWORD",
        "GARMIN_TOKEN_DIR",
        "GARMIN_IS_CN",
        "FETCH_START_DATE",
        "REQUEST_DELAY_SECONDS",
    ):
        monkeypatch.delenv(key, raising=False)

    env_file = tmp_path / ".env"
    if env_lines is not None:
        env_file.write_text("\n".join(env_lines) + "\n", encoding="utf-8")
    return load_settings(env_file=env_file, project_root=tmp_path)


class FakeGarminClient:
    """In-memory mock of Garmin API methods for deterministic offline testing."""

    def __init__(self, activities: list[dict], downloads: dict[str, bytes | Exception]):
        self.activities = activities
        self.downloads = downloads
        self.download_calls: list[tuple[str, Garmin.ActivityDownloadFormat]] = []
        self.daily_calls: list[tuple[str, str]] = []
        self.daily_overrides: dict[tuple[str, str], object] = {}

    def get_activities_by_date(self, startdate: str, enddate: str | None = None, activitytype: str | None = None):
        return list(self.activities)

    def download_activity(self, activity_id: str, dl_fmt=Garmin.ActivityDownloadFormat.TCX) -> bytes:
        self.download_calls.append((str(activity_id), dl_fmt))
        item = self.downloads[str(activity_id)]
        if isinstance(item, Exception):
            raise item
        return item

    def _daily_call(self, endpoint_name: str, cdate: str):
        self.daily_calls.append((endpoint_name, cdate))
        override = self.daily_overrides.get((endpoint_name, cdate))
        if isinstance(override, Exception):
            raise override
        if override is not None:
            return override
        return {"endpoint": endpoint_name, "date": cdate}

    def get_stats(self, cdate: str):
        return self._daily_call("stats", cdate)

    def get_hrv_data(self, cdate: str):
        return self._daily_call("hrv", cdate)

    def get_rhr_day(self, cdate: str):
        return self._daily_call("rhr", cdate)

    def get_sleep_data(self, cdate: str):
        return self._daily_call("sleep", cdate)

    def get_training_readiness(self, cdate: str):
        return self._daily_call("training_readiness", cdate)

    def get_training_status(self, cdate: str):
        return self._daily_call("training_status", cdate)

    def get_stress_data(self, cdate: str):
        return self._daily_call("stress", cdate)


def test_load_settings_parses_env_and_hides_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = _make_settings(
        tmp_path,
        monkeypatch,
        [
            "GARMIN_EMAIL=runner@example.com",
            "GARMIN_PASSWORD=super_secret_pw",
            "GARMIN_TOKEN_DIR=custom_tokens",
            "GARMIN_IS_CN=true",
            "FETCH_START_DATE=2025-03-15",
            "REQUEST_DELAY_SECONDS=1.5",
        ],
    )
    assert settings.garmin_email == "runner@example.com"
    assert settings.garmin_password == "super_secret_pw"
    assert "super_secret_pw" not in repr(settings)
    assert settings.garmin_token_dir == tmp_path.resolve() / "custom_tokens"
    assert settings.garmin_is_cn is True
    assert settings.fetch_start_date == date(2025, 3, 15)
    assert settings.request_delay_seconds == 1.5


def test_load_settings_rejects_negative_delay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(ValueError, match="REQUEST_DELAY_SECONDS"):
        _make_settings(tmp_path, monkeypatch, ["REQUEST_DELAY_SECONDS=-0.5"])


def test_extract_fit_bytes_variants():
    valid_fit = b"\x0e\x10\x00\x00\x00\x00\x00\x00.FIT\x00\x00"
    zipped_fit = _make_zip_with_fit(valid_fit, "12345_ACTIVITY.FIT")
    assert extract_fit_bytes(zipped_fit) == valid_fit

    zip_without_fit = _make_zip_with_fit(b"not a fit", "readme.txt")
    assert extract_fit_bytes(zip_without_fit) is None

    assert extract_fit_bytes(valid_fit) == valid_fit
    assert extract_fit_bytes(b"random garbage payload") is None
    assert extract_fit_bytes(b"") is None


def test_sync_activities_incremental_non_fit_force_and_rate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = _make_settings(tmp_path, monkeypatch)
    fit_1 = b"\x0e\x10\x00\x00\x00\x00\x00\x00.FIT\x01\x02"
    activities = [
        {"activityId": 1001, "activityName": "Morning Run"},
        {"activityId": 1002, "activityName": "Manual Yoga", "manualActivity": True},
        {"activityId": 1003, "activityName": "No FIT Activity"},
    ]
    client = FakeGarminClient(
        activities=activities,
        downloads={
            "1001": _make_zip_with_fit(fit_1, "1001.fit"),
            "1003": _make_zip_with_fit(b"empty", "1003.gpx"),
        },
    )
    limiter = RateLimiter(min_interval=0.0, jitter=0.0)

    # First run
    res1 = sync_activities(
        client=client,
        settings=settings,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 7),
        rate_limiter=limiter,
        show_progress=False,
    )
    assert res1.discovered == 3
    assert res1.summaries_saved == 3
    assert res1.fits_downloaded == 1
    assert res1.fits_unavailable == 2
    assert (settings.raw_activities_dir / "1001.json").is_file()
    assert (settings.raw_fit_dir / "1001.fit").read_bytes() == fit_1
    non_fit_index = json.loads((settings.raw_fit_dir / NON_FIT_INDEX_FILENAME).read_text(encoding="utf-8"))
    assert non_fit_index == ["1003"]
    assert len(client.download_calls) == 2  # 1001 and 1003; 1002 skipped as manualActivity

    # Second run (incremental): 0 downloads expected
    client.download_calls.clear()
    res2 = sync_activities(
        client=client,
        settings=settings,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 7),
        rate_limiter=limiter,
        show_progress=False,
    )
    assert res2.summaries_skipped == 3
    assert res2.fits_skipped == 1
    assert res2.fits_unavailable == 2
    assert client.download_calls == []

    # Force re-download
    res3 = sync_activities(
        client=client,
        settings=settings,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 7),
        force=True,
        rate_limiter=limiter,
        show_progress=False,
    )
    assert res3.summaries_saved == 3
    assert res3.fits_downloaded == 1
    assert {aid for aid, _ in client.download_calls} == {"1001", "1003"}

    # Mid-batch 429 preserves already persisted non-fit IDs and files before raising
    settings_rl = _make_settings(tmp_path / "rl_case", monkeypatch)
    client_rl = FakeGarminClient(
        activities=[
            {"activityId": 2001, "activityName": "No FIT First"},
            {"activityId": 2002, "activityName": "Hits Rate Limit"},
        ],
        downloads={
            "2001": b"not-a-fit",
            "2002": GarminConnectTooManyRequestsError("429"),
        },
    )
    with pytest.raises(GarminConnectTooManyRequestsError):
        sync_activities(
            client=client_rl,
            settings=settings_rl,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 2),
            rate_limiter=limiter,
            show_progress=False,
        )
    assert (settings_rl.raw_activities_dir / "2001.json").is_file()
    assert json.loads((settings_rl.raw_fit_dir / NON_FIT_INDEX_FILENAME).read_text(encoding="utf-8")) == ["2001"]


def test_sync_daily_metrics_incremental_404_and_rate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = _make_settings(tmp_path, monkeypatch)
    client = FakeGarminClient(activities=[], downloads={})
    client.daily_overrides[("hrv", "2026-01-02")] = GarminConnectNotFoundError("404")
    limiter = RateLimiter(min_interval=0.0, jitter=0.0)

    # First run: 3 days (2026-01-01 .. 2026-01-03)
    res1 = sync_daily_metrics(
        client=client,
        settings=settings,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 3),
        refresh_recent_days=2,
        rate_limiter=limiter,
        show_progress=False,
        today=date(2026, 1, 3),
    )
    assert res1.total_days == 3
    assert res1.fetched == 3
    assert res1.skipped == 0

    day2_data = json.loads((settings.raw_daily_dir / "2026-01-02.json").read_text(encoding="utf-8"))
    for field_name, _ in DAILY_ENDPOINTS:
        assert field_name in day2_data
    assert day2_data["hrv"] is None
    assert day2_data["errors"] == {}

    # Second run: 2026-01-01 skipped, 2026-01-02 & 2026-01-03 refreshed (refresh_recent_days=2)
    client.daily_calls.clear()
    res2 = sync_daily_metrics(
        client=client,
        settings=settings,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 3),
        refresh_recent_days=2,
        rate_limiter=limiter,
        show_progress=False,
        today=date(2026, 1, 3),
    )
    assert res2.skipped == 1
    assert res2.refreshed == 2
    called_dates = {d for _, d in client.daily_calls}
    assert called_dates == {"2026-01-02", "2026-01-03"}

    # Rate limit mid-day aborts immediately without writing partial day JSON
    client.daily_overrides[("sleep", "2026-01-04")] = GarminConnectTooManyRequestsError("429")
    with pytest.raises(GarminConnectTooManyRequestsError):
        sync_daily_metrics(
            client=client,
            settings=settings,
            start_date=date(2026, 1, 4),
            end_date=date(2026, 1, 4),
            rate_limiter=limiter,
            show_progress=False,
            today=date(2026, 1, 4),
        )
    assert not (settings.raw_daily_dir / "2026-01-04.json").exists()
