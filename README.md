# Excel Join (2-file) Web App

두 개의 엑셀 파일을 업로드하고, **공통 컬럼을 선택**해서 지정한 Join 방식(Inner/Left/Right/Full Outer)으로 결합한 뒤 **완료 즉시 자동 다운로드**하는 웹앱입니다.

## 요구사항 반영
- Drag & Drop 다중 업로드(현재는 2개 파일을 사용)
- 업로드된 두 파일의 **공통 컬럼을 체크박스로 선택**
- 선택한 컬럼 기준 Join 수행
- Join 종류 선택: Inner / Left Outer / Right Outer / Full Outer
- 진행률: 브라우저 Progress bar (SSE 기반)
- 다운로드 링크 없이 완료 즉시 자동 다운로드
- 한글 파일명 다운로드 시 깨짐 방지(Content-Disposition RFC 5987)
- 서버 포트: **5130**
- Windows: `c:\python312` 파이썬 사용, `.venv` 생성, 설치+실행을 `run.bat` 하나로 제공

## 실행 (Windows)

1) `c:\python312\python.exe` 가 존재하는지 확인
2) 프로젝트 루트에서 실행:

```bat
run.bat
```

브라우저에서 `http://127.0.0.1:5130` 로 접속하세요.

## 폴더 구조
- `backend/`: FastAPI 서버
- `frontend/`: 정적 프론트엔드 (index + assets)
- `data/`: 업로드/결과 파일 저장 (실행 중 생성)

