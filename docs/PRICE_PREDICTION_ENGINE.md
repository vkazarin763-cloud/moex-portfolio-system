# Price Prediction Engine v1

## Purpose
Read-only MOEX price forecasting using the existing daily-candle archive. No broker connection, orders, or changes to the execution path.

## Forecasts
Expected price after 1, 3, 5 and 10 instrument sessions, a nominal 90% interval from validation residual quantiles, and down/flat/up probabilities. Flat is fixed at returns between -0.10% and +0.10%.

## Models
- Naive persistence: predicted return is zero.
- Ridge regression: linear model over raw-price features.
- HistGradientBoosting regression: nonlinear tree boosting.
- HistGradientBoosting classifier: down / flat / up probabilities.

Features use lagged returns, candle body/range/wicks, opening gaps, close location, trailing volatility/ranges, distance from recent highs/lows and volume ratios. No indicator crossover rules and no ticker identity in v1.

## Validation
- Train: sample and target dates no later than 2024-12-31.
- Validation: sample and target dates inside 2025.
- Untouched test: samples from 2026-01-01 onward, targets ending within stored history.
- Purge any sample whose target crosses a split boundary.
- Choose regression model using validation MAE only. Test is never used for selection.
- Fit models on training data only; validation residuals determine interval offsets.

## Metrics
MAE, RMSE, directional accuracy and mean error in basis points; classifier accuracy and multiclass Brier score; observed interval coverage and mean width. Classifier probabilities are raw and uncalibrated in v1.

## Promotion rule
A model must outperform naive persistence on validation and retain its advantage on untouched test across multiple instruments and horizons. A profitable strategy requires a separate portfolio backtest after realistic costs. The 15% annualized after-cost objective remains a later strategy hurdle, not a forecast-accuracy claim.

## Limitations
2026 is partial; universe is bounded and may have survivorship bias; official session mapping is incomplete; corporate actions/dividends, market impact, taxes, financing and short borrow are not independently modeled. Forecast quality does not prove investable profitability. Research only.
