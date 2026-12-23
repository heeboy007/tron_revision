# blacklist 예측 baseline 설계 (baseline rationale)

RDH-recv-hop 이 전송만 쓰는 모델에 더해 주는 것이 있는지 보는 실험의 설계 기록.
항목마다 상태를 적는다: **확정** = 사용자와 합의됨, **제안** = 아직 합의 전, **미정** = 정할 것이 남음.
"사전 계수"라고 적힌 숫자는 파이프라인 산출물이 아니라 설계용으로 임시로 센 값이다.

## 1. 질문 (확정)

전송만 쓰는 가장 강한 수작업 모델에 RDH-recv-hop 을 더하면, 나중에 Tether 의 blacklist 에 오르는 계정을 더 잘 찾는가.

- 이겨야 하는 것은 둘이다: 전송 baseline, 그리고 위임 일반(placebo).
- blacklist 는 부분 라벨이다. 결과는 "blacklist 에 대한 예측"으로만 읽는다.

## 2. 용어 (확정)

- **blacklist**: USDT 컨트랙트의 AddedBlackList 이벤트. 계정이 blacklist 에 오른 블록 = 그 계정의 첫 AddedBlackList 블록.
- **RDH-recv-hop**: RDH pair 의 recipient 가 그 창의 첫 위임 이후 USDT 를 보낸 payee 가운데,
  in-degree 가 그 창의 payee cap H (e6) 이하인 계정에 붙는 표시.
- **placebo**: 같은 정의를 RDH pair 가 아니라 위임을 받은 모든 recipient 에 적용한 것.
- **blacklist batch**: 같은 블록에서 blacklist 에 처음 오른 계정들.

## 3. 자료 범위 (확정, 2026-12-24 확인)

| 자료 | 범위 | 비고 |
|---|---|---|
| feature (위임, USDT·TRX 전송, stage 2 pair) | 창 310–423 (블록 62.0M–84.8M) | resource_tx 는 85M 직전까지 |
| blacklist `data/store/usdt_blacklist/all.parquet` | 블록 20,972,943–89,072,740 | 마지막 이벤트 2026-12-21 22:45 UTC |

- blacklist 는 TronGrid 이벤트 API 로 수집일까지 받은 것이라 resource_tx 의 끝(85M)과 무관하다.
- 85M 이후에도 이벤트가 끊기지 않는다 (AddedBlackList, 100만 블록당: 85M 317, 86M 608, 87M 426, 88M 472, 89M 은 72,740 블록에 18).
- 86,013,755 블록까지는 Hugging Face 의 `cryptoalert/usdt-blacklist-archive` 와 대조했다 (8,242 대 8,241).
- 라벨에 쓰는 끝은 **89.0M** (창 444 의 끝). 그 뒤 72,740 블록은 쓰지 않는다.
- 금액은 p3, p9 캐시에는 없다. (sender, payee) 별로 건수·금액 합·최댓값·첫/마지막 블록을 담은 캐시 p14 (USDT), p15 (TRX) 를 따로 만든다.

## 4. 단위와 라벨 (확정)

- 단위: 계정. 스냅샷 구간에서 USDT 활동(보냄 또는 받음)이 있고, 구간 끝까지 blacklist 에 오른 적 없는 계정.
- feature: 그 구간의 기록만 쓴다.
- 라벨: 구간이 끝난 뒤 라벨 기간 안에 blacklist 에 처음 오르는가.
- 이미 blacklist 에 오른 계정은 단위에서 빠지고, baseline 의 feature(§6)로만 쓰인다.

## 5. 스냅샷 배치 (확정)

- **라벨 기간 = 21 창.** 마지막 측정 창(423)의 끝 84.8M 에서 89.0M 까지가 21 창이다.
- **스냅샷 길이 = 21 창** (라벨 기간과 같은 길이).
- **간격 = 7 창.** 구간 끝 창은 423 에서 7 씩 내려간 332, 339, …, 423 이다.
- 누수 규칙: 어떤 스냅샷을 예측할 때 학습에 쓰는 스냅샷은 라벨 기간이 그 예측 시점 전에 끝나야 한다 (학습의 끝 창 + 21 ≤ 예측하는 스냅샷의 끝 창).

| 단계 | 학습에 쓰는 구간 끝 창 | 예측하는 구간 끝 창 |
|---|---|---|
| 방식 고르기 | 332, 339, …, 381 (8 개) | 402 (검증) |
| 최종 | 332, 339, …, 402 (11 개) | 423 (평가, 한 번만) |

- 구간 끝 409, 416 은 라벨 기간이 평가의 예측 시점을 넘으므로 쓰지 않는다. 388, 395 는 최종 학습에만 쓴다.
- 한 계정은 활동한 스냅샷마다 한 행이 된다. 양성은 최대 세 스냅샷에서 양성이다.
- 창 310, 311 은 어느 스냅샷에도 들어가지 않는다.
- 원고의 개발 창/확인 창 구분과는 다른 갈래다. RDH·SDH 의 정의는 확인 창에서 바뀌지 않으므로 feature 쪽 누수는 없다.
- feature 는 세 길이로 계산한다 (확정): 마지막 1 창, 마지막 8 창(원고의 history 길이)을 합친 것, 21 창 전체를 합친 것.

