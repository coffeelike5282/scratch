"""트레이 아이콘 생성 함수를 재사용해 멀티 해상도 Windows .ico 파일을 생성한다."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from src.tray import create_tray_icon


def main() -> int:
    assets_dir = PROJECT_DIR / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    ico_path = assets_dir / "dalbit_voice.ico"

    img = create_tray_icon(state="idle", size=256)
    img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"아이콘 생성 완료: {ico_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
