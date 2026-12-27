# 달빛 보이스 (dalbit-voice)

구형 GPU / 저사양 PC에서도 **GPU 0%, 로컬 모델 설치 0MB**로 작동하는 Windows 초경량 전역 음성 받아쓰기 트레이 유틸리티입니다.  
Google Gemini API의 **`gemini-transcribe-1`** 클라우드 모델을 사용하여 카카오톡, 크롬, 메모장, VS Code, Antigravity 등 **어느 입력창에서나** 단축키 하나로 깔끔하게 문장을 받아쓸 수 있습니다.

---

## 주요 기능

- **초경량 클라우드 STT (`gemini-transcribe-1`)**: 로컬 GPU/VRAM을 전혀 사용하지 않습니다.
- **2가지 녹음 조작 방식**
  - **토글 모드 (기본)**: 단축키를 한 번 눌러 녹음 시작 → 다시 눌러 변환 및 자동 입력
  - **꾹 누르기 (Push-to-Talk)**: 단축키를 누르는 동안 녹음 → 떼면 즉시 변환 및 자동 입력 (`0.3초` 미만 오입력 자동 무시)
  - **`Esc` 키**: 녹음 즉시 취소
- **SMART 문장 정리 모드**: 추임새("어…", "음…") 제거, 문장부호·띄어쓰기 정리 (원문 그대로 적는 `VERBATIM` 모드 전환 가능)
- **전문용어 사전 (`custom_vocabulary`)**: 자주 쓰는 프로젝트명·개발 용어 최대 **1,000개**까지 주입하여 인식 정확도 향상
- **무음 자동 제거·압축**: 앞뒤 무음 제거 및 `1.2초` 초과 긴 침묵을 `0.35초`로 압축, 완전 무음 시 API 호출 자체를 차단해 비용 절감
- **포커스 비침범 플로팅 HUD**: Win32 `WS_EX_NOACTIVATE` 스타일로 활성 입력창의 커서를 뺏지 않음
- **클립보드 안전 복원**: 변환 결과를 `Ctrl+V`로 붙여넣은 뒤 기존 클립보드 내용 자동 복원
- **누적 비용 추적 & 최근 20건 기록**: 설정 창에서 누적 발화 시간과 예상 API 비용(달러/원화) 확인 및 원클릭 재복사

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

## Gemini API 키 설정

1. [Google AI Studio](https://aistudio.google.com/apikey)에서 Gemini API 키를 발급받습니다.
2. 달빛 보이스 실행 시 자동으로 열리는 설정 창(또는 트레이 아이콘 더블클릭 → `설정 열기`)에서 **Gemini API 키**를 입력합니다.
3. **`연결 테스트`** 버튼으로 정상 연결을 확인한 뒤 **`저장 및 적용`**을 누릅니다.
   - 키를 비워두면 시스템 환경변수 `GEMINI_API_KEY` 또는 `GOOGLE_API_KEY`를 자동으로 사용합니다.
   - `config.json`과 `history.json`은 `.gitignore`에 등록되어 Git에 절대 커밋되지 않습니다.

---

## 기본 단축키 & 예상 비용

- **기본 단축키**: `Ctrl + Alt + Space` (설정 창에서 `ctrl+shift+space`, `alt+space`, `f9`, `f8`, `ctrl+m` 또는 직접 입력 가능)
- **녹음 취소**: `Esc`
- **예상 비용** (`gemini-transcribe-1` 유료 티어 기준, 시간당 약 `$0.19` / 환율 1,450원 가정):
  - 하루 10분 사용: 월 약 **\$0.95 (약 1,400원)**
  - 하루 30분 사용: 월 약 **\$2.85 (약 4,100원)**
  - 하루 1시간 사용: 월 약 **\$5.70 (약 8,200원)**

---

## 테스트 실행

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
