# 판단 결과·판단 로그 형식 (CPA-1·CPA-4)

코드 기준은 `src/rules/schemas.py`(`Decision`, `DecisionLog`, `ApprovalLog`)입니다. 바꾸려면 이 문서와 역할 분담 문서를 같이 고칩니다.

## 1. Decision (에이전트 최종 판단, CPA-1)

| 필드 | 형식 | 뜻 |
| --- | --- | --- |
| `decision` | ACT · DEFER · SILENT | CPA-40 기준표 |
| `rule` | 아래 사유 코드 | **항상 필수**(null 없음). ACT면 FIT·STRATEGY_SHIFT·SCHEDULE_CONFLICT |
| `reason` | 한두 문장 (길이 제한 없음, CPA-97) | **사용자에게 그대로 보이는 사유.** 승인 카드 요약, 침묵 기록 "왜 안 알려줬어?" 칸 |
| `summary` | 문장 | 판단 과정의 상세 설명. 내부·로그·디버깅용 |
| `evidence` | `[{path, excerpt}]` | 근거 파일(workspace 기준)과 그 안의 문장. 비우지 않는다(CPA-42) |
| `draft_paths` | `[경로]` | `drafts/<이벤트 id>/` 아래 초안 |
| `revisit_at` | YYYY-MM-DD 또는 null | DEFER일 때 다시 볼 날 |

사유 코드(`Rule`): DUPLICATE · CLOSED · COOLDOWN · TIMELINE · CAPACITY · ROLE_MISMATCH · INSUFFICIENT_EVIDENCE · USER_REJECTED · NO_CHANGE(SILENT·DEFER용), FIT · STRATEGY_SHIFT · SCHEDULE_CONFLICT(ACT용).

- INSUFFICIENT_EVIDENCE: 정보가 모자라 판단을 미룸(E09 면접 일시 미정 → DEFER)
- USER_REJECTED: 사용자가 이미 거절한 제안이라 다시 하지 않음(E14 → SILENT, `my/rejections.md`)
- NO_CHANGE: 이미 반영된 내용이라 할 일 없음(E12 이미 잡힌 일정 안내 → SILENT)
- SCHEDULE_CONFLICT는 CPA-40 11행(진행 중 일정과 새 면접 제안이 겹쳐 조율 메일을 제안)입니다.

`reason` 예: "이번 주 3/3이라 12/21(월)에 다시 볼게요", "10/20 불합격, 2027-04-20까지 재지원 제한이에요", "서류 합격 메일이에요. 12/18 면접 참석 회신 초안을 준비했어요".

## 2. 판단 로그 `workspace/logs/decisions.jsonl` (CPA-4)

한 줄에 JSON 하나. `kind`로 두 종류를 구분합니다.

**판단 줄** (`DecisionLog`): Decision 필드 전부 + 아래 필드.

| 필드 | 뜻 |
| --- | --- |
| `kind` | `"decision"` |
| `ts` | 기록 시각 ISO 8601 (초 단위) |
| `event` | 이벤트 경로 (`inbox/e07.md`) |
| `thread_id` | 승인 재개에 쓰는 실행 id (백엔드 `logs/pending/`과 같은 값) |
| `trace_id` | LangSmith trace(루트 run) id. 추적이 꺼져 있으면 null |
| `prompt_version` | 이 판단에 쓴 프롬프트 버전(`agent.build.prompt_version()`, 8자리 해시, CPA-44). LangSmith run metadata에도 같은 값. 에이전트를 부르지 않은 `by: gate` 판정은 null |
| `by` | `agent` 또는 `gate`(코드 규칙이 에이전트 호출 전에 끝낸 판정) |
| `needs_human` | 생략하면 false. true면 DEFER지만 `revisit_at`에 자동으로 다시 보지 않고 사람 확인을 기다림. 다시 해도 안 되는 모델 오류(HTTP 413 요청이 너무 큼. 400·401·403·404처럼 전역 원인이 많은 오류는 다음날 다시 봄)로 판단하지 못한 이벤트(CPA-58) |

```json
{"kind": "decision", "ts": "2026-12-16T19:02:11", "event": "inbox/e06.md", "thread_id": "e06-1a2b3c4d", "trace_id": null, "by": "gate", "decision": "DEFER", "rule": "CAPACITY", "reason": "이번 주 3/3이라 12/21(월)에 다시 볼게요", "summary": "calendar/2026-W51.md 이번 주 부하 3건, weekly_capacity 3", "evidence": [{"path": "calendar/2026-W51.md", "excerpt": "이번 주 3건 / weekly_capacity 3"}], "draft_paths": [], "revisit_at": "2026-12-21"}
```

**승인 줄** (`ApprovalLog`): 승인 카드 하나에 한 줄. 거절한 제안을 반복하지 않았는지 평가할 때 씁니다(CPA-42).

| 필드 | 뜻 |
| --- | --- |
| `kind` | `"approval"` |
| `ts`, `event`, `thread_id`, `trace_id`, `prompt_version` | 판단 줄과 같음 |
| `action`, `args` | 실행하려던 도구와 인자(수정했다면 수정한 값) |
| `choice` | approve · edit · reject (사람의 선택) |
| `result` | executed · refused(승인했지만 실행 직전 재검증 실패) · rejected |
| `message` | 거절 사유 또는 재검증 실패 사유 |

```json
{"kind": "approval", "ts": "2026-12-16T19:05:00", "event": "inbox/e07.md", "thread_id": "e07-9f8e7d6c", "trace_id": "6f1c…", "action": "send_reply", "args": {"to": "recruit@core-works.example", "draft_path": "/drafts/e07/reply.md"}, "choice": "reject", "result": "rejected", "message": "회신은 직접 쓸게요"}
```

`DecisionLog`·`ApprovalLog`는 형식 문서 역할의 예약 모델입니다. 지금은 기록할 때 이 모델로 검증하지 않습니다(검증 실패로 흐름이 멈추지 않게, 마감 전 유지).

쓰는 곳: 백엔드 `src/agent/session.py`(CPA-50)와 이벤트 재생(CPA-8). 읽는 곳: 화면 타임라인·침묵 기록(CPA-24), 실행 기록 정리(CPA-26), 평가(CPA-42·53).
