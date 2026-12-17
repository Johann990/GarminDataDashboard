"""Interactive CLI to authenticate with Garmin Connect (including MFA/2FA) and cache tokens."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from garminconnect import (  # noqa: E402
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from src.config import load_settings  # noqa: E402
from src.fetch.auth import TOKEN_FILENAME, clear_cached_tokens, get_garmin_client  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="首次登入 Garmin Connect（含 MFA/2FA）並快取 OAuth Token 至本機。",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="清除既有 .garmin_tokens/ 快取後重新執行完整登入流程。",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="顯示詳細除錯日誌。",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    settings = load_settings(project_root=PROJECT_ROOT)

    if args.reset:
        removed = clear_cached_tokens(settings.garmin_token_dir)
        if removed:
            print(f"已清除既有 Token 快取目錄：{settings.garmin_token_dir}")
        else:
            print(f"未發現既有 Token 快取：{settings.garmin_token_dir}")

    try:
        client = get_garmin_client(settings, interactive_fallback=True)
    except (
        GarminConnectAuthenticationError,
        GarminConnectTooManyRequestsError,
        GarminConnectConnectionError,
    ) as exc:
        print(f"登入失敗：{exc}", file=sys.stderr)
        return 1

    display_name = None
    try:
        display_name = client.get_full_name()
    except Exception:
        display_name = getattr(client, "display_name", None)

    token_path = settings.garmin_token_dir / TOKEN_FILENAME
    print(f"登入驗證成功！帳號名稱：{display_name or '(未知)'}")
    print(f"Token 已快取於：{token_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
