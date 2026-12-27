"""Google Gemini Free Tier(gemini-transcribe-1) 일일 한도 추적 및 시간 환산 가이드."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

FREE_TIER_RPD = 300
FREE_TIER_RPM = 30
FREE_TIER_TPM = 100_000
AUDIO_TOKENS_PER_SEC = 25

AISTUDIO_API_KEY_URL = "https://aistudio.google.com/apikey"
AISTUDIO_RATE_LIMIT_URL = "https://aistudio.google.com/rate-limit"

FREE_TIER_TIME_GUIDE_ROWS: list[tuple[str, str, str]] = [
    ("짧은 채팅·메모", "1회 평균 15초 × 300회", "하루 약 1시간 15분"),
    ("일반 문서·프롬프트", "1회 평균 20초 × 300회", "하루 약 1시간 40분"),
    ("긴 녹음·아이디어 메모", "1회 평균 1분 × 300회", "하루 최대 5시간"),
]

FREE_TIER_NOTICE_TEXT = (
    "• 일일 호출 한도(RPD)는 태평양 자정(한국시간 오후 4~5시)에 초기화됩니다.\n"
    "• 위 시간은 Google 무료 등급 기준 참고치이며 계정·시기에 따라 변동될 수 있습니다.\n"
    "• Google 무료 등급은 품질 개선에 데이터가 활용될 수 있으므로 민감한 기밀 입력 시 유료 결제 계정을 권장합니다."
)


def _pacific_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/Los_Angeles")
    except Exception:
        # tzdata가 없는 Windows 배포 환경 안전 폴백 (PST UTC-8)
        return timezone(timedelta(hours=-8))


def get_quota_day_key(now: datetime | None = None) -> str:
    """Google RPD 리셋 기준(태평양 자정) 날짜 키 'YYYY-MM-DD'를 반환한다."""
    tz = _pacific_tz()
    if now is None:
        dt = datetime.now(tz)
    elif now.tzinfo is None:
        dt = now.replace(tzinfo=timezone.utc).astimezone(tz)
    else:
        dt = now.astimezone(tz)
    return dt.strftime("%Y-%m-%d")


def format_minutes_korean(minutes: float) -> str:
    mins_total = max(0, int(round(minutes)))
    hours, rem = divmod(mins_total, 60)
    if hours > 0 and rem > 0:
        return f"{hours}시간 {rem}분"
    if hours > 0:
        return f"{hours}시간"
    return f"{rem}분"


def estimate_remaining_minutes(
    used_requests: int,
    avg_sec_per_request: float = 20.0,
    daily_limit: int = FREE_TIER_RPD,
) -> float:
    """남은 호출 횟수와 평균 발화 길이를 기반으로 예상 남은 무료 시간(분)을 계산한다."""
    remaining_reqs = max(0, int(daily_limit) - max(0, int(used_requests)))
    clamped_avg = max(10.0, min(120.0, float(avg_sec_per_request)))
    return (remaining_reqs * clamped_avg) / 60.0


def format_free_quota_summary(
    used_requests: int,
    used_seconds: float,
    daily_limit: int = FREE_TIER_RPD,
) -> str:
    """설정 창·기록 탭에 표시할 오늘 무료 사용량 한 줄 요약을 생성한다."""
    reqs = max(0, int(used_requests))
    secs = max(0.0, float(used_seconds))
    used_mins = secs / 60.0
    if reqs == 0:
        return f"오늘 무료 사용: 0 / {daily_limit}회 · 하루 약 1시간 15분~5시간 무료"
    if reqs >= daily_limit:
        return f"오늘 무료 사용: {reqs} / {daily_limit}회 ({used_mins:.1f}분) · 한도 도달 (오후 4~5시 초기화)"
    avg_sec = secs / reqs if secs > 0 else 20.0
    rem_mins = estimate_remaining_minutes(reqs, avg_sec_per_request=avg_sec, daily_limit=daily_limit)
    return (
        f"오늘 무료 사용: {reqs} / {daily_limit}회 ({used_mins:.1f}분) "
        f"· 남은 예상 약 {format_minutes_korean(rem_mins)}"
    )
