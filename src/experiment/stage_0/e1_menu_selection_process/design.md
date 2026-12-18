
# E1: Experiment Rational

이 실험이 필요한 이유는 딱 하나, 개발창에서 메뉴를 뽑는 과정을 실험해보기 위해서이다.
이미 유명한 energy market에서 energy를 위임 받는 기간 설정들을 뽑아왔다.
이 후보들이 정말로 쓸모 있는지 확인한다. 
그것을 위해서는 
1. 봉우리가 있는가? 
2. 있다면 충분히 뚜렸한가? 
3. 최고점은 어디인가?
등을 확실하게 분별할만한 근거가 있는 방법론이 필요하다. 

그래서 방법론 자체는, 2가지 이다.
1. 우선 menu_candiate를 선정하고, sep ratio를 설정해 그간의 duration을 모델이 못보게 한다.
2. 맞춰진 다항식 모델은 예상컨데, "봉우리"를 보지 못했으니까, 적당히 구간을 매끄럽게 이을 것이다.
3. 모델과 실제 데이터를 비교해, 질량차이를 낸다. 이게 충분히 유의한지를 판정한다.
이걸로 "유의한지" 확인한다. 유의수준은 관례와 같이 0.05, 메뉴 10개에는 BH-FDR를 적용한다.

1. 빈 구간을 하나씩 빼는 교차검증으로, 1~10차 다항식중 validation deviance가 제일 낮은 차수를 선정한다. 
2. menu의 판정선보다 좀 더 넓게 시야를 봐서, 그 구간안에 최고점이 실제로 그 판정선에 있는지도 확인한다.
이걸로 "메뉴가 제대로 우리가 생각한게 맞는지" 확인한다. 
다만 필요조건일 뿐이고, 이것만 검정해서야 혼자서는 절반쯤 우연히 통과할거라는 점도 우선 생각해봄직 하다.

그러기 위해서 필요한 ratio는 log를 쓰는 관계로: 이웃 메뉴 간 최소 비율의 4제곱근으로 계산한다.
그래야 기본적으로 그 창들 사이에 남는 데이터가 충분할 것으로 예상하기 때문이다.

## Other Specs

| 항목 | 결정 |
|---|---|
| 도수 | 제공자 기준, 비율 방식, 분모는 제공자의 모든 건수 |
| sep | 이웃 메뉴 최소 비율의 4제곱근 (0.904~1.107) |
| data | 같은 비율의 제곱근 (0.816~1.225) |
| 기준선 | 로그 duration의 다항식, 블록 단위, sep 창 10개 동시 제외 |
| 차수 | 빈 구간을 하나씩 빼는 교차검증으로 1~10차 중 선택 |
| 조건 1 | 초과 질량이 유의 (제공자 부트스트랩 2,000회) |
| 조건 2 | data 범위의 제공자 수가 가장 큰 duration이 sep 안, 경계 제외 |
| min_n | 이 단계에서는 쓰지 않음 |

## Misc.
예상. "10분, 1시간, 1일이 통과할 것 같다"
목록 밖 봉우리의 처리. 판정에는 쓰지 않고 개수와 크기만 보고.
이번 실험은 개발 창 하나로 돌리고, 여러 창을 합치는 길이는 미정.
쓰이는 전체 구간, 그니까 모든 창에서 쓰이는 구간(나머지는 전부 버려짐)은 여기서 결정할 건데, 
1. start는 134 # flash 경계가 아님
2. end는 129600 
이다. 각각 제일 작은 menu와 제일 큰 menu에서 1.5배 margin을 적용한 것이다.

### Menuness's purpose, is to check the following :
"Are there many delegation out of flash and menu-like periods?"
So, not to short, which gives no information, and has set duration, such as 30 min, 1 hour, 1 day?
These time durations are tied to the real-life time, and energey delegation doesn't need to obey them.
But if they do, we can predict that's because tron's energy market will just set it so.
Of course this is just a theory, we need to test them later on.
We detect some very particular time durations, not really tied to any 'meaningful' real-life time.
But, there is a caveat to this, and we really don't know what are 'meaningful' real-life time is.
Most likely, is the energy market's choice, after all.
So be check those values here.
