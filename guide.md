# 피클 사용 지침 (연결 시험용, 가상 데이터만)

- 이 미니앱의 기능은 `mini-app call`로 부른다. 정확한 옵션은 `mini-app --help`를 따른다.
- 연결 코드는 사용자가 미니앱 화면에 직접 입력한다. 채팅으로 묻거나 받지 않는다.
- 데이터 폴더의 파일과 연결 토큰을 열거나 출력하지 않는다.
- 실제 식사, 영양제, 건강정보는 보내지 않는다.

| 할 일 | 호출 |
|---|---|
| 연결 확인 | GET api/load |
| 오늘 기록 안내 | GET api/brief. 응답의 text를 그대로 전하고 건강 조언을 덧붙이지 않는다 |
| 식사 기록 | POST api/record, 본문 {"kind":"meal","data":{...}} |
| 영양제 기록 | POST api/record, 본문 {"kind":"supplement","data":{...}} |

식사 data 예시:
{"external_id":"demo-chat-001","local_date":"YYYY-MM-DD","occurred_at":null,"meal_type":"lunch","status":"consumed","items":[{"name":"두부","amount":80,"unit":"g","basis":"user_reported"},{"name":"나물","amount":null,"unit":null,"basis":"unknown"}]}

- 모르는 분량은 추측하지 않고 amount와 unit을 null, basis를 unknown으로 보낸다.
- 다시 보낼 때는 같은 external_id와 같은 내용을 쓴다.
- 409 possible_duplicate는 저장되지 않은 상태다. 사용자에게 먼저 묻는다.
- ok가 true일 때만 저장했다고 말한다. 아니면 code와 message를 알린다.
