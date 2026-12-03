import unittest
from scripts.market_regime_batch_d import quantile, classify_regime, rolling_regime_features, fit_regime_thresholds, split_cohorts

class MarketRegimeTests(unittest.TestCase):
    def test_quantile_interpolates(self):
        self.assertAlmostEqual(quantile([0,10,20,30],.5),15)

    def test_classifies_trend_and_volatility(self):
        thresholds={"trend_strength_q67":.02,"volatility_median":.01}
        self.assertEqual(classify_regime({"market_return_20":.03,"market_volatility_20":.02},thresholds),
                         {"trend":"up","volatility":"high"})
        self.assertEqual(classify_regime({"market_return_20":0,"market_volatility_20":.005},thresholds),
                         {"trend":"sideways","volatility":"low"})

    def test_period_split_purges_trades_exiting_after_period_end(self):
        cohorts=[{"signal_date":"2025-12-30","strategies":{"D01":[{"exit_date":"2026-01-05"}]}},
                 {"signal_date":"2025-12-20","strategies":{"D01":[{"exit_date":"2025-12-25"}]}}]
        selected=split_cohorts(cohorts,"2025-01-01","2025-12-31")
        self.assertEqual(len(selected),1)
        self.assertEqual(selected[0]["signal_date"],"2025-12-20")

    def test_rolling_features_use_only_prior_observations(self):
        dates=[f"{i:04d}" for i in range(25)]
        proxy={d:.001 for d in dates}
        a=rolling_regime_features(dates,proxy)
        proxy[dates[-1]]=10.0
        b=rolling_regime_features(dates,proxy)
        self.assertEqual(a[dates[-1]],b[dates[-1]])

if __name__=="__main__": unittest.main()
