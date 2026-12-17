---
name: hiring-timeline
description: 기업 유형별 예상 전형 기간 (대기업 공채, 수시, 스타트업 등)
---

# 예상 전형 기간

서류 접수 마감부터 최종 결과까지 걸리는 주 수다. gatekeeper의 `check_timeline`(코드)과 strategist의 `compute_pace_tool`(코드)이 이 표를 읽는다.

우선순위: 공고의 `process_weeks`(회사 폴더의 공고 파일, 새 공고면 intake가 원문에서 뽑은 값) → 아래 표에서 회사 `type` 행(회사 폴더의 `company.md`, 새 공고면 intake의 company_type) → `(기본값)` 행. gatekeeper와 strategist가 같은 순서를 쓴다.

- 표의 첫 칸은 회사 유형(`company.md`의 `type`), 마지막 칸은 주 수다. 표는 이 파일에 하나만 둔다.
- 값은 가정(범위의 상한 쪽)이다. 구직 마감을 넘길 위험을 낮게 보지 않으려고 넉넉하게 잡았다.

| 유형 | 전형 예 | 주 |
| --- | --- | --- |
| startup | 서류 → 과제·면접 1~2회 | 4 |
| mid | 서류 → 코딩테스트 → 면접 2회 | 5 |
| large | 공채: 서류 → 인적성·코딩테스트 → 면접 2~3회 | 8 |
| public | 서류 → 필기 → 면접, 공고·발표 일정 고정 | 10 |
| unknown | 유형을 모를 때 | 6 |
| (기본값) | 표에 없는 유형 | 6 |
