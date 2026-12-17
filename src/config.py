"""Project configuration loader for Garmin Connect Sports Data Analytics."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from src.i18n import normalize_lang

USER_PROFILE_REL_PATH = Path("data") / "user_profile.json"

DEFAULT_FETCH_START_DATE = date(2025, 1, 1)
DEFAULT_REQUEST_DELAY_SECONDS = 2.0
DEFAULT_LTHR_BPM = 160.0
DEFAULT_MAX_HR_BPM = 185.0
DEFAULT_RESTING_HR_BPM = 55.0
DEFAULT_FTP_WATTS = 250.0
DEFAULT_PCT_LTHR_BOUNDARIES: tuple[float, float, float, float, float] = (0.71, 0.86, 0.96, 0.99, 1.02)
_TRUTHY_VALUES = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AthleteConfig:
    """Athlete physiological thresholds (Jack Daniels %LTHR zones + HR/Power anchors)."""

    lthr_bpm: float = DEFAULT_LTHR_BPM
    max_hr_bpm: float = DEFAULT_MAX_HR_BPM
    resting_hr_bpm: float = DEFAULT_RESTING_HR_BPM
    ftp_watts: float = DEFAULT_FTP_WATTS
    hr_zone_pct_lthr: tuple[float, float, float, float, float] = DEFAULT_PCT_LTHR_BOUNDARIES

    def hr_zone_thresholds_bpm(self) -> tuple[int, int, int, int, int]:
        """Return bpm zone boundaries corresponding to (71%, 86%, 96%, 99%, 102%) of LTHR."""
        return tuple(round(self.lthr_bpm * pct) for pct in self.hr_zone_pct_lthr)  # type: ignore[return-value]


def _normalize_priority(raw: str | None) -> str:
    text = (raw or "").strip().upper()
    if text.startswith("A"):
        return "A"
    if text.startswith("C"):
        return "C"
    return "B"


@dataclass(frozen=True)
class RaceEvent:
    """Single scheduled race in the user's multi-race calendar."""

    race_name: str
    race_date: date
    distance_km: float
    elevation_gain_m: float = 0.0
    priority: str = "B"  # "A" 主目標 | "B" 次目標 | "C" 測試賽
    goal_note: str = ""

    def normalized_priority(self) -> str:
        """Return canonical `'A'`, `'B'`, or `'C'`."""
        return _normalize_priority(self.priority)


@dataclass(frozen=True)
class SchedulePreferences:
    """Weekly training availability, preferred slots, temporary conflicts, and day swaps."""

    run_days_per_week: int = 4
    long_run_weekday: int = 5  # 0=Mon .. 6=Sun (default Sat)
    cross_train_weekdays: tuple[int, ...] = (2,)  # default Wed
    unavailable_weekdays: tuple[int, ...] = ()
    busy_dates: tuple[str, ...] = ()  # ISO YYYY-MM-DD dates marked unavailable
    date_swaps: tuple[tuple[str, str], ...] = ()  # pairs of ISO dates to swap