사전 계수 (간격 21 로 셌을 때의 값, 규모 참고용):

| feature 창 | 라벨 블록 | 양성 | blacklist batch | RDH-recv-hop 이 켜진 양성 |
|---|---|---|---|---|
| 319–339 | 68.0M–72.2M | 302 | 289 | 12 |
| 340–360 | 72.2M–76.4M | 679 | 605 | 42 |
| 361–381 | 76.4M–80.6M | 383 | 344 | 11 |
| 382–402 | 80.6M–84.8M | 1,043 | 603 | 61 |
| 403–423 | 84.8M–89.0M | 790 | 536 | 58 |

## 6. feature (확정)

baseline (전송·계정 생성 기록만, 위임 기록은 쓰지 않는다):

| 묶음 | feature |
|---|---|
| 활동량 | USDT, TRX 각각: in-degree, out-degree, 받은 건수, 보낸 건수, 활동한 창 수 |
| 금액 | USDT, TRX 각각: 받은 합, 보낸 합, 건당 평균, 가장 큰 한 건. 모두 log1p 로 넣는다 (p14, p15 캐시) |
| 모양 | 받은/보낸 비, 상대당 건수(반복도), 양방향 상대의 비율, 마지막 1 창 활동의 비중 |
| hub 와의 관계 | cap 을 넘는 payee 로 보낸 건수·비율, cap 을 넘는 sender 에게서 받은 건수·비율 |
| 이웃 요약 | sender 들의 out-degree 분포, payee 들의 in-degree 분포 |
| 그래프 위치 | PageRank (방향 그래프), coreness (cap 안의 무방향 그래프) |
| 계정 | 나이, 생성자의 생성 계정 수 |
| blacklist 이웃 | 이미 blacklist 에 오른 sender 수·payee 수; 공유 sender 를 통한 노출 (Resource Allocation 식 가중); blacklist 계정을 seed 로 한 personalized PageRank; 같은 생성자가 blacklist 계정을 만들었는지 |

- "blacklist 이웃" 묶음은 전송 그래프가 같은 seed 를 스스로 찾는 경우를 baseline 안에 넣기 위한 것이다.
- 삼각형 수와 clustering coefficient 는 쓰지 않는다 (확정).
- TRX 로 수수료를 받는 관계 (확정): 이 계정의 sender 가운데, TRX 를 한 계정에게서만 받은 sender 의 수와 비율. 위임 없이 전송 기록만으로 "누가 수수료를 대 주는 sender" 를 잡는 feature 로, RDH-recv-hop 과 가장 직접 경쟁한다.
- 이웃을 거치는 feature 는 cap (payee 는 e6 의 H, sender 는 e13 의 cap) 안의 계정만 거친다.

더하는 것:

- RDH-recv-hop: 구간 안에서 RDH recipient 에게서 받은 건수, 그런 recipient 수
- placebo: 같은 것을 위임을 받은 모든 recipient 로

## 7. 모델 (확정)

- LightGBM. 설정은 탐색하지 않고 고정값 + 검증 스냅샷에서의 조기 종료.
- 평가는 전체 계정으로 한다.
- 학습 표본: 양성은 전부, 음성은 스냅샷마다 균등하게 같은 수를 뽑는다.
- weight 와 양성 복제는 쓰지 않는다. 지표가 순위라서 비율 보정이 필요 없다.
- 메모리 상한: 모델 하나가 쓰는 전체 메모리의 최대치가 8GB 를 넘지 않게 음성 수를 정한다 (여러 모델을 동시에 돌리기 위한 값).
  학습 행렬(float32)은 4GB 이하로 잡고, 첫 실행에서 실제 최대 점유를 재서 맞춘다.
- 음성 표본을 seed 1, 2, 3 으로 따로 뽑아 모델 셋을 학습한다. seed 사이의 차이로 잡음의 크기를 보고, 최종 순위는 세 score 의 평균으로 낸다.

## 8. "+" 의 방식 (제안)

후보 셋을 검증 스냅샷에서만 비교해 하나를 고른다. placebo 에도 같은 셋을 똑같이 적용한다.

1. feature 로 함께 넣기
2. score 에 더하기: baseline 의 score 를 고정하고, 남은 부분만 새 feature 로 맞춘 항을 더한다
3. gating: 새 feature 가 켜진 계정에만 별도 모델, 나머지는 baseline 그대로

baseline 의 score 를 다시 입력으로 넣는 방식은 후보에서 뺀다.

## 9. 비교와 지표 (제안, batch 단위 추정은 확정)

비교: (a) baseline, (b) baseline + RDH-recv-hop, (c) baseline + placebo.

- 주 지표: 전체 average precision
- 상위 k 의 precision·recall, 계정 단위와 blacklist batch 단위 (batch 는 그 안의 계정이 하나라도 상위 k 에 들면 찾은 것)
- 보조: 새 feature 가 켜진 계정만 놓고 본 같은 지표
- 구간 추정은 blacklist batch 단위로 다시 뽑는다 (확정)

판정: (a) 와 (b) 가 같으면 중단한다. (b) 가 (c) 보다 나아야 RDH 의 기여다.

## 10. baseline 2 (확정)

GNN 은 baseline 1 에서 차이가 보인 뒤에 세운다.
