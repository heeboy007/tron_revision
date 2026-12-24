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
  학습 행렬(float32)은 2GB 이하로 잡는다 (모델마다 열을 골라 쓰느라 사본이 생긴다): 스냅샷당 음성 225,000 개 = 2GB / (feature 202 개 x 4 바이트) / 최종 학습 스냅샷 11 개. 첫 실행에서 실제 최대 점유를 잰다.
- 음성 표본을 seed 1, 2, 3 으로 따로 뽑아 모델 셋을 학습한다. seed 사이의 차이로 잡음의 크기를 보고, 최종 순위는 세 score 의 평균으로 낸다.

## 8. "+" 의 방식 (확정)

후보 넷을 검증 스냅샷에서만 비교해 하나를 고른다. placebo 에도 같은 넷을 똑같이 적용한다.

1. 함께 학습: 새 feature 를 baseline 과 같은 모델에 넣는다.
2. 함께 학습 + 단조 제약: 1 과 같되, 새 feature 가 커지면 score 가 내려가지 않게 제약한다.
3. odds 보정: baseline 의 score 를 고정하고, 새 feature 가 켜진 계정의 score 에 숫자 하나를 더한다.
   그 숫자는 학습 자료에서 "켜진 계정이 baseline 의 예상보다 몇 배 자주 blacklist 에 오르는가" 로 정한다.
4. residual boosting: baseline 의 score 를 고정하고, 남은 부분을 새 feature 만으로 맞춘 얕은 나무 몇 개를 더한다.

- 3 과 4 는 baseline 의 점수를 밑값으로 두고 맞춘다. 학습 행의 밑값은 그 계정을 빼고 학습한 baseline 의 점수를 쓴다 (계정을 둘로 나눠 서로 다른 쪽으로 잰다). 자기가 학습에 쓰인 모델의 점수를 밑값으로 쓰면 새 feature 가 맡을 몫이 없어진다.
- baseline 의 설정은 검증 스냅샷에서 고른다: num_leaves {15, 63, 255} x min_data_in_leaf {20, 100} 의 여섯 조합마다 baseline 만 학습해서, 검증 스냅샷 표본의 average precision (seed 평균) 이 가장 높은 조합. 고른 값을 baseline 과 joint 계열에 똑같이 쓴다 (baseline 에 가장 유리한 설정에서 비교한다). residual 의 얕은 나무 설정은 고정이다.
- 나무 수는 검증 스냅샷의 학습용 표본에서 조기 종료로 정하고, 최종 학습에서는 그 수를 그대로 쓴다.
- gating 은 따로 두지 않는다 (4 가 새 feature 가 켜진 계정에서만 값을 내면 같은 것이다).
- 따로 학습한 모델의 score 를 섞는 방식(평균, stacking)과 baseline 의 score 를 다시 입력으로 넣는 방식은 쓰지 않는다.

## 9. 비교와 지표 (확정)

비교: (a) baseline, (b) baseline + RDH-recv-hop, (c) baseline + placebo.

지표:

- 주 지표: 전체 average precision
- 상위 k 의 precision·recall. k 는 둘이다: 그 스냅샷의 양성 수 (이때 precision = recall), 그리고 그 10 배.
  계정 단위와 blacklist batch 단위로 낸다 (batch 는 그 안의 계정이 하나라도 상위 k 에 들면 찾은 것).
- 보조: 새 feature 가 켜진 계정만 놓고 본 같은 지표

방식 고르기: 검증 스냅샷에서 §8 의 넷 가운데 주 지표가 가장 높은 것을 고른다. 다른 지표는 보고만 한다.

판정 (평가 스냅샷, 한 번):

1. (b) 와 (a) 의 주 지표 차이를 blacklist batch 단위로 다시 뽑아 95% 구간을 낸다.
2. 구간이 0 을 포함하면 "차이 없음" 으로 판정하고 멈춘다.
3. 0 을 넘으면 (b) 와 (c) 의 차이를 같은 방법으로 본다. (b) 가 (c) 보다 나아야 RDH 의 기여다.

seed 셋 사이의 차이는 잡음의 크기로 함께 보고한다.

## 10. baseline 2 (확정)

GNN 은 두지 않는다. baseline 에 그래프 feature (PageRank, blacklist 를 seed 로 한 personalized PageRank, coreness, blacklist 이웃 수) 가 들어 있다.

## 11. feature 캐시의 코드와 산출물 (stage 4 = blacklist_feature)

