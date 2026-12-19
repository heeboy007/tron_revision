## E2. 메뉴성 μ_P, 문턱값 μ_0

| 항목 | 정의 |
|---|---|
| 입력 | 그 창의 지연 캐시, 그 창의 e1 결과(선정된 메뉴) |
| 메뉴 위임 | 지속 시간이 선정된 메뉴의 blind 창 안에 있는 위임 |
| μ_P | 제공자 P의 메뉴 위임 수 ÷ P의 전체 위임 수 |
| 정의 조건 | μ_0 계산 대상: 위임이 97건 이상인 제공자. μ_P는 모든 제공자에 대해 계산하고 μ_0도 모두에게 적용 |
| μ_0 | 그 창의 μ_P 분포에 Otsu를 적용한 경계 |
| 기록 | μ_0, 분리도, 정의 조건으로 빠진 제공자 수 |

### Menuness's purpose, is to check the following :
"Are there many delegation out of flash and menu-like periods?"
So, not to short, which gives no information, and has set duration, such as 30 min, 1 hour, 1 day?
These time durations are tied to the real-life time, and energey delegation doesn't need to obey them.
But if they do, we can predict that's because tron's energy market will just set it so.
Of course this is just a theory, we need to test them later on.
We've established what can be considered as "menu", on stage 0, experiement 1.
We will simply extract a threshold value using k - 1 window.