"""Regression tests for the Results page controls and consensus calculations."""

import os
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from combo_selector.ui.pages.results_page import ResultsPage
from tests.helpers import CoreTestModel


class ResultsScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.model = CoreTestModel()
        self.model.nb_combination = 3
        self.model.peak_capacity_status = "peak_capacity_loaded"
        self.model.elution_data_status = "elution_data_loaded"
        self.results = self.model.orthogonality_result_df = pd.DataFrame({
            "Orthogonality Utility": [0.2, 0.5, 0.9],
            "Orthogonality Rank": [3, 2, 1],
            "Elution Domain Utility": [0.6, 0.1, 0.4],
            "Elution Domain Rank": [1, 3, 2],
            "Peak Capacity Utility": [0.7, 1.0, 0.0],
            "Peak Capacity Rank": [2, 1, 3],
        })

    def assert_scores(self, expected):
        self.model.compute_final_rank()
        pd.testing.assert_series_equal(
            self.results["Final Consensus Score"], pd.Series(expected), check_names=False
        )

    def test_page_default_and_custom_metric_selection(self):
        page = ResultsPage(self.model)
        self.addCleanup(page.deleteLater)
        # Capture the actual Compute settings, then run scoring synchronously.
        page.threadpool = Mock()
        self.model.orthogonality_metric_df = pd.DataFrame({
            "A": [0.1, 0.3, 0.4],
            "B": [0.2, 0.6, 0.5],
            "C": [0.9, 0.6, 0.6],
            "Excluded": [1.0, 0.0, 0.0],
        })
        page.init_page(list(self.model.orthogonality_metric_df))
        for item in page.om_list.children:
            item.setCheckState(0, Qt.Unchecked if item.text(0) == "Excluded" else Qt.Checked)
        self.assertTrue(page.use_orthogonality.isChecked())
        self.assertFalse(page.use_orthogonality.isEnabled())
        page.use_elution_doamin.click()
        page.use_peak_capacity.click()
        self.model.set_performance_penalty("Off")
        for mode, button, expected in [
            (0, page.use_mean, [0.2, 0.5, 0.9]),
            (1, page.use_mean, [0.4, 0.5, 0.5]),
            (1, page.use_median, [0.2, 0.6, 0.5]),
            (0, page.use_median, [0.2, 0.5, 0.9]),
        ]:
            with self.subTest(mode=mode, method=button.text()):
                page.orthogonality_assement_mode_button.setCurrentIndex(mode)
                button.click()
                page.compute_score_btn.click()
                self.model.compute_custom_orthogonality_score()
                self.assert_scores(expected)
                if mode:
                    self.assertEqual(self.results["Computed Orthogonality Rank"].tolist(),
                                     pd.Series(expected).rank(ascending=False).tolist())

    def test_page_penalty_controls_use_custom_score(self):
        page = ResultsPage(self.model)
        self.addCleanup(page.deleteLater)
        self.model.set_computed_score_dict({
            "metric_list": ["A"], "aggregation_method": "Mean", "score_used": "Custom",
        })
        self.model.orthogonality_metric_df = pd.DataFrame({"A": [0.3, 0.4, 0.8]})
        self.model.compute_custom_orthogonality_score()
        for control, value in [
            (page.orthogonality_threshold, 0.6),
            (page.elution_domain_threshold, 0.5),
            (page.peak_capacity_threshold, 1.0),
        ]:
            control.setValue(value)
            control.editingFinished.emit()
        for index, expected in [
            (1, [1.6 / 3, 0.5, 0.4]),
            (0, [1.6 / 3 * 0.5 * 0.5, 0.5 * (0.4 / 0.6) * 0.2, 0.0]),
        ]:
            page.on_off_button.setCurrentIndex(index)
            page.on_off_button.buttonClicked.emit(page.on_off_button.currentText())
            self.assert_scores(expected)

    def test_only_selected_criteria_contribute(self):
        self.model.set_performance_penalty("Off")
        for optional, expected in [
            ([], [0.2, 0.5, 0.9]),
            (["elution_domain"], [0.4, 0.3, 0.65]),
            (["peak_capacity"], [0.45, 0.75, 0.45]),
            (["peak_capacity", "elution_domain"], [0.5, 1.6 / 3, 1.3 / 3]),
        ]:
            with self.subTest(optional=optional):
                self.model.set_use_criteria(optional)
                self.assert_scores(expected)

    def test_thresholds_and_switch_on_recomputation(self):
        self.model.set_orthogonality_threshold_penalty(0.5)
        self.model.set_elution_threshold_penalty(0.4)
        self.model.set_peak_capacity_threshold_penalty(0.75)
        self.model.set_performance_penalty("On")
        # Rank 2 of 3 has percentile 0.5. Rank 3 has percentile zero.
        self.assert_scores([0.5 * 0.4 * (0.5 / 0.75), 1.6 / 3 * 0.25, 0.0])
        self.model.set_performance_penalty("Off")
        self.assert_scores([0.5, 1.6 / 3, 1.3 / 3])
        self.model.set_performance_penalty("On")
        self.model.set_use_criteria([])
        self.assert_scores([0.08, 0.5, 0.9])
        self.model.set_orthogonality_threshold_penalty(0.2)
        self.assert_scores([0.2, 0.5, 0.9])

    def test_zero_thresholds_disable_each_penalty(self):
        self.model.set_performance_penalty("On")
        self.model.set_orthogonality_threshold_penalty(0)
        self.model.set_elution_threshold_penalty(0)
        self.model.set_peak_capacity_threshold_penalty(0)
        self.assert_scores([0.5, 1.6 / 3, 1.3 / 3])
