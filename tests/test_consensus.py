import unittest
from types import SimpleNamespace

from build.analysis.consensus import leaf_consensus, sync_consensus, weighted_consensus


class ConsensusTests(unittest.TestCase):
    def test_leaf_uses_prior_close_and_model_units(self):
        source = {
            "target_price": [{"date": "2025/01/04", "value": 12}, {"date": "2024/12/01", "value": 9}],
            "invest_grade": [{"date": "2025/01/03", "value": 3.4}],
        }
        result = leaf_consensus(source, {"2025-01-03": 100, "2025-01-06": 200}, 100, 10)
        self.assertEqual(result["target_marcap"]["2025-01-04"], 120)
        self.assertEqual(result["increase_capacity"], {"2025-01-04": 20})
        self.assertEqual(result["invest_grade"], {"2025-01-03": 3.4})

    def test_independent_forward_fill_and_units(self):
        a = ({"increase_capacity": {"2025-01-01": 20}, "invest_grade": {}}, {"2025-01-01": 10}, 100)
        b = ({"increase_capacity": {"2025-01-02": 40}, "invest_grade": {"2025-01-03": 4}}, {"2025-01-01": 3}, 1000)
        c = ({"invest_grade": {"2025-01-02": 2}}, {"2025-01-01": 100}, 10)
        result = weighted_consensus([a, b, c])
        self.assertEqual(result["increase_capacity"]["2025-01-01"], 20)
        self.assertEqual(result["increase_capacity"]["2025-01-02"], 35)
        self.assertEqual(result["invest_grade"]["2025-01-02"], 2)
        self.assertEqual(result["invest_grade"]["2025-01-03"], 3.5)
        parent = weighted_consensus([(result, {"2025-01-01": 4}, 1000), a])
        self.assertEqual(parent["increase_capacity"]["2025-01-02"], 32)

    def test_idempotence_and_parent_data(self):
        analysis = {"consensus": {"invest_grade": [{"date": "2025/01/01", "value": 4}]}}
        Profile = type("Profile", (), {})
        model = Profile()
        model.data = {"fn_analysis": analysis, "marcap": {"2025-01-01": 100}}
        model.financials = {"meta": {"unit": 10, "outshares": 100}}
        self.assertTrue(sync_consensus(model))
        self.assertFalse(sync_consensus(model))
        Segment = type("Segment", (), {})
        segment = Segment()
        segment.data = {"marcap": {"2025-01-01": 100}}
        segment.financials = model.financials
        self.assertTrue(sync_consensus(segment, {"analysis": analysis, "meta": model.financials["meta"]}))
        self.assertEqual(segment.data["consensus"]["invest_grade"], {"2025-01-01": 4})


if __name__ == "__main__":
    unittest.main()
