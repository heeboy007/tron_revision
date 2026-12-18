# E2: μ_0 선정(창별, 이전 창 활용)

| 항목 | 결정 |
|---|---|
| 메뉴 | 이전 창에서 e1으로 채택된 메뉴 |
| 메뉴 위임 | duration이 채택된 메뉴의 blind 창 안에 있는 위임 |
| μ_P | 제공자의 메뉴 위임 건수 ÷ 모든 위임 건수 (flash, 짝 없음 포함) |
| min_n | 모든 위임 건수 97건 이상. 비율 추정의 95% 신뢰구간 반폭 10%p 기준, n ≥ (0.98 ÷ 0.10)² |
| μ_0 | 이전 창의 μ_P 분포에 Otsu 적용 |
| 분리도 | Otsu의 집단 간 분산 ÷ 전체 분산을 함께 기록 |
| 기록 | min_n으로 제외된 제공자 수 |

### Menuness's purpose, is to check the following :
"Are there many delegation out of flash and menu-like periods?"
So, not to short, which gives no information, and has set duration, such as 30 min, 1 hour, 1 day?
These time durations are tied to the real-life time, and energey delegation doesn't need to obey them.
But if they do, we can predict that's because tron's energy market will just set it so.
Of course this is just a theory, we need to test them later on.
We've established what can be considered as "menu", on stage 0, experiement 1.
We will simply extract a threshold value using k - 1 window.