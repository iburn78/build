# Financial Analysis Reference

This manual describes the units, calculations, and assessment rules used in generated financial analyses.

## Shared metadata

- `meta.unit` is the scale used for monetary financial values. For example, with the default unit of ₩1 billion, a value of `1` represents ₩1 billion.
- `meta.start_date` is the first date used for quarterly operating-income trend calculations.
- `MEASURE_PERIOD` is the recent comparison window. `BASE_PERIOD` is the maximum number of valid observations considered, including the recent window.
- Zero and non-finite observations are omitted by `calc_increment()`.

## Financial data

### `shape`

- `shape.financials` contains monetary values scaled by `meta.unit`.
- `shape.share` contains each member's share of the group's latest market capitalization and quarterly revenue, plus its rank.
- Operating-income share uses only positive member operating income in its denominator. Operating-income ranks still include negative values.

### `assess_data.opincome`

Quarterly financial data may be forward-filled when a new quarter has not yet been reported.

- `positive_ltm`: true when each of the latest four quarterly operating-income values is positive.
- `higher(comp)`: true when the latest quarter is at least `100 - ALLOWED_FLUCTUATION_PERCENT` percent of the greater of the previous quarter and the same quarter a year earlier.
- `slope`: linear-regression slope of quarterly operating income from `meta.start_date`, in `meta.unit` per quarter.
- `growth(%)`: `slope / mean quarterly operating income × 100` over that same period. This is a percentage per quarter.

### `assess_data.opmargin`

- The quarterly entries are operating margins for the latest four quarters, stored as percentage values.
- `ltm(%)` is the total operating income divided by total revenue for the latest four quarters, multiplied by 100.

### `assess_data.volatility` and `assess_data.amount`

Both use `measure_to_base(%)` to compare a recent mean with the preceding baseline mean:

```text
measure_to_base(%) = recent-window mean / preceding-baseline mean × 100
```

A result of `100` means the recent mean equals the baseline mean.

- Volatility uses the absolute daily percentage change in market capitalization.
- Amount uses daily trading amount, scaled by `meta.unit`.
- The latest `MEASURE_PERIOD` valid non-zero observations form the recent window. The preceding observations within `BASE_PERIOD` form the baseline.

### `assess_data.alpha_beta`

- For `from_start_date`, `base_period`, and `measure_period`, the benchmark is the KOSPI closing price (`kospi['Close']`); company market-cap returns are compared with KOSPI returns.
- `alpha(%)` is the estimated daily excess return, expressed in percentage points.
- `beta` is the dimensionless market sensitivity estimated from daily returns.
- `from_start_date`, `base_period`, and `measure_period` contain estimates using the corresponding history windows.
- `indp_long` and `indp_short` compare each member's market-cap returns over the corresponding `meta.indp_long` and `meta.indp_short` windows with the return of the group's summed market capitalization. The group sum does not deduplicate profiles or segments.

### `assess_data.foreign_holding`

#### Data source and shared rules

- The financials collector downloads daily foreign retention rates (`ForeignHold`) from Naver and saves timestamped `prices_*.feather`, `volumes_*.feather`, and `fh_*.feather` snapshots. The latest FH snapshot is read from the shared data project's `market` directory.
- `foreign_holding(%)` is the latest available non-null FH value, rounded to one decimal place.
- Correlations compare daily market capitalization (`marcap`) with FH using exact matching dates. Missing values and unmatched dates are dropped; there is no forward-fill or nearest-date matching.
- Before correlation, observations after the latest available FH date are excluded. `corr(base_period)` and `corr(measure_period)` use the latest respective number of paired observations. Pearson correlation is rounded to two decimals; it is `null` if fewer than two pairs remain or either series has no variation.

#### Model-specific FH series

| Model | FH series used |
| --- | --- |
| Profile (`pr`) | The profile's own security code. |
| Segment (`seg`) | The parent profile's security code; when saved profile FH assessment values are available, the segment reuses them. |
| Component | Market-cap-weighted average of available member profile FH series. |
| ValueChain | Market-cap-weighted average of unique profile codes represented by its component/value-chain tree. |

For Component and ValueChain averages, each profile's saved market cap is its weight. Missing, invalid, or zero market caps use the mean positive market cap among the aggregate's eligible profiles; if none have a usable cap, weights are equal. At each date, only profiles with FH data that day contribute, and weights are renormalized across those profiles.

#### Limitations

- The market-cap and FH series can represent different things. Market cap is summed from the model's financial members and can be partial for segments; FH is derived separately from profile-level security data and aggregate inclusion/weighting rules. A date match does not make their coverage or level equivalent.
- Treat the correlations as indicative associations between the model's market-cap series and its derived FH series, not as a like-for-like measure of foreign ownership versus the same underlying market-cap basket.
- Aggregate FH depends on saved profile market caps and on which member FH values are available on each date. The included member set can therefore change over time.

### `assess_data.PER`

- `PER_ltm`: current market capitalization divided by operating income for the latest four quarters.
- `PER_qx4`: current market capitalization divided by the latest quarter's operating income annualized by multiplying by four.
- `PER_fwd`: current market capitalization divided by projected operating income for the next four quarters, based on the quarterly operating-income regression slope. The latest reported quarter is excluded from the projection.

