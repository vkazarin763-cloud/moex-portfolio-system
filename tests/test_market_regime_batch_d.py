import unittest
from scripts.market_regime_batch_d import quantile, classify_regime, rolling_regime_features, fit_regime_thresholds

class MarketRegimeTests(unittest.TestCase):
    def test_quantile_interpolates(self):
        self.assertAlmostEqual(quantile([0,10,20,30],.5),15)

    def test_classifies_trend_and_volatility(self):
        thresholds={"trend_down_q33":-.02,"trend_up_q67":.02,"volatility_median":.01}
        self.assertEqual(classify_regime({"market_return_20":.03,"market_volatility_20":.02},thresholds),
                         {"trend":"up","volatility":"high"})
        self.assertEqual(classify_regime({"market_return_20":0,"market_volatility_20":.005},thresholds),
                         {"trend":"sideways","volatility":"low"})

    def test_rolling_features_use_only_prior_observations(self):
        dates=[f"{i:04d}" for i in range(25)]
        proxy={d:.001 for d in dates}
        a=rolling_regime_features(dates,proxy)
        proxy[dates[-1]]=10.0
        b=rolling_regime_features(dates,proxy)
        self.assertEqual(a[dates[-1]],b[dates[-1]])

if __name__=="__main__": unittest.main()
