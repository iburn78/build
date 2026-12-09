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

- The financials collector downloads daily foreign retention rates (`ForeignHold`) from Naver and saves timestamped `prices_*.feather`, `volumes_*.feather`, and `fh_*.feather` snapshots. The data project's `data.tools.load.load_foreign_holding_data()` reads the latest FH snapshot from `market` and caches it once per Python process; build assessment code applies the model-specific FH rules.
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

`PER_level(ltm)`:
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

Each categorization is calculated by its own subclass in `analysis/categorization.py`. Results are stored in `financials.category`, after `financials.assess_result`, in subclass definition order. New subclasses can use letter grades from A through Z. Every subclass receives `shape`, `assess_data`, and `assess_result` mappings, even when empty; additional model context can be passed as keyword inputs. Use `get_value(root, *path)` to read a raw value from any input mapping. For example, `self.get_value("assess_data", "opincome", "growth(%)")` reads growth, while `self.get_value("shape", "financials", "marcap")` reads market capitalization. Values retain their stored type, so a subclass can use them according to their known type.

| Grade | `basics` | `opincome_growth` | `PER_level(ltm)` | `soundness` |
| --- | --- | --- | --- | --- |
| `A` | True | True | Low | True |
| `B` | True | True | Low | False |
| `B` | True | True | Mid | Any |
| `C` | True | True | High or NA | Any |
| `D` | Any | Any | Any | Any |

`High_opic_growth` grades `assess_data.opincome.growth(%)` directly: A at 20 or above, B at 10 or above, C at 0 or above, and D below 0 or when unavailable.