## Assessment rules

### Basics

`basics` is true when all three conditions hold:

- Operating income was positive in each of the latest four quarters.
- Latest quarterly operating income meets the `higher(comp)` comparison.
- The quarterly operating-income slope is positive.

### Operating-income growth flag

`opincome_growth` is true when either condition holds:

- `opincome.growth(%)` is at least 5% per quarter.
- Each of the latest four quarterly operating margins and the LTM operating margin is at least 15%.

### Soundness

`soundness` is true only when both latest-quarter statement ratios exceed their thresholds:

- `liquid_ratio(%)` > 150%.
- `non_opincome_ratio(%)` > -25%.

If either ratio is unavailable, `soundness` is false.

These are assessment flags computed in `sector_analysis.py`. A categorization may use the same numeric cutoffs as its own class constants; the assessment code does not import those subclass constants.

### Movement labels

- Volatility is `Up` or `Dn` when `measure_to_base(%)` is more than `VOLATILITY_THRESHOLD_PERCENT` above or below `100`, respectively.
- Trading amount uses the same comparison with `AMOUNT_DAILY_THRESHOLD_PERCENT`.
- `alpha_level` compares daily `alpha(%)` with `±ALPHA_DAILY_THRESHOLD_PERCENT`.

### Valuation and categorizations

`PER_level` is determined by `PER_ltm`:

- `Low`: below 8.
- `Mid`: from 8 up to, but not including, 13.5.
- `High`: at least 13.5.

### Market sentiment

Market sentiment combines the movement labels:

| Amount | Volatility | Sentiment |
| --- | --- | --- |
| Up | Dn | `confidence` |
| Up | Up | `unstable` |
| Dn | Dn | `consumed` |
| Dn | Up | `speculation` |

Other combinations are labeled `-`.

### Categorizations

Each categorization is calculated by its own subclass in `analysis/categorization.py` from `assess_data`. Results are stored in `assess_result.category` in subclass definition order. New subclasses can use letter grades from A through Z. The base class validates returned grades and provides safe access to nested and numeric inputs; subclasses own their own thresholds and rules. Optional inputs beyond `assess_data` can be passed as keyword arguments.

`Low_PER` preserves the existing rule:

| Grade | `basics` | `opincome_growth` | `PER_level` | `soundness` |
| --- | --- | --- | --- | --- |
| `A` | True | True | Low | True |
| `B` | True | True | Low | False |
| `B` | True | True | Mid | Any |
| `C` | True | True | High or NA | Any |
| `D` | Any | Any | Any | Any |

`High_opic_growth` grades `assess_data.opincome.growth(%)` directly: A at 7 or above, B at 3 or above, C at 0 or above, and D below 0 or when unavailable.

### 분류 (한국어)

각 분류는 `analysis/categorization.py`의 `Categorization` 하위 클래스로 정의합니다. 하위 클래스는 `assess_data`를 받고, A부터 Z까지 한 글자 등급을 반환합니다. 기반 클래스는 등급을 검증하고 중첩 값과 숫자를 안전하게 읽는 공통 기능을 제공합니다. 각 하위 클래스가 자체 기준값과 판정 규칙을 소유하며, `assess_data` 외 입력은 선택적인 키워드 인자로 전달할 수 있습니다. 결과는 `assess_result.category`에 클래스 정의 순서대로 저장합니다.

`Low_PER`는 기존 규칙을 유지합니다.

평가 지표(`opincome_growth`, `PER_level`, `soundness`)의 기준은 `sector_analysis.py`에 별도로 둡니다. 분류 규칙에서 같은 숫자를 사용해도 해당 하위 클래스에 독립적으로 정의하며, 평가 코드가 하위 클래스의 상수를 가져오지 않습니다.

| 등급 | 기초 조건 | 영업이익 성장 조건 | PER | 재무건전성 |
| --- | --- | --- | --- | --- |
| `A` | 참 | 참 | Low (< 8) | 참 |
| `B` | 참 | 참 | Low (< 8) | 거짓 |
| `B` | 참 | 참 | Mid (8 이상 13.5 미만) | 무관 |
| `C` | 참 | 참 | High (13.5 이상) 또는 결측 | 무관 |
| `D` | 무관 | 무관 | 무관 | 무관 |

기초 조건은 최근 4개 분기 영업이익이 양수이고, 최신 분기가 비교 기준을 충족하며, 영업이익 기울기가 양수일 때 참입니다. 성장 조건은 분기 성장률이 5% 이상이거나 최근 4개 분기 및 LTM 영업이익률이 모두 15% 이상일 때 참입니다. 재무건전성은 유동비율이 150%를 초과하고 비영업손익 비율이 -25%를 초과할 때 참입니다.

`High_opic_growth`는 `assess_data.opincome.growth(%)`만으로 등급을 정합니다. 7% 이상은 A, 3% 이상은 B, 0% 이상은 C, 0% 미만이거나 성장률이 없으면 D입니다.
