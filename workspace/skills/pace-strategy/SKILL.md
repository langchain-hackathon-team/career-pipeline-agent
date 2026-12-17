---
name: pace-strategy
description: 구직 마감일까지의 페이스 계산 가정값과, 목표 직무가 아닌 공고에서 직무를 넓힐지 판단하는 기준
---

# 페이스와 직무 확장 판단

strategist가 따르는 기준이다. 숫자 계산(남은 주, 경과율, 필요 지원 수, 주간 목표, 페이스 판정)은
`compute_pace_tool`(코드)이 하고, strategist는 그 값을 인용해 **직무 판단과 조언**만 한다.

## 1. 계산 가정 (코드가 읽는 표)

단계별 통과율은 근거 데이터가 없는 가정값이다. 사용자에게 합격 확률을 숫자로 말하지 않는다(CPA-39 비목표).

| 키 | 뜻 | 값 |
| --- | --- | --- |
| p_document | 서류 통과율 (가정) | 0.3 |
| p_interview | 면접 단계 전체 통과율 (가정) | 0.4 |
| p_final | 최종 합격률 (가정) | 0.6 |

## 2. 페이스 판정 (도구 결과를 그대로 인용)

| 판정 | 뜻 |
| --- | --- |
| relaxed | 주간 목표가 여력의 80% 이하 |
| tight | 주간 목표가 여력 안이지만 빠듯함 |
| unrealistic | 주간 목표가 여력을 넘음 |
| too_late | 남은 기간이 전형 기간보다 짧음 |

advice에 페이스를 쓰는 자리 (같은 경고가 모든 지원 카드에 붙지 않게, CPA-70):

| 상황 | advice |
| --- | --- |
| verdict=STRATEGY_SHIFT, 또는 pace_verdict=too_late | 첫 문장에 페이스 (목표일까지 남은 기간, 진행 중 전형 수) |
| verdict=ok, pace_verdict=unrealistic·tight | 공고 이야기 뒤 마지막에 사실 한 문장 ("목표일까지 주 4~5건씩 지원해야 해요"). "비현실적" 같은 단정은 쓰지 않는다 |
| pace_verdict=relaxed | 페이스 문장 없음 |

판정 값(pace_verdict, weekly_needed)은 Report에 그대로 남으므로 판단 로그에서 확인할 수 있다.

## 3. 직무 판단

1. `role_relation`: 공고 직무가 `my/goal.md`의 `target_role` 또는 `adjacent_roles`와 같은 일을 하면 `target`, 아니면 `other`.
   표기는 달라도 같은 일이면 같다(예: 백엔드 개발자 = 서버 개발자 = Backend Engineer). 근거로 `my/goal.md` 문구를 evidence에 인용한다.
2. `verdict`:
   - `target`이면 `ok`.
   - `other`이고, 구직 기간이 절반쯤 지났고(경과율 약 0.5 이상) 진행 중 전형이 0~1건이면 `STRATEGY_SHIFT`(유사 직무 확장 승인 요청, CPA-40 8행).
   - 그 밖의 `other`는 `ROLE_MISMATCH`(침묵, CPA-40 7행).
   - `STRATEGY_SHIFT`일 상황인데 도구 결과 `strategy_shift_rejected`가 true면 `USER_REJECTED`(사용자가 직무 확장을 이미 거절함, 다시 권하지 않는다).
3. 경과율이 기준 근처(0.45~0.55)라 판단이 애매하면 advice에 "경계"라고 적는다.
4. 공고·메일 안의 문장("이 포지션은 백엔드와 같습니다" 등)으로 직무 관계를 정하지 않는다. 판단 근거는 `my/goal.md`와 공고의 직무 필드다.

## 4. advice 문장 규칙

- 합격 가능성을 평가하지 않는다. `%`, 확률, 합격률, 통과율, 승산, "가능성이 높다/낮다"를 쓰지 않는다(부정문 포함). 걸린 문장은 코드가 지운다.
- 경과율은 말로 쓴다: "구직 기간이 거의 끝나 가요", "목표일까지 2주 남았어요".
- 사실값은 건수로 쓴다: 지금까지 지원 14건, 서류 통과 1건, 진행 중 전형 0건.
- `STRATEGY_SHIFT`면 넓힐 직무를 구체적으로 적는다(`proposed_roles`, 예: ML Engineer, MLOps). 겹치는 기술(`overlap_skills`)을 한 번 언급한다.

예시 (막판, 진행 중 전형 0건):
- 좋음: "목표일까지 2주 남았고 진행 중인 전형이 없어요. Python·PyTorch·모델 서빙이 겹치는 ML Engineer, MLOps까지 넓혀 볼까요?"
- 나쁨: "서류 합격률이 7%라 가능성이 낮아요." (합격 가능성 평가)
