# Financials Analysis Reference

- **meta.unit**: scale used
- **meta.start_date**: starting date of financials data analysis
- **BASE_PERIOD** includes **MEASURE_PERIOD**; **MEASURE_PERIOD** is the most recent part
- **indp_long** and **indp_short**: used in group plots (e.g., mv plots for profiles, and member plots in comps and vcs)
- **ltm** vs **l4q** vs **qx4**: sum vs individually all vs last_q times 4

---

## assess_data

note:

- shares are calculated by the last quarter data and negative values are excluded
- quarterly data is forward-filled until new results are reported

**opincome**:

- **positive_l4q**: True if all latest four quarterly operating-income values are positive
- **higher(comp_qs)**: True if the latest quarter is at least **100 - ALLOWED_FLUCTUATION_PERCENT** % of both the previous quarter and the same quarter last year
- **slope**: Linear-regression slope of quarterly operating income since **meta.start_date**, in **meta.unit** per quarter
- **growth(%)**: Slope divided by the latest quarterly operating income; percent per quarter

**multiples**:

- **PER_ltm**, **PER_qx4**, **PER_fwd**: Market cap divided by LTM, latest-quarter-times-four, and projected next-four-quarter operating income, respectively.
- **PBR**: Market cap divided by latest-quarter assets; `null` when assets or market cap are unavailable or invalid.

**1time_cost**:

- **capex_ratio(%)**: CAPEX / operating cash flow × 100.
- **interest_ratio(%)**: Interest expense / operating cash flow × 100.
- **1time_cost(%)**: Sum of the two ratios for the latest operating cash-flow period. Missing inputs or nonpositive cash flow yield `null` for the affected ratio.
- Profiles read the saved FnGuide ratios. Segments copy the parent Profile's assessment. These metrics do not affect the soundness criteria.

**volatility**:

- Volatility: Absolute daily market-cap return.
- **measure_to_base(%) = (measure mean / base mean − 1) × 100** (**0** means unchanged).

**amount**:

- Amount: Daily trading amount (**volume × price**).
- **measure_to_base(%) = (measure mean / base mean − 1) × 100** (**0** means unchanged).

**alpha_beta**:

- KOSPI closing prices are used as the benchmark.
- **alpha(%)**: Estimated daily excess return, in percentage points. (해당 구간의 일별 초과수익률 추정치, percent 단위)
- **beta**: Sensitivity to the benchmark (해당 구간의 일별 수익률로 추정한 단위 없는 값)
- **indp_long** and **indp_short**: Compare each member's daily market-cap returns with the group total; estimate alpha and beta.

**Key Indicators (KI)**:

- Correlations compare daily **marcap** with foreign holding using exact matching dates
- Segments use profiles data
- Component: Market-cap-weighted average of available member profiles
- ValueChain: Market-cap-weighted average of its saved Component/ValueChain member series
- Each model JSON has a raw **data** section (not shown in HTML) with daily **fh**, **lending**, **marcap**, and **amount** series for **BASE_PERIOD** plus a 20% day buffer; **data.updated** records the source FH snapshot timestamp
- Profile/Segment save their own FH, closing-price × outstanding-shares marcap, and closing-price × volume amount. Component and ValueChain series aggregate saved child data; FH is weighted by daily marcap and marcap/amount are summed.
- KI plots combine foreign holding and lending rates in the top chart, with lending on the right axis. Profile/Segment also show marcap and amount; Component/ValueChain show direct members' normalized foreign holding and lending series over base and measure periods.

note: (comp and vc) market cap and foreign holding may represent different sets of securities. Market cap comes from financial members and may be incomplete for segments, while foreign holding is derived separately from profile-level data

---

## assess_result

**opincome_pgrowing** is True:

- **positive_l4q**: True (and)
- **higher(comp_qs)**: True (and)
- **slope** > 0

**opincome_strong** is True:

- Quarterly operating-income growth(%) is at least **OPINCOME_HIGH_GROWTH_PERCENT**(or)
- All latest four quarterly operating margins and the LTM operating margin are at least **OPMARGIN_HIGH_PERCENT**

**soundness** is True:

- **liquid_ratio(%)** > **LIQUID_RATIO_THRESHOLD_PERCENT** (and)
- **non_opincome_ratio(%)** > **NON_OPINCOME_THRESHOLD_PERCENT**
- data missing: False

**PER_level**: criteria is defined as **PER_LOW**, **PER_MED**.

**alpha**: Outperform if above **+ALPHA_DAILY_THRESHOLD_PERCENT**; underperform if below **−ALPHA_DAILY_THRESHOLD_PERCENT**.

**volatility**: Up if above **+VOLATILITY_THRESHOLD_PERCENT**; Dn if below **−VOLATILITY_THRESHOLD_PERCENT**.

**amount**: Up if above **+AMOUNT_DAILY_THRESHOLD_PERCENT**; Dn if below **−AMOUNT_DAILY_THRESHOLD_PERCENT**.

**market_sentiment**:

| Amount | Volatility | Sentiment |
| --- | --- | --- |
| Up | Dn | **confidence** |
| Up | Up | **unstable** |
| Dn | Dn | **consumed** |
| Dn | Up | **speculation** |
| Other | Other | **-** |

---

## Categorizations

### Low_PER

| Grade | Basics | Growth | PER level | Soundness |
| --- | --- | --- | --- | --- |
| A | True | True | Low | True |
| B | True | True | Low | False |
| B | True | True | Mid | Any |
| C | True | True | High or NA | Any |
| D | All other cases | | | |

### High_opic_growth

| Grade | Conditions |
| --- | --- |
| A | **opincome_pgrowing** and growth ≥ A_THRESHOLD% |
| B | **opincome_pgrowing** and growth ≥ B_THRESHOLD% |
| C | **opincome_pgrowing** and growth ≥ C_THRESHOLD% |
| D | All other cases |

---

## External data

### Definitions

- 신용비율: 신용융자(신용거래융자)/고객예탁금(투자자예탁금)

- 투자자예탁금(장내파생상품 거래예수금 제외): 투자자가 증권사 계좌에 맡겨둔 대기자금
- 장내파생상품 거래예수금: 선물·옵션 등 장내파생상품 거래를 위해 예치한 자금
- 대고객 환매조건부채권(RP) 매도잔고: 증권사가 고객에게 판매한 RP의 잔액 / 고객 자금이 RP 상품에 배분된 규모
- 위탁매매 미수금: 주식 매수 후 결제일까지 납부하지 못한 매수대금 / 투자자의 결제 부족·미수 발생 규모
- 위탁매매 미수금 대비 실제 반대매매금액:  미수금을 회수하기 위해 증권사가 실제 강제 매도한 금액
- 미수금 대비 반대매매비중(%) 미수금 대비 실제 반대매매금액의 비율

- 신용거래융자: 증권사에서 돈을 빌려 주식 매수
- 신용거래대주: 증권사에서 주식을 빌려 시장에 매도
- 대차잔고: 빌린 주식 중 아직 상환되지 않은 주식의 잔액
- 신용거래대주 잔고: 신용거래 제도를 통해 빌린 주식의 잔액

### Notes

currently only stock lending is implemented

- 대차잔고 증가 ↔ 공매도 거래량 증가: 대체로 양(+)의 관계
- 대차잔고 증가 ↔ 공매도 잔고 증가: 양(+)의 관계가 기대되나 괴리 존재
- 대차잔고 증가 ↔ 주가 수익률: 음(-)의 관계 가능
- 대차잔고 증가 ↔ 미래 공매도 거래량: 선행지표 가능성
