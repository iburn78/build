# Financial Analysis Reference

This document explains the units, calculations, and rules used in financial analyses.

## Shared metadata

- `meta.unit`: Monetary scale. For example, with ₩1 billion as the unit, `1` means ₩1 billion.
- `meta.start_date`: Starting date for quarterly operating-income trends.
- `MEASURE_PERIOD`: Number of recent valid observations.
- `BASE_PERIOD`: Maximum number of observations, including the recent period.
- Zero and non-finite values are excluded by `calc_increment()`.

## Financial data

### `shape`

- `shape.financials`: Financial values scaled by `meta.unit`.
- `shape.share`: Each member's share of group market cap and quarterly revenue, with rank.
- Operating-income share uses only positive values in its denominator. Rankings include negative values.

### `assess_data.opincome`

Quarterly data may be forward-filled until new results are reported.

- `positive_ltm`: True if all latest four quarterly operating-income values are positive.
- `higher(comp)`: True if the latest quarter is at least `100 - ALLOWED_FLUCTUATION_PERCENT` percent of the greater of the previous quarter and the same quarter last year.
- `slope`: Linear-regression slope of quarterly operating income since `meta.start_date`, in `meta.unit` per quarter.
- `growth(%)`: Slope divided by average quarterly operating income, multiplied by 100. Expressed as percentage per quarter.

### `assess_data.opmargin`

- Quarterly operating margins: Latest four quarters, in percent.
- `ltm(%)`: Total operating income divided by total revenue over the latest four quarters, multiplied by 100.

### `assess_data.volatility` and `assess_data.amount`

Both compare the recent average with the preceding baseline average:

\`measure_to_base(%) = recent mean / baseline mean × 100\`

- `100`: No change from baseline.
- Volatility: Absolute daily market-cap percentage change.
- Amount: Daily trading amount, scaled by `meta.unit`.
- The latest `MEASURE_PERIOD` valid non-zero observations form the recent period. Earlier observations within `BASE_PERIOD` form the baseline.

### `assess_data.alpha_beta`

KOSPI closing prices (`kospi['Close']`) are used as the benchmark.

- `alpha(%)`: Estimated daily excess return, in percentage points.
- `beta`: Sensitivity to daily KOSPI returns.
- `from_start_date`, `base_period`, and `measure_period`: Estimates using their respective history periods.
- `indp_long` and `indp_short`: Compare each member's market-cap returns with the group's summed market-cap returns over `meta.indp_long` and `meta.indp_short`.
- Group market cap is summed without deduplicating profiles or segments.

### `assess_data.foreign_holding`

#### Data and calculations

- Daily foreign holding rates (`ForeignHold`) are collected from Naver and saved as timestamped `fh_*.feather` snapshots.
- `load_foreign_holding_data()` loads the latest snapshot from `market` and caches it once per Python process.
- `foreign_holding(%)`: Latest non-null value, rounded to one decimal place.
- Correlations compare daily market cap (`marcap`) with foreign holding using exact matching dates. Missing values and unmatched dates are excluded. No forward-fill or nearest-date matching is used.
- Dates after the latest available foreign-holding date are excluded.
- `corr(base_period)` and `corr(measure_period)`: Pearson correlations over the latest respective number of paired observations, rounded to two decimals.
- Correlation is `null` if fewer than two pairs remain or either series has no variation.

#### Foreign-holding series by model

| Model | Series used |
| --- | --- |
| Profile (`pr`) | Its own security code. |
| Segment (`seg`) | Parent profile's security code. Reuses saved profile assessment values when available. |
| Component | Market-cap-weighted average of available member profiles. |
| ValueChain | Market-cap-weighted average of unique profile codes in its component/value-chain tree. |

For Component and ValueChain:

- Each profile's saved market cap is its weight.
- Missing, invalid, or zero market caps use the mean positive market cap of eligible profiles.
- If no usable market caps exist, equal weights are used.
- Each date includes only profiles with available foreign-holding data. Weights are renormalized accordingly.

#### Limitations

Market cap and foreign holding may represent different sets of securities. Market cap comes from financial members and may be incomplete for segments, while foreign holding is derived separately from profile-level data.

Therefore:

- Correlations indicate association, not a like-for-like ownership relationship.
- Aggregate foreign holding depends on saved market caps and available member data.
- The included member set and weights may change over time.

### `assess_data.PER`

- `PER_ltm`: Current market cap divided by operating income over the latest four quarters.
- `PER_qx4`: Current market cap divided by latest quarterly operating income multiplied by four.
- `PER_fwd`: Current market cap divided by projected operating income for the next four quarters, based on the quarterly regression slope. The latest quarter is excluded from the projection.

## Assessment rules

### Basics

`basics` is true when all conditions are met:

- Operating income is positive in each of the latest four quarters.
- Latest quarterly operating income passes `higher(comp)`.
- Operating-income slope is positive.

### Operating-income growth

`opincome_growth` is true when either condition is met:

- Quarterly operating-income growth is at least 5%.
- All latest four quarterly operating margins and the LTM operating margin are at least 15%.

### Soundness

`soundness` is true only when both latest-quarter ratios pass:

- `liquid_ratio(%)` > 150%.
- `non_opincome_ratio(%)` > -25%.

Missing values result in `false`.

These flags are calculated in `sector_analysis.py`. Categorization classes may use the same thresholds independently.

### Movement labels

- Volatility: `Up` or `Dn` when `measure_to_base(%)` exceeds the upper or lower `VOLATILITY_THRESHOLD_PERCENT` around 100.
- Trading amount: Same rule using `AMOUNT_DAILY_THRESHOLD_PERCENT`.
- `alpha_level`: Compares daily `alpha(%)` with `±ALPHA_DAILY_THRESHOLD_PERCENT`.

### Valuation

`PER_level(ltm)`:

- `Low`: Below 8.
- `Mid`: 8 to below 13.5.
- `High`: 13.5 or above.

### Market sentiment

Sentiment combines trading amount and volatility:

| Amount | Volatility | Sentiment |
| --- | --- | --- |
| Up | Dn | `confidence` |
| Up | Up | `unstable` |
| Dn | Dn | `consumed` |
| Dn | Up | `speculation` |
| Other | Other | `-` |

## Categorizations

### `Low_PER`

| Grade | Basics | Growth | PER level | Soundness |
| --- | --- | --- | --- | --- |
| A | True | True | Low | True |
| B | True | True | Low | False |
| B | True | True | Mid | Any |
| C | True | True | High or NA | Any |
| D | All other cases | | | |

### `High_opic_growth`

| Grade | Conditions |
| --- | --- |
| A | `basics` and growth ≥ 20% |
| B | `basics` and growth ≥ 10% |
| C | `basics` and growth ≥ 0% |
| D | All other cases |