| 단계 | 코드 | 산출물 |
|---|---|---|
| 금액 캐시 | `src/pipeline/stage_0/sender/st0_p14_cache_usdt_edge_amounts.py`, `st0_p15_cache_trx_edge_amounts.py` | `data/pipeline/stage_0_dataset/w{창}/p14_usdt_edge_amounts.parquet`, `p15_trx_edge_amounts.parquet` |
| blacklist 캐시 | `src/pipeline/stage_0/creator/st0_p16_cache_usdt_blacklist.py` | `data/pipeline/stage_0_dataset/usdt_blacklist/p16_usdt_blacklist.parquet` (account, block) |
| 공용 함수 | `src/pipeline/stage_4/snapshot.py` | |
| 전송 feature | `src/pipeline/stage_4/st4_p1_transfer_features.py` | `data/pipeline/stage_4_blacklist_feature/e{끝 창}/p1_transfer_features/` 아래 part 파일: `u1, u8, u21, t1, t8, t21, creation` (.parquet) |
| 그래프 위치 | `src/pipeline/stage_4/st4_p2_graph_features.py` | `.../e{끝 창}/p2_graph_features.parquet` |
| RDH-recv-hop, placebo | `src/pipeline/stage_4/st4_p3_delegation_hop.py` | `.../e{끝 창}/p3_delegation_hop.parquet` |

설정: `configs/stage_4_blacklist_feature/p1_frozen_config.json`.

- p1 의 행이 단위(§4)다. p1 의 part 들은 모두 같은 계정을 같은 순서(account 오름차순), 같은 row group 경계로 담고 있어 행 위치로 나란히 읽을 수 있다. 값은 모두 FLOAT.
- part 로 나눈 이유: 한 표로 붙이면 임시 파일이 디스크를 넘는다 (스냅샷 하나가 약 3,700만 계정 x 181 열).
- p2, p3 는 account 로 p1 에 붙인다 (없으면 p3 는 0, p2 는 그래프에 없는 것).
- p1 의 열 이름은 `<u|t><길이>_<이름>` (u = USDT, t = TRX). 금액은 log(1 + 값).
- cap 은 창마다 그 창의 값으로 표시한 뒤 합친다 (원고의 common payee 와 같은 순서).
- 그래프 위치 feature (PageRank, blacklist 를 seed 로 한 personalized PageRank, coreness) 는 21 창 전체의 USDT 그래프에서만 계산한다.
  PageRank 는 전체 관계(방향 있음), 나머지 둘은 payee 와 sender 가 모두 cap 안인 관계(방향 없음)를 쓴다.
  damping 0.85, restart 0.15, 반복 50 회.
- RDH-recv-hop 의 건수(`rdh<길이>_n`)는 조건을 만족한 창의 건수 전체다. p14 가 창 안의 전송을 합쳐 두어 첫 위임 전의 건을 따로 빼지 못한다.
- 계정 나이와 생성자 feature 는 account_create 캐시가 덮는 범위(지금은 60M 이후)에서만 값이 있고, 그 밖은 빈 값이다.
- Snakefile 의 목표는 `stage4_blacklist_features` 다 (`rule all` 에는 없다). 규칙: `STAGE0_P14_*`, `STAGE0_P15_*`, `STAGE0_P16_*`, `STAGE4_P1_*`, `STAGE4_P2_*`, `STAGE4_P3_*`.

## 12. 학습과 평가의 코드 (e17, e18)

| 단계 | 코드 | 산출물 |
|---|---|---|
| 학습 표본 | `src/experiment/stage_4/e17_training_sample/main.py` | `data/pipeline/stage_4_blacklist_feature/e{끝 창}/e17_training_sample.parquet` |
| 방식 고르기 | `src/experiment/stage_4/e18_blacklist_model/main.py --phase validation` | `data/pipeline/stage_4_blacklist_feature/e18_validation_summary.json` |
| 평가 (한 번) | 같은 코드 `--phase final` | `data/pipeline/stage_4_blacklist_feature/e18_final_summary.json` |

공용: `src/experiment/stage_4/features.py` (feature 읽기, 라벨), `metrics.py` (average precision, 상위 k, batch 재추출). 설정: `configs/stage_4_blacklist_feature/e18_frozen_config.json`.
Snakefile 의 목표는 `stage4_blacklist_model` 이다. 평가 스냅샷은 final 에서만 읽는다.