@dataclass(frozen=True)
class RaceGoalConfig:
    """Target race goal, multi-race calendar, and weekly scheduling constraints."""

    race_name: str = "50K 越野跑"
    race_date: date = date(2027, 6, 1)
    race_distance_km: float = 50.0
    race_elevation_gain_m: float = 2500.0
    run_days_per_week: int = 4
    b_race_name: str | None = None
    b_race_date: date | None = None
    b_race_distance_km: float | None = None
    races: tuple[RaceEvent, ...] = ()
    schedule: SchedulePreferences = field(default_factory=SchedulePreferences)

    def all_races(self) -> list[RaceEvent]:
        """Return all configured races sorted chronologically, synthesizing from legacy fields if empty."""
        if self.races:
            return sorted(self.races, key=lambda r: (r.race_date, r.normalized_priority()))
        synthesized = [
            RaceEvent(
                race_name=self.race_name,
                race_date=self.race_date,
                distance_km=float(self.race_distance_km),
                elevation_gain_m=float(self.race_elevation_gain_m),
                priority="A",
                goal_note="",
            )
        ]
        if self.b_race_date is not None:
            synthesized.append(
                RaceEvent(
                    race_name=self.b_race_name or "中繼賽事",
                    race_date=self.b_race_date,
                    distance_km=float(self.b_race_distance_km or 21.1),
                    elevation_gain_m=0.0,
                    priority="B",
                    goal_note="",
                )
            )
        return sorted(synthesized, key=lambda r: (r.race_date, r.normalized_priority()))

    def primary_race(self, as_of: date | None = None) -> RaceEvent:
        """Select the main A-race goal (earliest upcoming A-race if `as_of` is given, else latest A-race)."""
        all_ev = self.all_races()
        a_races = [r for r in all_ev if r.normalized_priority() == "A"]
        candidates = a_races or all_ev
        if as_of is not None:
            upcoming = [r for r in candidates if r.race_date >= as_of]
            if upcoming:
                return upcoming[0]
        return candidates[-1] if a_races else candidates[0]

    def secondary_races(self, as_of: date | None = None) -> list[RaceEvent]:
        """Return all non-primary races sorted by date."""
        primary = self.primary_race(as_of=as_of)
        skipped = False
        result: list[RaceEvent] = []
        for r in self.all_races():
            if not skipped and r == primary:
                skipped = True
                continue
            result.append(r)
        return result

    def next_secondary_race(
        self,
        as_of: date,
        window_before_days: int = 30,
        window_after_days: int = 7,
    ) -> RaceEvent | None:
        """Return the nearest secondary race within `[-window_after_days, +window_before_days]` of `as_of`."""
        in_window: list[tuple[int, int, int, RaceEvent]] = []
        for r in self.secondary_races(as_of=as_of):
            delta = (r.race_date - as_of).days
            if -window_after_days <= delta <= window_before_days:
                # Prefer upcoming races (>=0) over recently finished ones, then nearest date, then B over C
                past_rank = 0 if delta >= 0 else 1
                prio_rank = 0 if r.normalized_priority() == "B" else 1
                in_window.append((past_rank, abs(delta), prio_rank, r))
        if not in_window:
            return None
        in_window.sort(key=lambda item: (item[0], item[1], item[2]))
        return in_window[0][3]


def build_race_goal_from_events(
    races: list[RaceEvent] | tuple[RaceEvent, ...],
    schedule: SchedulePreferences | None = None,
    as_of: date | None = None,
) -> RaceGoalConfig:
    """Build a `RaceGoalConfig` synced across both multi-race fields and legacy A/B fields."""
    sched = schedule or SchedulePreferences()
    normalized = [
        RaceEvent(
            race_name=r.race_name.strip() or "未命名賽事",
            race_date=r.race_date,
            distance_km=max(1.0, float(r.distance_km)),
            elevation_gain_m=max(0.0, float(r.elevation_gain_m)),
            priority=_normalize_priority(r.priority),
            goal_note=str(r.goal_note or "").strip(),
        )
        for r in races
    ]
    if not normalized:
        return RaceGoalConfig(run_days_per_week=sched.run_days_per_week, schedule=sched)

    normalized.sort(key=lambda r: (r.race_date, r.normalized_priority()))
    ref = as_of or date.today()
    tmp = RaceGoalConfig(races=tuple(normalized), schedule=sched, run_days_per_week=sched.run_days_per_week)
    primary = tmp.primary_race(as_of=ref)
    sec_list = tmp.secondary_races(as_of=ref)

    # Pick representative B/C secondary race for legacy fields (prefer upcoming B, then upcoming any, then latest)
    rep_sec: RaceEvent | None = None
    upcoming_sec = [r for r in sec_list if r.race_date >= ref]
    if upcoming_sec:
        upcoming_b = [r for r in upcoming_sec if r.normalized_priority() == "B"]
        rep_sec = upcoming_b[0] if upcoming_b else upcoming_sec[0]
    elif sec_list:
        rep_sec = sec_list[-1]

    return RaceGoalConfig(
        race_name=primary.race_name,
        race_date=primary.race_date,
        race_distance_km=float(primary.distance_km),
        race_elevation_gain_m=float(primary.elevation_gain_m),
        run_days_per_week=max(3, min(6, int(sched.run_days_per_week))),
        b_race_name=rep_sec.race_name if rep_sec else None,
        b_race_date=rep_sec.race_date if rep_sec else None,
        b_race_distance_km=float(rep_sec.distance_km) if rep_sec else None,
        races=tuple(normalized),
        schedule=sched,
    )


