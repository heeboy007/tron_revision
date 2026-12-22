## E14. 쌍의 서명 관계

E12 의 쌍 표(휴리스틱 쌍과 대조 쌍)의 줄마다, provider 와 recipient 가 같은 key 로 이어져 있는지를 잰다.
같은 key 가 두 계정의 거래에 서명했다면 두 계정은 같은 손이 움직인다. 겹치지 않는 쌍에 대해서는 아무것도 말하지 않는다.

| 항목 | 정의 |
|---|---|
| 대상 | E12 의 모든 줄 (kind = case, control_provider, control_recipient) |
| 서명 관계 | (account, signer): account 가 낸 거래에 signer 계정의 key 가 서명했다. signer = account 인 것은 관계가 아니다 |
| 읽는 거래 | USDT 컨트랙트를 직접 부른 거래(표 usdt_signer), 성공한 delegate / undelegate (p6 과 같은 거래). 창마다 p11 캐시 |
| 이력 | E7, E11, E12 와 같다: 관찰 창을 포함한 history_windows 개 창. 두 서명이 서로 다른 창에 있어도 센다 |
| key 의 크기 | 한 창에서 그 key 가 서명해 준 서로 다른 USDT 계정 수 |
| key 크기 상한 | E6 과 같은 규칙(select_degree_cap)을 창마다 적용한다. 제3의 key 가 나오는 관계에서만, recipient 쪽 USDT 서명에 쓴다 |

### 관계

USDT 서명만 읽는 관계

| 열 | 뜻 |
|---|---|
| provider_signs_recipient | recipient 의 USDT 거래에 provider 계정의 key 가 서명 |
| recipient_signs_provider | provider 의 USDT 거래에 recipient 계정의 key 가 서명 |
| common_usdt_signer | 제3의 key 가 양쪽의 USDT 거래에 서명 (양쪽 모두 key 크기 <= 상한) |
| signer_related_usdt_only | 위 셋 가운데 하나 |

delegation 의 서명도 읽는 관계

| 열 | 뜻 |
|---|---|
| recipient_signs_provider_delegations | provider 의 delegation 에 recipient 계정의 key 가 서명 |
| provider_key_signs_recipient | provider 의 delegation 에 서명한 제3의 key 가 recipient 의 USDT 거래에 서명 (USDT 쪽 key 크기 <= 상한) |
| signer_related | 다섯 가운데 하나 |

### controller filter 와의 관계

controller filter (E5) 는 한 key 가 서명해 준 provider 의 수(fleet 의 크기)를 세어 큰 fleet 의 provider 를 뺀다.
provider 와 recipient 사이의 key 관계는 쓰지 않는다. 여기서 재는 것은 그 사이의 관계다.
USDT 서명만 읽는 관계는 filter 가 읽은 서명(delegation 의 서명)을 읽지 않는다.
filter 로만 빠진 쌍(menu, flash 는 아니고 fleet 인 provider; SDH 는 배타 조건을 지킨 쌍)에도 같은 측정을 해서 요약의 removed_as_fleet 에 적는다.

### 요약

kind 마다, 전체 / 두 걸음 안(within_two_hops) / 두 걸음 밖에서: 쌍 수, 관계별 수, signer_related_usdt_only, signer_related.
서명을 볼 수 있었던 쌍의 수도 적는다: recipient_has_usdt_signer, provider_has_usdt_signer, provider_has_delegation_signer
(이력에서 다른 key 가 서명해 준 적이 있는 계정인가).
key_size_cap 은 관찰 창의 상한과 분리도다.
