---
source: p01_한도윤_이력서.hwpx
name: 한도윤
target_role: 백엔드 개발자
career_level: 신입
---

# 이력서: 한도윤

## 요약

백엔드 개발 신입 지원자입니다. 모아커머스 백엔드개발팀 인턴(현장실습 학기제)으로 일하며 주문 조회 API 평균 응답을 1.2초에서 0.4초로 줄였고, 정산 배치를 리팩터링했습니다. 개인 프로젝트로 Redis 분산락을 적용한 공연 예매 서비스를 만들었고, 캡스톤디자인에서는 WebSocket 채팅과 Kafka 비동기 알림을 구현해 우수상을 받았습니다.

## 기술 스택

- Java 17
- Spring Boot
- JPA
- MySQL
- Redis
- Docker
- AWS
- EC2
- RDS
- S3
- GitHub Actions

## 경력

### 모아커머스 · 백엔드개발팀 / 인턴 (현장실습 학기제)
기간: 2026.07 ~ 2026.10
- 주문 조회 API 평균 응답 1.2초 → 0.4초 단축 (N+1 쿼리 제거, 복합 인덱스 추가)
- 정산 배치 리팩터링 (Spring Batch Step 분리, 전후 결과 비교 테스트 작성)
- GitHub Actions로 PR 단위 빌드·테스트 자동화 구성

## 프로젝트

### 공연 예매 서비스 (개인 프로젝트)
기간: 2025.07 ~ 2025.08 · 역할: 개인 프로젝트
기술: Java 17, Spring Boot, JPA, MySQL, Redis
- Redis 분산락으로 좌석 중복 예매 방지 (동시 요청 500건 중 중복 0건)
- 자기소개서 기재: DB 비관적 락과 Redis 분산락을 비교한 뒤 Redisson 분산락을 적용했고, 비교 과정을 블로그에 정리함

### 캡스톤디자인: 중고거래 채팅 서비스 (4인 팀)
기간: 2026.03 ~ 2026.06 · 역할: 백엔드 담당
기술: Spring Boot, WebSocket, Kafka, MySQL, Docker
- WebSocket 1:1 채팅 구현, 알림을 Kafka로 비동기 처리 (Kafka 입문)
- 자기소개서 기재: Docker와 GitHub Actions로 팀원 누구나 같은 환경에서 빌드하고 배포할 수 있게 함

### 취준 알림 봇 (개인 프로젝트)
기간: 2026.11 ~ 현재 · 역할: 개인 프로젝트
기술: Python, Slack, GitHub Actions
- 채용 공고를 하루 2회 수집해 조건에 맞으면 Slack 알림