@dataclass(frozen=True)
class Settings:
    """Immutable application settings loaded from environment variables."""

    project_root: Path
    raw_activities_dir: Path
    raw_fit_dir: Path
    raw_daily_dir: Path
    processed_dir: Path
    reports_dir: Path
    garmin_email: str | None
    garmin_password: str | None = field(default=None, repr=False)
    garmin_token_dir: Path = Path(".garmin_tokens")
    garmin_is_cn: bool = False
    fetch_start_date: date = DEFAULT_FETCH_START_DATE
    request_delay_seconds: float = DEFAULT_REQUEST_DELAY_SECONDS
    athlete: AthleteConfig = field(default_factory=AthleteConfig)
    race_goal: RaceGoalConfig = field(default_factory=RaceGoalConfig)
    gas_webhook_url: str | None = None
    gas_sync_secret: str | None = field(default=None, repr=False)
    language: str = "zh"

    @property
    def processed_fit_records_dir(self) -> Path:
        """Return directory for per-activity 1Hz FIT Parquet files."""
        return self.processed_dir / "fit_records"


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in _TRUTHY_VALUES


def _parse_date(value: str | None, default: date) -> date:
    if value is None or not value.strip():
        return default
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(
            f"Invalid FETCH_START_DATE '{value}'; expected YYYY-MM-DD."
        ) from exc


