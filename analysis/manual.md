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

**foreign holding(fh)**:

- Correlations compare daily **marcap** with foreign holding using exact matching dates
- Segments use profiles data
- Component: Market-cap-weighted average of available member profiles
- ValueChain: Market-cap-weighted average of its saved Component/ValueChain member series
- Each model JSON has a raw **data** section (not shown in HTML) with daily **fh**, **marcap**, and **amount** series for **BASE_PERIOD** plus a 20% day buffer; **data.updated** records the source FH snapshot timestamp
- Profile/Segment save their own FH, closing-price × outstanding-shares marcap, and closing-price × volume amount. Component and ValueChain series aggregate saved child data; FH is weighted by daily marcap and marcap/amount are summed.
- FH plots use saved JSON data: Profile/Segment show FH plus marcap and amount; Component/ValueChain also show each direct member's normalized FH over base and measure periods.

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
