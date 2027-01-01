# dugout-infra

더그아웃(dugout27.cloud)을 상시 서버 없이 다시 띄우는 폴더다. 2026 시즌 데이터는 더 바뀌지 않으므로 화면 데이터는 정적 JSON으로 내보내고, 계산이 필요한 AI 기능만 Lambda로 처리한다.

- 화면과 기록 JSON: 비공개 S3 버킷, CloudFront로만 공개
- `/api/*`: CloudFront, API Gateway, Lambda(Python) 순서로 전달. 챗봇, 팀 추천, AI 리포트, 뉴스, 방문자 수
- 데이터: 챗봇이 조회하는 SQLite 파일은 Lambda에 넣고, 저장된 리포트와 호출 한도와 방문자 수는 DynamoDB에 둔다
- AI: Bedrock Nova 2 Lite. Haiku 5.5는 이 계정에서 열려 있지 않아, 열리면 `model_id` 변수로 바꾼다
- AI 리포트: 수치와 비교 결과는 코드가 쓰고, AI는 짧은 종합 평만 쓴다. 종합 평에서 계산 결과와 어긋나는 문장은 저장하기 전에 뺀다. FA 리포트는 점수 비교뿐이라 AI를 부르지 않는다
- 비용 보호: 기능별 하루 호출 한도, IP별 요청 제한, 월 5달러 예산 알림

| 폴더 | 내용 |
| --- | --- |
| `bootstrap/` | 테라폼 상태 버킷. 처음 한 번만 적용 |
| `service/` | 서비스 전체 테라폼 |
| `lambda/` | API 코드, 프롬프트, 테스트 |
| `export/` | 덤프를 SQLite와 화면용 JSON으로 바꾸는 스크립트 |
| `deploy.ps1` | 프론트 빌드와 S3 업로드 |

## 방문 경로 보기

`terraform -chdir=service output -raw visits_url`로 나오는 링크를 열면 최근 30일 방문자 수와 들어온 경로가 나온다. 하루는 한국 시간 0시에 바뀌고, 같은 IP는 하루 한 번만 그날 처음 들어온 경로로 센다. IP와 이전 사이트의 전체 주소는 저장하지 않는다.

봇은 두 단계로 거른다. User-Agent에 봇이라고 밝힌 요청은 세지 않고, 화면을 5초 보거나 스크롤, 클릭, 키 입력을 했을 때만 센다. 사람처럼 움직이는 봇까지 모두 거르지는 못한다.

PDF나 메신저처럼 이전 사이트를 알려 주지 않는 곳은 "직접 접속"으로 잡힌다. 구분하려면 링크 끝에 `?from=portfolio`, `?from=resume`, `?from=velog`처럼 붙인다. 쓸 수 있는 이름은 `lambda/app/sources.py`의 `TAGS`에 있다.

## 데이터 만들기

덤프에는 회원 이메일과 비밀번호 해시가 있다. 덤프와 `export/source/`는 커밋하지 않는다. `build_db.py`는 정해 둔 기록 테이블만 읽는다.

```powershell
python export/build_db.py <덤프.sql> export/source lambda/data/dugout.db
python export/finalize_screens.py <원본 JSON 폴더> lambda/data/dugout.db <출력 폴더>
```

원본 JSON은 기존 Spring 서버를 로컬에 띄우고 `export/export_screens.py`로 받은 것이다. 가을야구 결과는 `export/postseason_2026.json`에 출처와 함께 적혀 있다.

## 테스트

```powershell
pip install -r lambda/tests/requirements.txt
python -m pytest lambda/tests
```

Bedrock은 가짜 응답으로 대신한다.

## 배포

```powershell
terraform -chdir=bootstrap init
terraform -chdir=bootstrap apply
"bucket = `"$(terraform -chdir=bootstrap output -raw state_bucket)`"" | Out-File service/backend.hcl -Encoding ascii
"alert_email = `"알림 받을 메일`"" | Out-File service/terraform.tfvars -Encoding ascii
terraform -chdir=service init -backend-config="backend.hcl"
terraform -chdir=service plan -out service.tfplan
terraform -chdir=service apply service.tfplan
.\deploy.ps1 -Web <Dugout-web 폴더> -Data <출력 폴더>
```

뉴스 화면에는 네이버 검색 API 키가 필요하다. 콘솔이나 CLI로 SSM 파라미터(`naver_parameter` 출력값)에 `{"id": "...", "secret": "..."}` 형식으로 넣는다. 코드와 테라폼 상태에는 적지 않는다.

도메인은 두 단계로 연결한다. 먼저 `name_servers` 출력값 4개를 카페24에 네임서버로 입력한다. 임시 CloudFront 주소에서 확인이 끝나고 네임서버가 반영되면 `connect_domain = true`로 다시 적용해 dugout27.cloud를 연결한다. 네임서버가 반영되기 전에 적용하면 인증서 확인 단계에서 오래 기다리다 실패한다.
