# 달빛 보이스 (dalbit-voice)

구형 GPU / 저사양 PC에서도 **GPU 0%, 로컬 모델 설치 0MB**로 작동하는 Windows 초경량 전역 음성 받아쓰기 트레이 유틸리티입니다.  
**Google OAuth 2.0 로그인**으로 Gemini API **`gemini-transcribe-1`** 클라우드 모델을 호출하여 카카오톡, 크롬, 메모장, VS Code, Antigravity 등 **어느 입력창에서나** 단축키 하나로 깔끔하게 문장을 받아쓸 수 있습니다.

---

## 주요 기능

- **Google OAuth 2.0 인증**: API 키를 직접 보관하지 않고, 브라우저 로그인으로 발급된 `token.json`이 만료 시 자동 갱신됩니다. (`client_secret*.json`, `token.json`, `config.json`은 `.gitignore` 등록)
- **초경량 클라우드 STT (`gemini-transcribe-1`)**: 로컬 GPU/VRAM을 전혀 사용하지 않습니다.
- **2가지 녹음 조작 방식**
  - **토글 모드 (기본)**: 단축키를 한 번 눌러 녹음 시작 → 같은 단축키, **`Enter` 키(고정)**, 또는 플로팅 HUD 우측 **`■` 종료 버튼**으로 변환 및 자동 입력
  - **꾹 누르기 (Push-to-Talk)**: 단축키를 누르는 동안 녹음 → 떼면 즉시 변환 및 자동 입력 (`0.3초` 미만 오입력 자동 무시, 녹음 중 `Enter` / `■` 버튼도 사용 가능)
  - **`Enter` 키 (고정, 변경 불가)**: 녹음 중 `Enter`로 즉시 종료·변환 (활성 창으로 `Enter`가 전달되지 않음)
  - **`Esc` 키 (고정, 변경 불가)**: 녹음 즉시 취소
- **SMART 문장 정리 모드**: 추임새("어…", "음…") 제거, 문장부호·띄어쓰기 정리 (`VERBATIM` 모드 전환 가능)
- **전문용어 사전 (`custom_vocabulary`)**: 자주 쓰는 프로젝트명·개발 용어 최대 **1,000개** 주입
- **무음 자동 제거·압축**: 앞뒤 무음 제거 및 `1.2초` 초과 긴 침묵을 `0.35초`로 압축, 완전 무음 시 API 호출 차단
- **포커스 비침범 플로팅 HUD**: Win32 `WS_EX_NOACTIVATE` 스타일로 활성 입력창 커서를 뺏지 않음
- **클립보드 안전 복원**: `Ctrl+V` 자동 입력 후 기존 클립보드 내용 복원
- **누적 비용 추적 & 최근 20건 기록**: 설정 창에서 누적 발화 시간과 예상 API 비용 확인 및 원클릭 재복사

---

## 설치 및 실행 방법

### 1. 이미 세팅된 환경에서 바로 실행
- **무창(트레이 상주) 실행**: `start_dalbit_voice.vbs` 더블클릭
- **콘솔 디버그 실행**: `run.bat` 더블클릭

### 2. 새 PC에서 설치할 때
```powershell
cd dalbit-voice
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

---

## Google OAuth 2.0 설정 & 로그인 (최초 1회)

1. Google Cloud 콘솔에서 **[Generative Language API 활성화](https://console.cloud.google.com/flows/enableapi?apiid=generativelanguage.googleapis.com)**를 진행합니다.
2. **[Google Auth Platform → Audience(대상)](https://console.developers.google.com/auth/audience)**에서 사용자 유형을 **외부(External)**로 설정하고, **테스트 사용자**에 본인 Google 이메일을 추가합니다.
3. **[Google Auth Platform → Clients(클라이언트)](https://console.developers.google.com/auth/clients)**에서 **클라이언트 만들기 → 데스크톱 앱(Desktop app)**으로 생성한 뒤 JSON 파일을 다운로드합니다.
4. 달빛 보이스 실행 시 열리는 설정 창(또는 트레이 아이콘 더블클릭)에서:
   - **`파일 선택...`**으로 다운로드한 `client_secret_*.json` 선택 (프로젝트 ID 자동 감지)
   - **`Google 계정으로 로그인`** 클릭 → 브라우저에서 계정 선택 및 동의 *(‘확인되지 않은 앱’ 경고가 뜨면 `계속` 클릭)*
   - **`연결 테스트`** 버튼으로 정상 연결 확인 후 **`저장 및 적용`** 클릭

---

## 기본 단축키 & 예상 비용

- **기본 단축키**: `Ctrl + Alt + Space` (설정 창에서 `ctrl+shift+space`, `alt+space`, `f9`, `f8`, `ctrl+m` 또는 직접 입력 가능)
- **고정 종료 키 (변경 불가)**: `Enter` 또는 플로팅 HUD의 네모난 **`■`** 종료 버튼
- **고정 취소 키 (변경 불가)**: `Esc`
- **예상 비용** (`gemini-transcribe-1` 유료 티어 기준, 시간당 약 `$0.19` / 환율 1,450원 가정):
  - 하루 10분 사용: 월 약 **\$0.95 (약 1,400원)**
  - 하루 30분 사용: 월 약 **\$2.85 (약 4,100원)**
  - 하루 1시간 사용: 월 약 **\$5.70 (약 8,200원)**

---

## 테스트 실행

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
