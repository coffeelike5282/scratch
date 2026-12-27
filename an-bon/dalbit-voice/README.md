# 달빛 보이스 (dalbit-voice)

구형 GPU / 저사양 PC에서도 **GPU 0%, 로컬 모델 설치 0MB**로 작동하는 Windows 초경량 전역 음성 받아쓰기 트레이 유틸리티입니다.  
Google **`gemini-transcribe-1`** 클라우드 모델을 호출하여 카카오톡, 크롬, 메모장, VS Code, Antigravity 등 **어느 입력창에서나** 단축키 하나로 깔끔하게 문장을 받아쓸 수 있습니다.

---

## 일반 사용자 30초 무료 시작 (기본 권장)

1. 앱을 최초 실행하면 **「30초 무료 시작」 마법사**가 자동으로 열립니다.
2. **`Google AI Studio 무료 키 발급 열기 ↗`**를 눌러 카드 등록 없이 무료 API 키(`AIza...`)를 복사합니다.
3. 앱 창으로 돌아오면 **클립보드의 API 키를 자동 감지**해 원클릭 입력을 도와줍니다.
4. **`연결 테스트 후 바로 시작`**을 누르면 완료! API 키는 **Windows DPAPI**로 현재 PC에만 암호화 저장됩니다.

### 무료 API 등급(Free Tier) 시간 기준 안내

| 사용 패턴 | 계산 기준 (일 300회 기준) | 하루 무료 예상 시간 |
| :--- | :--- | :--- |
| 짧은 채팅·메모 | 1회 평균 15초 × 300회 | **하루 약 1시간 15분** |
| 일반 문서·프롬프트 | 1회 평균 20초 × 300회 | **하루 약 1시간 40분** |
| 긴 녹음·아이디어 메모 | 1회 평균 1분 × 300회 | **하루 최대 5시간** |

- 일일 한도(RPD)는 태평양 자정(**한국시간 오후 4~5시**)에 초기화됩니다. (분당 30회 / 100K TPM)
- 위 수치는 Google 무료 등급 정책 기준 참고치이며 계정·시기에 따라 변동될 수 있습니다. ([실시간 한도 확인](https://aistudio.google.com/rate-limit))
- Google 무료 등급은 품질 개선에 데이터가 활용될 수 있으므로 민감한 기밀·개인정보 입력 시 유료 결제 계정을 권장합니다.

---

## 주요 기능

- **하이브리드 인증 아키텍처**:
  - **무료 Gemini API 키 (`api_key`, 기본)**: 일반 사용자용 30초 온보딩 + DPAPI 암호화 저장 + 일일 사용량 요약
  - **고급: Google OAuth 2.0 (`oauth`)**: 설정 창 접이식 섹션 (기존 `token.json` / `client_secret.json` 환경은 자동 유지!)
  - **유료 달빛 패스 (`paid_pass`)**: 추후 사업자 등록·결제 오픈 대비 기반 완비 (`ENABLE_PAID_PASS_UI = False`로 UI 숨김)
- **초경량 클라우드 STT (`gemini-transcribe-1`)**: 로컬 GPU/VRAM 0% 사용
- **오프라인 및 한도 초과 안전 복구**:
  - `200×44` 반투명 HUD에 잘리지 않는 초간결 에러 표시 (`인터넷 연결 없음`, `오늘 무료 한도 초과`, `API 키 확인 필요`)
  - 네트워크/타임아웃/429 오류 시 **마지막 녹음 1건을 메모리에 임시 보관**하고 트레이 우클릭 메뉴에서 **`🔁 실패한 마지막 녹음 다시 변환`** 제공
- **프라이버시 안전 익명 애널리틱스 (선택)**:
  - PostHog(기본) / GA4(선택) 환경변수 키 설정 시에만 비동기 전송 (미설정 시 완전 No-op)
  - 음성·텍스트·API 키·이메일·경로는 코드 화이트리스트로 전송 원천 차단 + 설정 창 옵트아웃 체크박스 제공
- **2가지 녹음 조작 방식 & 고정 단축키**:
  - 토글 모드(기본) / 꾹 누르기(Push-to-Talk)
  - **고정 종료 키**: `Enter` 또는 플로팅 HUD 우측 **`■`** 버튼 / **고정 취소 키**: `Esc`
- **SMART 문장 정리 / VERBATIM**, **전문용어 사전(최대 1,000개)**, **무음 자동 제거·압축**, **클립보드 안전 복원**

---

## 개발 / 실행 방법

- **무창(트레이 상주) 실행**: `start_dalbit_voice.vbs` 더블클릭
- **콘솔 디버그 실행**: `run.bat` 더블클릭
- **새 PC 개발 환경 설치**:
  ```powershell
  cd dalbit-voice
  python -m venv .venv
  .\.venv\Scripts\pip install -r requirements.txt
  ```

## 포터블 Windows 배포 패키지 빌드

```powershell
# 최초 1회 PyInstaller 포함 실행
.\build_release.ps1 -InstallPyInstaller

# 이후 재빌드
.\build_release.ps1
```
빌드가 완료되면 `dist\DalbitVoice-v1.1.0-win64.zip` 폴더형 포터블 배포본이 생성됩니다.  
배포 `.exe` 실행 시 사용자 설정·기록·로그는 `%APPDATA%\DalbitVoice\`에 자동 저장됩니다.

---

## 고급 사용자: Google OAuth 2.0 직접 연동

기존 OAuth 사용자(`client_secret.json`, `token.json` 보유)는 별도 조작 없이 자동 유지됩니다.  
신규로 OAuth를 쓰려면 설정 창 → `▸ 고급 사용자용: Google OAuth 2.0 인증`을 펼친 뒤 `1분 설정 가이드`를 따라 진행하세요.

---

## 테스트 실행

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