def _parse_delay(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    try:
        delay = float(value.strip())
    except ValueError as exc:
        raise ValueError(
            f"Invalid REQUEST_DELAY_SECONDS '{value}'; expected a non-negative float."
        ) from exc
    if delay < 0.0:
        raise ValueError("REQUEST_DELAY_SECONDS must be >= 0.0.")
    return delay


def _clean_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _parse_positive_float(name: str, value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    try:
        parsed = float(value.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid {name} '{value}'; expected a positive float.") from exc
    if parsed <= 0.0:
        raise ValueError(f"{name} must be > 0.0.")
    return parsed


def _parse_run_days(value: str | None, default: int = 4) -> int:
    if value is None or not value.strip():
        return default
    try:
        days = int(value.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid RUN_DAYS_PER_WEEK '{value}'; expected an integer.") from exc
    return max(3, min(6, days))


def _parse_optional_date(value: str | None, default: date | None) -> date | None:
    if value is None or not value.strip():
        return default
    cleaned = value.strip()
    if cleaned.lower() in {"none", "null", "off", "false"}:
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid date '{value}'; expected YYYY-MM-DD or 'none'.") from exc


def load_settings(
    env_file: Path | None = None,
    project_root: Path | None = None,
) -> Settings:
    """Load settings from `.env` and environment variables without overriding existing env vars."""
    root = (project_root or Path(__file__).resolve().parents[1]).resolve()
    target_env = env_file if env_file is not None else (root / ".env")
    if target_env.is_file():
        load_dotenv(dotenv_path=target_env, override=False)

    token_dir_raw = os.getenv("GARMIN_TOKEN_DIR", ".garmin_tokens").strip() or ".garmin_tokens"
    token_dir = Path(token_dir_raw)
    if not token_dir.is_absolute():
        token_dir = root / token_dir

    lthr_bpm = _parse_positive_float("ATHLETE_LTHR_BPM", os.getenv("ATHLETE_LTHR_BPM"), DEFAULT_LTHR_BPM)
    max_hr_bpm = _parse_positive_float("ATHLETE_MAX_HR_BPM", os.getenv("ATHLETE_MAX_HR_BPM"), DEFAULT_MAX_HR_BPM)
    resting_hr_bpm = _parse_positive_float(
        "ATHLETE_RESTING_HR_BPM", os.getenv("ATHLETE_RESTING_HR_BPM"), DEFAULT_RESTING_HR_BPM
    )
    ftp_watts = _parse_positive_float("ATHLETE_FTP_WATTS", os.getenv("ATHLETE_FTP_WATTS"), DEFAULT_FTP_WATTS)
    if resting_hr_bpm >= max_hr_bpm:
        raise ValueError("ATHLETE_RESTING_HR_BPM must be less than ATHLETE_MAX_HR_BPM.")

    race_name = _clean_optional_str(os.getenv("RACE_NAME")) or "50K 越野跑"
    race_date = _parse_date(os.getenv("RACE_DATE"), date(2027, 6, 1))
    race_distance_km = _parse_positive_float("RACE_DISTANCE_KM", os.getenv("RACE_DISTANCE_KM"), 50.0)
    race_elevation_gain_m = _parse_positive_float(
        "RACE_ELEVATION_GAIN_M", os.getenv("RACE_ELEVATION_GAIN_M"), 2500.0
    )
    run_days_per_week = _parse_run_days(os.getenv("RUN_DAYS_PER_WEEK"), default=4)
    b_race_name = _clean_optional_str(os.getenv("B_RACE_NAME"))
    b_race_date = _parse_optional_date(os.getenv("B_RACE_DATE"), None)
    b_race_distance_km = (
        _parse_positive_float("B_RACE_DISTANCE_KM", os.getenv("B_RACE_DISTANCE_KM"), 21.1)
        if b_race_date is not None
        else None
    )

    data_raw_dir = root / "data" / "raw"
    default_lang = normalize_lang(os.getenv("APP_LANGUAGE"))
    athlete, race_goal, active_lang = _apply_user_profile_overlay(
        profile_path=root / USER_PROFILE_REL_PATH,
        athlete=AthleteConfig(
            lthr_bpm=lthr_bpm,
            max_hr_bpm=max_hr_bpm,
            resting_hr_bpm=resting_hr_bpm,
            ftp_watts=ftp_watts,
        ),
        race_goal=RaceGoalConfig(
            race_name=race_name,
            race_date=race_date,
            race_distance_km=race_distance_km,
            race_elevation_gain_m=race_elevation_gain_m,
            run_days_per_week=run_days_per_week,
            b_race_name=b_race_name,
            b_race_date=b_race_date,
            b_race_distance_km=b_race_distance_km,
        ),
        default_language=default_lang,
    )
    return Settings(
        project_root=root,
        raw_activities_dir=data_raw_dir / "activities",
        raw_fit_dir=data_raw_dir / "fit",
        raw_daily_dir=data_raw_dir / "daily",
        processed_dir=root / "data" / "processed",
        reports_dir=root / "reports",
        garmin_email=_clean_optional_str(os.getenv("GARMIN_EMAIL")),
        garmin_password=_clean_optional_str(os.getenv("GARMIN_PASSWORD")),
        garmin_token_dir=token_dir,
        garmin_is_cn=_parse_bool(os.getenv("GARMIN_IS_CN"), default=False),
        fetch_start_date=_parse_date(os.getenv("FETCH_START_DATE"), DEFAULT_FETCH_START_DATE),
        request_delay_seconds=_parse_delay(
            os.getenv("REQUEST_DELAY_SECONDS"), DEFAULT_REQUEST_DELAY_SECONDS
        ),
        athlete=athlete,
        race_goal=race_goal,
        gas_webhook_url=_clean_optional_str(os.getenv("GAS_WEBHOOK_URL")),
        gas_sync_secret=_clean_optional_str(os.getenv("GAS_SYNC_SECRET")),
        language=active_lang,
    )


def _serialize_race_event(event: RaceEvent) -> dict[str, Any]:
    return {
        "race_name": str(event.race_name),
        "race_date": event.race_date.isoformat(),
        "distance_km": float(event.distance_km),
        "elevation_gain_m": float(event.elevation_gain_m),
        "priority": event.normalized_priority(),
        "goal_note": str(event.goal_note or ""),
    }


def save_user_profile(
    project_root: Path,
    athlete: AthleteConfig,
    race_goal: RaceGoalConfig,
    language: str | None = None,
) -> Path:
    """Atomically persist non-secret physiological, multi-race, schedule, and language settings."""
    profile_path = project_root.resolve() / USER_PROFILE_REL_PATH
    profile_path.parent.mkdir(parents=True, exist_ok=True)

    resolved_lang: str | None = normalize_lang(language) if language is not None else None
    if resolved_lang is None and profile_path.is_file():
        try:
            existing = json.loads(profile_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and existing.get("language"):
                resolved_lang = normalize_lang(str(existing["language"]))
        except (OSError, json.JSONDecodeError):
            pass

    sched = race_goal.schedule
    raw_run_days = (
        race_goal.run_days_per_week
        if (race_goal.run_days_per_week != 4 and sched.run_days_per_week == 4)
        else sched.run_days_per_week
    )
    run_days = max(3, min(6, int(raw_run_days)))
    payload: dict[str, Any] = {
        "language": resolved_lang or "zh",
        "athlete": {
            "lthr_bpm": float(athlete.lthr_bpm),
            "max_hr_bpm": float(athlete.max_hr_bpm),
            "resting_hr_bpm": float(athlete.resting_hr_bpm),
            "ftp_watts": float(athlete.ftp_watts),
        },
        "race_goal": {
            "race_name": str(race_goal.race_name),
            "race_date": race_goal.race_date.isoformat(),
            "race_distance_km": float(race_goal.race_distance_km),
            "race_elevation_gain_m": float(race_goal.race_elevation_gain_m),
            "run_days_per_week": run_days,
            "b_race_name": race_goal.b_race_name,
            "b_race_date": race_goal.b_race_date.isoformat() if race_goal.b_race_date else None,
            "b_race_distance_km": (
                float(race_goal.b_race_distance_km) if race_goal.b_race_distance_km is not None else None
            ),
        },
        "races": [_serialize_race_event(r) for r in race_goal.all_races()],
        "schedule": {
            "run_days_per_week": run_days,
            "long_run_weekday": int(sched.long_run_weekday) % 7,
            "cross_train_weekdays": sorted({int(d) % 7 for d in sched.cross_train_weekdays}),
            "unavailable_weekdays": sorted({int(d) % 7 for d in sched.unavailable_weekdays}),
            "busy_dates": sorted({str(d).strip() for d in sched.busy_dates if str(d).strip()}),
            "date_swaps": [[str(a), str(b)] for a, b in sched.date_swaps if a and b and a != b],
        },
    }
    tmp_path = profile_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, profile_path)
    return profile_path


def _parse_schedule_overlay(raw_sched: Any, fallback_run_days: int) -> SchedulePreferences:
    if not isinstance(raw_sched, dict):
        return SchedulePreferences(run_days_per_week=fallback_run_days)
    run_days = (
        max(3, min(6, int(raw_sched["run_days_per_week"])))
        if raw_sched.get("run_days_per_week") is not None
        else fallback_run_days
    )
    long_wd = (
        int(raw_sched["long_run_weekday"]) % 7
        if raw_sched.get("long_run_weekday") is not None
        else 5
    )
    cross_wds = tuple(sorted({int(d) % 7 for d in (raw_sched.get("cross_train_weekdays") or [2])}))
    unavail_wds = tuple(sorted({int(d) % 7 for d in (raw_sched.get("unavailable_weekdays") or [])}))
    busy_dates = tuple(sorted({str(d).strip() for d in (raw_sched.get("busy_dates") or []) if str(d).strip()}))
    swaps_raw = raw_sched.get("date_swaps") or []
    swaps: list[tuple[str, str]] = []
    for item in swaps_raw:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            a, b = str(item[0]).strip(), str(item[1]).strip()
            if a and b and a != b:
                swaps.append((a, b))
    return SchedulePreferences(
        run_days_per_week=run_days,
        long_run_weekday=long_wd,
        cross_train_weekdays=cross_wds,
        unavailable_weekdays=unavail_wds,
        busy_dates=busy_dates,
        date_swaps=tuple(swaps),
    )


def _apply_user_profile_overlay(
    profile_path: Path,
    athlete: AthleteConfig,
    race_goal: RaceGoalConfig,
    default_language: str = "zh",
) -> tuple[AthleteConfig, RaceGoalConfig, str]:
    """Overlay non-secret user profile JSON onto `.env`/default AthleteConfig & RaceGoalConfig."""
    active_lang = normalize_lang(default_language)
    if not profile_path.is_file():
        return athlete, race_goal, active_lang
    try:
        raw = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return athlete, race_goal, active_lang
    if not isinstance(raw, dict):
        return athlete, race_goal, active_lang

    if raw.get("language"):
        active_lang = normalize_lang(str(raw["language"]))

    athlete_ov = raw.get("athlete")
    if isinstance(athlete_ov, dict):
        lthr = float(athlete_ov["lthr_bpm"]) if athlete_ov.get("lthr_bpm") else athlete.lthr_bpm
        max_hr = float(athlete_ov["max_hr_bpm"]) if athlete_ov.get("max_hr_bpm") else athlete.max_hr_bpm
        rhr = (
            float(athlete_ov["resting_hr_bpm"])
            if athlete_ov.get("resting_hr_bpm")
            else athlete.resting_hr_bpm
        )
        ftp = float(athlete_ov["ftp_watts"]) if athlete_ov.get("ftp_watts") else athlete.ftp_watts
        if lthr > 0 and max_hr > rhr > 0 and ftp > 0:
            athlete = AthleteConfig(
                lthr_bpm=lthr,
                max_hr_bpm=max_hr,
                resting_hr_bpm=rhr,
                ftp_watts=ftp,
                hr_zone_pct_lthr=athlete.hr_zone_pct_lthr,
            )

    race_ov = raw.get("race_goal")
    fallback_run_days = race_goal.run_days_per_week
    if isinstance(race_ov, dict) and race_ov.get("run_days_per_week") is not None:
        fallback_run_days = max(3, min(6, int(race_ov["run_days_per_week"])))
    schedule = _parse_schedule_overlay(raw.get("schedule"), fallback_run_days=fallback_run_days)

    races_raw = raw.get("races")
    if isinstance(races_raw, list) and len(races_raw) > 0:
        parsed_events: list[RaceEvent] = []
        for item in races_raw:
            if not isinstance(item, dict):
                continue
            r_name = _clean_optional_str(str(item.get("race_name") or ""))
            r_date_raw = item.get("race_date")
            if not r_name or not isinstance(r_date_raw, str) or not r_date_raw.strip():
                continue
            try:
                r_dt = date.fromisoformat(r_date_raw.strip())
            except ValueError:
                continue
            r_km = float(item.get("distance_km") or 10.0)
            r_elev = max(0.0, float(item.get("elevation_gain_m") or 0.0))
            parsed_events.append(
                RaceEvent(
                    race_name=r_name,
                    race_date=r_dt,
                    distance_km=max(1.0, r_km),
                    elevation_gain_m=r_elev,
                    priority=_normalize_priority(str(item.get("priority") or "B")),
                    goal_note=str(item.get("goal_note") or "").strip(),
                )
            )
        if parsed_events:
            return athlete, build_race_goal_from_events(parsed_events, schedule=schedule), active_lang

    if isinstance(race_ov, dict):
        r_name = _clean_optional_str(str(race_ov["race_name"])) if "race_name" in race_ov and race_ov["race_name"] is not None else None
        r_date = race_goal.race_date
        if isinstance(race_ov.get("race_date"), str) and race_ov["race_date"].strip():
            r_date = date.fromisoformat(race_ov["race_date"].strip())
        r_dist = (
            float(race_ov["race_distance_km"])
            if race_ov.get("race_distance_km") is not None and float(race_ov["race_distance_km"]) > 0
            else race_goal.race_distance_km
        )
        r_elev = (
            max(0.0, float(race_ov["race_elevation_gain_m"]))
            if race_ov.get("race_elevation_gain_m") is not None
            else race_goal.race_elevation_gain_m
        )
        r_days = schedule.run_days_per_week
        b_name = race_goal.b_race_name
        if "b_race_name" in race_ov:
            val = race_ov["b_race_name"]
            b_name = _clean_optional_str(str(val)) if val is not None else None
        b_date = race_goal.b_race_date
        if "b_race_date" in race_ov:
            val = race_ov["b_race_date"]
            b_date = date.fromisoformat(val.strip()) if isinstance(val, str) and val.strip() else None
        b_dist = race_goal.b_race_distance_km
        if "b_race_distance_km" in race_ov:
            val = race_ov["b_race_distance_km"]
            b_dist = float(val) if val is not None and float(val) > 0 else None

        race_goal = RaceGoalConfig(
            race_name=r_name or race_goal.race_name,
            race_date=r_date,
            race_distance_km=r_dist,
            race_elevation_gain_m=r_elev,
            run_days_per_week=r_days,
            b_race_name=b_name,
            b_race_date=b_date,
            b_race_distance_km=b_dist,
            schedule=schedule,
        )

    return athlete, race_goal, active_lang


def ensure_directories(settings: Settings) -> None:
    """Ensure all data and report directories exist."""
    for directory in (
        settings.raw_activities_dir,
        settings.raw_fit_dir,
        settings.raw_daily_dir,
        settings.processed_dir,
        settings.reports_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
