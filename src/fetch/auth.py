"""Garmin Connect authentication and local OAuth tokenstore management."""

from __future__ import annotations

import contextlib
import getpass
import logging
from pathlib import Path
from typing import Callable

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from src.config import Settings

logger = logging.getLogger(__name__)

TOKEN_FILENAME = "garmin_tokens.json"
LEGACY_TOKEN_FILENAMES = ("oauth1_token.json", "oauth2_token.json")


def token_file_exists(token_dir: Path) -> bool:
    """Return True if the garminconnect native token file exists inside `token_dir`."""
    return (token_dir / TOKEN_FILENAME).is_file()


def default_mfa_prompt() -> str:
    """Prompt the user interactively for a Garmin MFA/2FA verification code."""
    return input("請輸入 Garmin MFA/2FA 驗證碼: ").strip()


def clear_cached_tokens(token_dir: Path) -> bool:
    """Remove cached token files from `token_dir` and return True if any file was deleted."""
    removed = False
    for filename in (TOKEN_FILENAME, *LEGACY_TOKEN_FILENAMES):
        candidate = token_dir / filename
        if candidate.is_file():
            with contextlib.suppress(OSError):
                candidate.unlink()
                removed = True
    return removed


def get_garmin_client(
    settings: Settings,
    prompt_mfa: Callable[[], str] | None = None,
    interactive_fallback: bool = False,
) -> Garmin:
    """Authenticate and return a ready-to-use `Garmin` client using cached tokens when possible."""
    has_tokens = token_file_exists(settings.garmin_token_dir)
    email = settings.garmin_email
    password = settings.garmin_password

    if not has_tokens and (not email or not password):
        if interactive_fallback:
            if not email:
                email = input("請輸入 Garmin Connect 帳號 (Email): ").strip()
            if not password:
                password = getpass.getpass("請輸入 Garmin Connect 密碼: ")
        if not email or not password:
            raise GarminConnectAuthenticationError(
                "找不到快取 Token，且 .env 尚未設定 GARMIN_EMAIL / GARMIN_PASSWORD。"
                "請先設定 .env 或執行 `python scripts/auth_login.py` 完成首次登入。"
            )

    client = Garmin(
        email=email,
        password=password,
        is_cn=settings.garmin_is_cn,
        prompt_mfa=prompt_mfa or default_mfa_prompt,
    )

    try:
        client.login(tokenstore=str(settings.garmin_token_dir))
    except GarminConnectTooManyRequestsError:
        logger.error("Garmin SSO 登入次數過多 (427/429)，請等待數分鐘後再重試。")
        raise
    except GarminConnectAuthenticationError:
        logger.error(
            "Garmin 驗證失敗：請確認帳號密碼或 MFA 驗證碼，或執行 `python scripts/auth_login.py --reset` 重置快取 Token。"
        )
        raise
    except GarminConnectConnectionError:
        logger.error("無法連線至 Garmin Connect，請檢查網路狀態或稍後再試。")
        raise

    return client
