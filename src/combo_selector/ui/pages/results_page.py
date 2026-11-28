"""Results page for ranking and visualizing orthogonality scores.

This module provides the ResultsPage class which handles:
- Computing custom orthogonality scores from selected metrics
- Ranking 2D combinations based on different criteria
- Visualizing score vs. peak capacity correlations
- Side-by-side comparison of up to 4 scores
- Custom filtering of results by combination type
- Progress tracking with circular progress bar overlay
"""
import sys
import logging

import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtCore import QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QDoubleSpinBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QMessageBox,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedLayout,
    QVBoxLayout,
    QWidget, QGridLayout,
)
from combo_selector import edition
from combo_selector.ui.config.table_color_config import COLOR_CONFIG_TABLE_FEASIBILITY, COLOR_CONFIG_FINAL_EVALUATION
from combo_selector.core.workers import UpdateTableResultsWorker
from combo_selector.ui.widgets.visualization_option_panel import VisualizationOptionsPanel,PlotState
from combo_selector.ui.widgets.info_panel import InfoPanel
from combo_selector.ui.widgets.flat_radio_grouped_button import FlatRadioGroupedButton
from combo_selector.ui.widgets.checkable_tree_list import CheckableTreeList
from combo_selector.ui.widgets.section_help_button import SectionHelpButton
from combo_selector.ui.widgets.circle_progress_bar import RoundProgressBar
from combo_selector.ui.widgets.custom_filter_dialog import CustomFilterDialog
from combo_selector.ui.widgets.custom_toolbar import CustomToolbar
from combo_selector.ui.widgets.line_widget import LineWidget
from combo_selector.ui.widgets.neumorphism import BoxShadow
from combo_selector.ui.widgets.plot_tile_selector import PlotTileSelector
from combo_selector.ui.widgets.style_table import StyledTable
from combo_selector.core.plot_utils import PlotUtils
from combo_selector.resource_utils import resource_path

# Dropdown arrow icon path
drop_down_icon_path = resource_path("icons/drop_down_arrow.png").replace("\\", "/")
# Checkbox icon paths
checked_icon_path = resource_path("icons/radio_checked.svg").replace("\\", "/")
unchecked_icon_path = resource_path("icons/radio_unchecked.svg").replace("\\", "/")

# Maps UI metric names to model data frame column names
UI_TO_MODEL_MAPPING = {
    "Suggested score": "suggested_score",
    "Computed score": "computed_score",
    "Convex hull relative area": "convex_hull",
    "Bin box counting": "bin_box_ratio",
    "Pearson Correlation": "pearson_r",
    "Spearman Correlation": "spearman_rho",
    "Kendall Correlation": "kendall_tau",
    "Asterisk equations": "asterisk_metrics",
    "NND Arithm mean": "nnd_arithmetic_mean",
    "NND Geom mean": "nnd_geom_mean",
    "NND Harm mean": "nnd_harm_mean",
    "NND mean": "nnd_mean",
    "%FIT": "percent_fit",
    "%BIN": "percent_bin",
    "Gilar-Watson method": "gilar-watson",
    "Modeling approach": "modeling_approach",
    "Conditional entropy": "conditional_entropy",
}
PEAK_RATE_STATUS = ['Suitable','Acceptable','Cautionary','Insufficient']
FEASABILITY = ['High','Moderate','Low']
FINAL_RECOMMENDATION = ['Highly recommended','Recommended','Use with caution','Not recommended']

class ResultsPage(QFrame):
    """Page for computing, ranking, and visualizing final results.

    Provides a comprehensive interface for:
    - Computing custom orthogonality scores from selected metrics
    - Choosing between suggested score vs. computed score
    - Ranking combinations by score or peak capacity
    - Comparing 1-4 scores side-by-side in scatter plots
    - Filtering results by combination type (custom filters)
    - Viewing final results in sortable/filterable table

    The page uses background threads to compute custom scores without
    freezing the UI, and displays progress with an animated circular bar.

    Attributes:
        model: Reference to the Orthogonality data model.
        thread pool (QThreadPool): Thread pool for background computations.
        om_selector_map (dict): Maps plot indices to selectors and axes.
        selected_score (str): Currently selected score name.
        selected_axe: Currently selected matplotlib axes.
        progress_overlay (QWidget): Transparent overlay showing progress bar.
    """
    filter_changed = Signal()

    def __init__(self, model=None):
        """Initialize the Results Page with controls and visualizations.

        Args:
            model: Orthogonality model instance containing computed metrics.

        Layout Structure:
            - Top section (side-by-side):
                - Left: Input panel (ranking, score calculation, comparison)
                - Right: Plot area (1-4 subplots for score comparisons)
            - Bottom section:
                - Results table with rankings
            - Overlay:
                - Circular progress bar during computations
        """

        super().__init__()


        self.not_filled = True

        # --- State & threading ---------------------------------------------
        self.threadpool = QThreadPool()
        self.selected_score = None
        self.model = model

        # --- Base frame & layout -------------------------------------------
        self.setFrameShape(QFrame.StyledPanel)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.main_widget = QWidget()
        self.main_layout = QVBoxLayout(self.main_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # === TOP AREA ======================================================
        top_frame = self._create_top_section()

        # === BOTTOM AREA: table ============================================
        table_frame = self._create_table_section()

        # === Progress overlay ==============================================
        self.progress_overlay = self._create_progress_overlay()

        # === Splitter & stacked layout =====================================
        self.main_splitter = QSplitter(Qt.Vertical, self)
        self.main_splitter.addWidget(top_frame)
        self.main_splitter.addWidget(table_frame)
        self.main_splitter.setSizes([486, 204])
        self.main_layout.addWidget(self.main_splitter)

        self.stack = QStackedLayout()
        self.stack.setStackingMode(QStackedLayout.StackingMode.StackAll)
        self.stack.addWidget(self.main_widget)
        self.stack.addWidget(self.progress_overlay)
        self.stack.setCurrentWidget(self.progress_overlay)

        self.base_layout = QVBoxLayout(self)
        self.base_layout.setContentsMargins(0, 0, 0, 0)
        self.base_layout.addLayout(self.stack)

        self.progress_overlay.setGeometry(self.stack.geometry())
        # self.progress_overlay.raise_()

        # Timer for animating progress during intensive computations
        self._progress_animation_timer = QTimer(self)
        self._progress_animation_timer.timeout.connect(self._animate_progress)
        self._current_metric = ""
        self._current_progress = 0
        self._animation_counter = 0

        # --- Signal connections --------------------------------------------
        # self.chrom_mode_filter_dialog.filter_regexp_changed.connect(self.filter_table)
        # self.peak_detection_status_filter_dialog.filter_regexp_changed.connect(self.filter_table)
        # self.complexity_filter_dialog.filter_regexp_changed.connect(self.filter_table)
        # self.compatibility_filter_dialog.filter_regexp_changed.connect(self.filter_table)
        # self.final_recommendation_filter_dialog.filter_regexp_changed.connect(self.filter_table)
        # self.select_ranking_type.currentTextChanged.connect(self.set_ranking_argument)
        self.orthogonality_assement_mode_button.buttonClicked.connect(
            self.set_use_suggested_om_score_flag
        )
        self.compute_score_btn.clicked.connect(self.start_om_computation)
        self.on_off_button.buttonClicked.connect(self.set_performance_penalty)
        self.use_in_score_group.buttonClicked.connect(self.set_use_criteria)
        self.orthogonality_threshold.editingFinished.connect(lambda: self.model.set_orthogonality_threshold_penalty(self.orthogonality_threshold.value()))
        self.elution_domain_threshold.editingFinished.connect(lambda: self.model.set_elution_threshold_penalty(self.elution_domain_threshold.value()))
        self.peak_capacity_threshold.editingFinished.connect(lambda: self.model.set_peak_capacity_threshold_penalty(self.peak_capacity_threshold.value()))
        self.apply_penalty_btn.clicked.connect(self.apply_performance_penalty)
        self.vizualation_settings_group.stateChanged.connect(self.plot_visualization_state_changed)

        self.orthogonality_table.filter_changed.connect(self.filter_table_changed)
        self.practical_feasibility_table.filter_changed.connect(self.filter_table_changed)
        self.seperational_potential_table.filter_changed.connect(self.filter_table_changed)
        self.final_recommendation_table.filter_changed.connect(self.filter_table_changed)
        if edition.is_internal_edition():
            self.old_approach_table.filter_changed.connect(self.filter_table_changed)

        # We use a lambda wrapper here because Matplotlib's 'mpl_connect' expects a function
        # reference that takes exactly one argument (the 'event' object).
        #
        # If we called 'self.plot_utils.on_pick(...)' directly, it would execute immediately
        # during setup instead of waiting for a click. The lambda delays execution and allows
        # us to pass both Matplotlib's 'event' and our custom 'subset' data simultaneously.
        self.cid = self.fig.canvas.mpl_connect(
            'pick_event',
            lambda event: self.plot_utils.on_pick(event)
        )

        # Connexion
        # self.cid = self.fig.canvas.mpl_connect(
        #     'motion_notify_event',
        #     lambda event: self.plot_utils.on_motion(event, subset=self.vizualation_settings_group.get_subset())
        # )

        # self.plot_tile_selector.plot_selected.connect(self.update_figure)
        # self.compare_number.currentTextChanged.connect(self.update_om_selector_state)

        # for index, data in self.om_selector_map.items():
        #     data["selector"].currentTextChanged.connect(
        #         lambda _, k=index: self.on_selector_changed(k)
        #     )

    def get_model(self):
        """Return the orthogonality data model.

        Returns:
            Orthogonality: The model instance shared with the main application.
        """
        return self.model

    def _create_top_section(self) -> QFrame:
        """Create the top section with input panel and plot area.

        Returns:
            QFrame: Configured top frame with input and plot sections.
        """
        top_frame = QFrame()
        top_frame_layout = QHBoxLayout(top_frame)
        top_frame_layout.setContentsMargins(30, 30, 30, 30)
        top_frame_layout.setSpacing(40)

        # Left: Input section
        input_section = self._create_input_panel()

        # Right: Plot section
        plot_frame = self._create_plot_panel()

        top_frame_layout.addWidget(input_section)
        top_frame_layout.addWidget(plot_frame)

        self.top_frame_shadow = BoxShadow()
        top_frame.setGraphicsEffect(self.top_frame_shadow)

        return top_frame

    def _create_input_panel(self) -> QFrame:
        """Create the left input panel with all controls.

        Returns:
            QFrame: Input section containing all control groups.
        """
        input_title = QLabel("Settings")
        input_title.setFixedHeight(40)
        input_title.setObjectName("TitleBar")
        input_title.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        input_title.setContentsMargins(10, 0, 0, 0)
        input_title.setStyleSheet("""
            background-color: #183881;
            color: white;
            font-weight:bold;
            font-size: 19px;
            border-top-left-radius: 10px;
            border-top-right-radius: 10px;
        """)

        user_input_scroll_area = QScrollArea()
        user_input_scroll_area.setFixedWidth(445)
        user_input_scroll_area.setWidgetResizable(True)
        user_input_scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        user_input_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        user_input_frame = QFrame()
        user_input_frame.setFixedWidth(445)
        user_input_frame_layout = QVBoxLayout(user_input_frame)
        user_input_frame_layout.setContentsMargins(20, 20, 20, 20)
        user_input_scroll_area.setWidget(user_input_frame)

        input_section = QFrame()
        input_section.setFixedWidth(445)
        input_layout = QVBoxLayout(input_section)
        input_layout.setSpacing(0)
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.addWidget(input_title)
        input_layout.addWidget(user_input_scroll_area)

        # Create control groups
        orthogonality_score_group = self._create_score_calculation_group()

        final_consensus_score_group = self._create_final_consensus_score_group()

        self.minimum_performance_penalty_group = self._create_performance_penalty_group()

        # ranking_selection_group = self._create_ranking_group()
        # vizualation_settings_group = self._create_visualization_settings_group()
        self.vizualation_settings_group = VisualizationOptionsPanel()
        self.vizualation_settings_group.setStyleSheet(self._get_group_stylesheet())

        user_input_frame_layout.addWidget(orthogonality_score_group)
        user_input_frame_layout.addSpacing(15)
        user_input_frame_layout.addWidget(final_consensus_score_group)
        user_input_frame_layout.addSpacing(15)
        user_input_frame_layout.addWidget(self.minimum_performance_penalty_group)
        user_input_frame_layout.addSpacing(15)
        user_input_frame_layout.addWidget(LineWidget("Horizontal"))
        user_input_frame_layout.addSpacing(20)
        # user_input_frame_layout.addWidget(ranking_selection_group)
        # user_input_frame_layout.addWidget(LineWidget("Horizontal"))
        # user_input_frame_layout.addWidget(orthogonality_compare_score_group)
        user_input_frame_layout.addWidget(self.vizualation_settings_group)
        user_input_frame_layout.addStretch()

        return input_section

    def _create_ranking_group(self) -> QGroupBox:
        """Create ranking selection group.

        Returns:
            QGroupBox: Group box with ranking type selector.
        """
        ranking_selection_group = QGroupBox("Ranking")
        ranking_selection_group.setStyleSheet(self._get_group_stylesheet())

        ranking_layout = QVBoxLayout()
        ranking_layout.setContentsMargins(5, 5, 5, 5)
        ranking_selection_group.setLayout(ranking_layout)

        ranking_layout.addWidget(QLabel("Ranking based on:"))
        self.select_ranking_type = QComboBox()
        self.select_ranking_type.addItems(
            ["Orthogonality score", "Practical 2D peak capacity","Heinisch inspired method"]
        )
        ranking_layout.addWidget(self.select_ranking_type)
        ranking_layout.addSpacing(20)

        return ranking_selection_group

    def _create_performance_penalty_group(self) -> QGroupBox:
        """Create minimum performance penalty group.

        Returns:
            QGroupBox: Group box with orthogonality threshold and apply "ON/OFF" button.
        """
        performance_penalty_group = QGroupBox("Minimum Performance Penalty ")
        performance_penalty_group.setStyleSheet(self._get_group_stylesheet())

        SectionHelpButton.for_group(
            performance_penalty_group,
            title="Performance penalty",
            markdown_path="markdown/performance_penalty.md",  # intentionally missing
        )

        performance_penalty_layout = QVBoxLayout()
        performance_penalty_layout.setContentsMargins(5, 5, 5, 5)

        performance_penalty_title_label = QLabel("Apply minimum performance penalty ")
        performance_penalty_title_label.setObjectName("sub-title")

        performance_penalty_label_layout = QHBoxLayout()
        performance_penalty_label_layout.addWidget(performance_penalty_title_label)
        performance_penalty_label_layout.addStretch()

        # Grouping panel (Recommendation + Feasibility)
        self.on_off_button = FlatRadioGroupedButton(title='',
                                                      items=["On", "Off"])

        # self._grouping_panel.setFixedWidth(200)
        # self._grouping_panel.buttonClicked.connect(self._on_grouping_toggled)

        self.threshold_widget = QWidget()
        # self.threshold_widget.setStyleSheet("""
        #         background-color: red;
        #         border-radius: 12px;
        #         """)

        size_policy = self.threshold_widget.sizePolicy()
        # size_policy.setRetainSizeWhenHidden(True)
        # self.threshold_widget.setSizePolicy(size_policy)
        form_layout = QFormLayout(self.threshold_widget)

        self.orthogonality_threshold = QDoubleSpinBox()
        self.orthogonality_threshold.setFixedWidth(73)
        self.orthogonality_threshold.setValue(0.50)
        self.orthogonality_threshold.setRange(0,1)

        self.elution_domain_threshold = QDoubleSpinBox()
        self.elution_domain_threshold.setFixedWidth(73)
        self.elution_domain_threshold.setValue(0.20)
        self.elution_domain_threshold.setRange(0,1)

        self.peak_capacity_threshold = QDoubleSpinBox()
        self.peak_capacity_threshold.setFixedWidth(73)
        self.peak_capacity_threshold.setValue(0.25)
        self.peak_capacity_threshold.setRange(0,1)

        # form_layout.addRow("Orthogonality threshold", self.orthogonality_threshold)
        # form_layout.addRow("Elution Domain threshold", self.elution_domain_threshold)
        # form_layout.addRow("Peak Capacity percentile", self.peak_capacity_threshold)

        text = (
            '<p style=\"line-height: 40%;\"> Prevent poor performance </p>'
            '<p style=\"line-height: 40%;\"> in one criterion from being </p>'
            '<p style=\"line-height: 40%;\"> fully compensated by high </p>'
            '<p> perfomance in another.</p>')

        info_panel = InfoPanel(text)
        info_panel.setFixedWidth(170)

        hlayout = QGridLayout()
        hlayout.addWidget(QLabel("Orthogonality threshold"), 0, 0)
        hlayout.addWidget(QLabel("Elution Domain threshold"), 1, 0)
        hlayout.addWidget(QLabel("Peak Capacity percentile"), 2, 0)
        hlayout.addWidget(self.orthogonality_threshold, 0, 1,1,1)
        hlayout.addWidget(self.elution_domain_threshold, 1, 1,1,1)
        hlayout.addWidget(self.peak_capacity_threshold, 2, 1,1,1)
        hlayout.addWidget(info_panel,0,2,3,4)
        hlayout.setColumnStretch(0, 3)
        hlayout.setColumnStretch(1, 1)
        hlayout.setSpacing(3)

        # hlayout.setContentsMargins(0, 0, 0, 0)
        # hlayout.addWidget(self.threshold_widget)
        # hlayout.setStretchFactor(form_layout,5)
        # hlayout.addWidget(info_panel)

        self.apply_penalty_btn = QPushButton("Apply")

        performance_penalty_layout.addLayout(performance_penalty_label_layout)
        performance_penalty_layout.addWidget(self.on_off_button)
        performance_penalty_layout.addLayout(hlayout)
        performance_penalty_layout.addWidget(self.apply_penalty_btn)

        performance_penalty_group.setLayout(performance_penalty_layout)

        return performance_penalty_group

    def _create_score_calculation_group(self) -> QGroupBox:
        """Create orthogonality score calculation group.

        Returns:
            QGroupBox: Group box with metric selection and compute button.
        """
        orthogonality_score_group = QGroupBox("Orthogonality Assessment")
        orthogonality_score_group.setStyleSheet(self._get_group_stylesheet())

        SectionHelpButton.for_group(
            orthogonality_score_group,
            title="Final Orthogonality assessment",
            markdown_path="markdown/final_assessment.md",  # intentionally missing
        )

        orthogonality_score_layout = QVBoxLayout()
        orthogonality_score_layout.setContentsMargins(5, 5, 5, 5)

        self.om_list = CheckableTreeList()
        self.om_list.setFixedHeight(175)

        choose_criteria_title_label = QLabel("Mode")


        self.orthogonality_assement_mode_button = FlatRadioGroupedButton(title='',
                                                    items=["Default ", "Custom"])

        text = (
            '<p style=\"line-height: 40%;\"> <strong>Default:</strong> Uses the rank based consensus approach (Borda) with 12</p>'
            '<p style=\"line-height: 40%;\">orhtogonality metrics grouped into complementary features.</p>' \
            '<p style=\"line-height: 40%;\"><strong>Custom:</strong> Select the orthogonality metrics and aggregation method</p>' \
            '<p>(mean, median or ranked-based) for the evaluation.</p>')

        info_panel = InfoPanel(text)

        self.use_mean = QRadioButton("Metric Mean")
        self.use_mean.setObjectName('Mean')
        self.use_mean.setChecked(True)
        self.use_median = QRadioButton("Metric  Median")
        self.use_median.setObjectName('Mean')

        self.mean_median_button_group = QButtonGroup()
        self.mean_median_button_group.addButton(self.use_mean)
        self.mean_median_button_group.addButton(self.use_median)
        self.mean_median_button_group.setExclusive(True)

        self.compute_customized_frame = QFrame()
        self.compute_customized_frame.setVisible(False)
        compute_customized_layout = QVBoxLayout(self.compute_customized_frame)
        compute_customized_layout.setContentsMargins(0, 0, 0, 0)
        compute_customized_layout.addWidget(QLabel("Computed OM list:"))
        compute_customized_layout.addWidget(self.om_list)
        compute_customized_layout.addWidget(QLabel("Aggregation Method:"))
        compute_customized_layout.addWidget(self.use_mean)
        compute_customized_layout.addWidget(self.use_median)
        # compute_customized_layout.addWidget(self.compute_score_btn)

        orthogonality_score_layout.addWidget(choose_criteria_title_label)
        orthogonality_score_layout.addWidget(self.orthogonality_assement_mode_button)
        orthogonality_score_layout.addWidget(info_panel)
        orthogonality_score_layout.addWidget(self.compute_customized_frame)

        orthogonality_score_group.setLayout(orthogonality_score_layout)

        return orthogonality_score_group

    def _create_final_consensus_score_group(self) -> QGroupBox:
        """Create orthogonality score calculation group.

        Returns:
            QGroupBox: Group box with metric selection and compute button.
        """
        final_consensus_score_group = QGroupBox("Final Consensus Score")
        final_consensus_score_group.setStyleSheet(self._get_group_stylesheet())

        SectionHelpButton.for_group(
            final_consensus_score_group,
            title="Final Orthogonality assessment",
            markdown_path="markdown/final_assessment.md",  # intentionally missing
        )

        final_consensus_score_layout = QVBoxLayout()
        # final_consensus_score_layout.setContentsMargins(0, 0, 0, 0)

        self.compute_score_btn = QPushButton("Compute Score")

        include_in_score_label = QLabel("Inclune in final score:")


        text = (
            '<p style=\"line-height: 40%;\"> Combine the selected analytical criteria, after transformation to a</p>'
            '<p>common 0-1 utility scale, to rank 2D combinations.</p>')

        info_panel = InfoPanel(text)

        self.use_orthogonality = QRadioButton("Orthogonality")
        # self.use_orthogonality.setDisabled(True)
        self.use_orthogonality.setObjectName('orthogonality')
        self.use_orthogonality.setChecked(True)
        self.use_elution_doamin = QRadioButton("Elution Doamin")
        self.use_elution_doamin.setChecked(True)
        self.use_elution_doamin.setObjectName('elution_domain')
        self.use_peak_capacity = QRadioButton("Peak Capacity")
        self.use_peak_capacity.setChecked(True)
        self.use_peak_capacity.setObjectName('peak_capacity')


        hlayout = QHBoxLayout()
        frame = QFrame(self)
        frame.setStyleSheet("""
                background-color: white;
                border-radius: 12px;
                """)
        frame.setLayout(hlayout)
        # hlayout.setContentsMargins(0, 0, 0, 0)
        hlayout.addWidget(self.use_orthogonality)
        hlayout.addWidget(self.use_elution_doamin)
        hlayout.addWidget(self.use_peak_capacity)


        self.use_in_score_group = QButtonGroup()
        self.use_in_score_group.addButton(self.use_orthogonality)
        self.use_in_score_group.addButton(self.use_elution_doamin)
        self.use_in_score_group.addButton(self.use_peak_capacity)
        self.use_in_score_group.setExclusive(False)

        final_consensus_score_layout.addWidget(include_in_score_label)
        final_consensus_score_layout.addWidget(frame)
        final_consensus_score_layout.addWidget(info_panel)
        final_consensus_score_layout.addWidget(self.compute_score_btn)

        final_consensus_score_group.setLayout(final_consensus_score_layout)

        return final_consensus_score_group


    def _create_visualization_settings_group(self) -> QGroupBox:
        """Create plot selection group with tile-style plot selector.

        Returns:
            QGroupBox: Group box with plot tile selector.
        """
        vizualation_settings_group = QGroupBox("Visualization Options")
        vizualation_settings_group.setStyleSheet(self._get_group_stylesheet())
        vizualation_settings_layout = QVBoxLayout()

        self.coverage_vs_distribution_button = QRadioButton("Coverage vs Distribution")
        self.coverage_vs_distribution_button.setChecked(True)
        self.peak_vs_selectivity_button = QRadioButton("Peak Capacity vs Selectivity")
        self.suggested_rank_vs_peak_detection_button = QRadioButton("Final Rank vs Peak Detection Rate")
        self.top_ranked_combination_button = QRadioButton("Top Ranked combination")
        self.top_ranked_combination_button.setChecked(False)

        self.vizualation_settings_button_group = QButtonGroup()
        self.vizualation_settings_button_group.addButton(self.coverage_vs_distribution_button)
        self.vizualation_settings_button_group.addButton(self.peak_vs_selectivity_button)
        self.vizualation_settings_button_group.addButton(self.suggested_rank_vs_peak_detection_button)
        self.vizualation_settings_button_group.addButton(self.top_ranked_combination_button)
        self.vizualation_settings_button_group.setExclusive(True)

        self.top_10_button = QRadioButton("10")
        self.top_10_button.setObjectName('10')
        self.top_20_button = QRadioButton("20")
        self.top_20_button.setObjectName('20')
        self.top_20_button.setChecked(True)
        self.top_50_button = QRadioButton("50")
        self.top_50_button.setObjectName('50')
        self.all_button = QRadioButton("All")
        self.all_button.setObjectName('all')

        self.top_number_button_group = QButtonGroup()
        self.top_number_button_group.addButton(self.top_10_button)
        self.top_number_button_group.addButton(self.top_20_button)
        self.top_number_button_group.addButton(self.top_50_button)
        self.top_number_button_group.addButton(self.all_button)
        self.top_number_button_group.setExclusive(True)

        self.plot_tile_selector = PlotTileSelector()
        vizualation_settings_layout.addWidget(self.plot_tile_selector)

        vizualation_settings_group.setLayout(vizualation_settings_layout)

        return vizualation_settings_group

    def _create_plot_panel(self) -> QFrame:
        """Create the right plot panel for result visualization.

        Returns:
            QFrame: Plot frame containing toolbar and canvas.
        """
        plot_frame = QFrame()
        plot_frame.setStyleSheet("""
            background-color: #e7e7e7;
            border-top-left-radius: 10px;
            border-top-right-radius: 10px;
        """)
        plot_frame_layout = QVBoxLayout(plot_frame)
        plot_frame_layout.setContentsMargins(0, 0, 0, 0)

        plot_title = QLabel("Result Visualization")
        plot_title.setFixedHeight(40)
        plot_title.setObjectName("TitleBar")
        plot_title.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        plot_title.setContentsMargins(10, 0, 0, 0)
        plot_title.setStyleSheet("""
            background-color: #183881;
            color: white;
            font-weight:bold;
            font-size: 19px;
            padding: 6px 12px;
            border-top-left-radius: 10px;
            border-top-right-radius: 10px;
        """)

        self.fig = Figure(figsize=(10, 6))
        self.canvas = FigureCanvas(self.fig)
        self.toolbar = CustomToolbar(self.canvas)
        self.plot_utils = PlotUtils(fig=self.fig,model=self.model)

        self.plot_dispatch = {
            "Orthogonality Space": (
                self.plot_utils.plot_orthogonality_space,
                lambda s: {"subset": s.subset}
            ),
            "Metric Removal Impact On Orthogonality Rank": (
                self.plot_utils.plot_metric_removal_impact,
                lambda s: {}
            ),
            "Metric Removal Impact On Practical Peak Capacity Rank": (
                self.plot_utils.plot_metric_removal_impact_old,
                lambda s: {}
            ),
            "Multi-Criteria Space": (
                self.plot_utils.plot_multi_criteria_space,   # adapt to actual method name
                lambda s: {"subset": s.subset, "axis_scale": s.axis_scale}
            ),
            "Chromatographic Mode Performance": (
                self.plot_utils.plot_chroma_mode_performance,
                lambda s: {"type": s.type, "view": s.view, "criteria": s.criteria}
            ),
            "Recommendation Distribution": (
                self.plot_utils.plot_recommendation_distribution,
                lambda s: {"grouping": s.grouping}
            ),
            "Feasibility Profile": (
                self.plot_utils.plot_feasibility_profile,
                lambda s: {"axis_scale": s.axis_scale, "grouping": s.grouping,"chrom_mode": s.chrom_mode}
            ),
            "Final Rank vs Recommendation": (
                self.plot_utils.plot_final_rank_by_recommendation_class,
                lambda s: {"recommendation": s.recommendation}
            ),

            "Final Rank Shift Scatter": (
                self.plot_utils.plot_rank_shift_scatter,
                lambda s: {}
            ),

            "Final Rank Shift Distribution": (
                self.plot_utils.plot_rank_shift_distribution,
                lambda s: {}
            ),

            "Rank Shift by Combination": (
                self.plot_utils.plot_rank_shift_by_combination,
                lambda s: {"subset": s.subset}
            ),

            "Top Rank Overlap": (
                self.plot_utils.plot_top_rank_overlap,
                lambda s: {}
            ),

            "Practical Peak Capacity Rank vs Final Consensus Rank": (
                self.plot_utils.plot_peak_capacity_vs_final_consensus_utility,
                lambda s: {}
            ),

            "Detected Compound Mode Distribution": (
                self.plot_utils.plot_detected_compound_by_chrom_mode,
                lambda s: {}
            ),

            "Detected Compound Combination Mode Distribution": (
                self.plot_utils.plot_detected_compound_by_combination_combination_chrom_mode,
                lambda s: {}
            ),

            "Metric Agreement Combination Mode Distribution": (
                self.plot_utils.plot_metric_agreement_by_combination_combination_chrom_mode,
                lambda s: {}
            )


        }

        plot_frame_layout.addWidget(plot_title)
        plot_frame_layout.addWidget(self.toolbar)
        plot_frame_layout.addWidget(self.canvas)

        return plot_frame

    def _create_table_section(self) -> QWidget:
        """Create the bottom table section for results display.

        Returns:
            QWidget: Table frame containing styled results table.
        """
        table_frame = QWidget()
        table_frame_layout = QHBoxLayout(table_frame)
        table_frame_layout.setContentsMargins(20, 20, 20, 20)

        self.styled_table = StyledTable(title="Evaluation Results",has_tab=True,enable_decoration=True)
        self.styled_table.selectionChanged.connect(lambda: print(f"Styled Table Selected {len(self.styled_table.get_selected_rows())} row(s)"))


        self.styled_table.add_title_bar_info_button(markdown_path="markdown/evaluation_results_table.md")
        self.styled_table.add_sheet(sheet_name='Orthogonality',
                                    value_format= {3:".1f",4:".2f",5:".2f",6:".2f"} if edition.is_internal_edition() else {3:".1f",4:".2f"})
        self.styled_table.add_sheet(value_format=".2f",
                                    color_config=COLOR_CONFIG_TABLE_FEASIBILITY,
                                    bold_columns=[3,4,6],
                                    sheet_name='Practical Feasibility',
                                    enable_decoration = True)
        self.styled_table.add_sheet(sheet_name='Separation Potential',value_format=".2f")
        self.styled_table.add_sheet(value_format={3:".2f",4:".2f",5:".2f",6:".2f",7:".1f"},
                                    color_config=COLOR_CONFIG_FINAL_EVALUATION,
                                    bold_columns=[8,9],
                                    sheet_name='Final Evaluation',
                                    enable_decoration = True,
                                    has_tooltip = True)

        if edition.is_internal_edition():
            self.styled_table.add_sheet(value_format={3:".2f",4:".1f",5:".2f",6:".1f"},
                                        sheet_name='Old Approach',
                                        enable_decoration = False,
                                        has_tooltip = False)

        self.orthogonality_table = self.styled_table.get_table_from_sheet(sheet_name='Orthogonality')
        self.orthogonality_table.selectionChanged.connect(self.show_combination_plot_pop_up)

        self.chrom_mode_filter_dialog = CustomFilterDialog(parent=self,filter_name='Chromatographic Mode', filter_column=[2])
        self.peak_detection_status_filter_dialog = CustomFilterDialog(parent=self,filter_name="Peak Detection Rate Status", filter_column=[6,9])
        self.complexity_filter_dialog = CustomFilterDialog(parent=self,filter_name='Complexity', filter_column=[3])
        self.compatibility_filter_dialog = CustomFilterDialog(parent=self,filter_name='Compatibility', filter_column=[4])
        self.final_recommendation_filter_dialog = CustomFilterDialog(parent=self,filter_name='Final Recommendation', filter_column=[8])

        self.orthogonality_table.add_header_button(
            column=2, tooltip="Custom filter", widget_to_show=self.chrom_mode_filter_dialog
        )

        if edition.is_internal_edition():

            self.orthogonality_table.add_help_button(column=3, title="Orthogonality Rank",markdown_path="markdown/orthogonality_rank.md")
            self.orthogonality_table.add_help_button(column=4,title="Coverage Score",markdown_path="markdown/coverage_score.md")
            self.orthogonality_table.add_help_button(column=5,title="Distribution Score",markdown_path="markdown/distribution_score.md")
            self.orthogonality_table.add_help_button(column=6,title="Orthogonality Utility",markdown_path="markdown/orthogonality_utility.md")
            self.orthogonality_table.add_help_button(column=7,title="Metric Group Agreement",markdown_path="markdown/metric_group_agreement.md")
            # self.orthogonality_table.add_help_button(column=7,title="Outlier Flag",markdown_path="markdown/outlier_flag.md")
            self.orthogonality_table.set_header_label(
                [
                    "Combination #",
                    "2D Combination",
                    "Chromatographic Mode",
                    "Orthogonality Rank",
                    "Coverage Score",
                    "Distribution Score",
                    "Orthogonality Utility",
                    "Metric Group Agreement"
                ])
        else:
            self.orthogonality_table.add_help_button(column=3,title="Orthogonality Rank",markdown_path="markdown/orthogonality_rank.md")
            self.orthogonality_table.add_help_button(column=4,title="Orthogonality Utility",markdown_path="markdown/orthogonality_utility.md")
            self.orthogonality_table.add_help_button(column=5,title="Metric Agreement",markdown_path="markdown/metric_group_agreement.md")
            # self.orthogonality_table.add_help_button(column=7,title="Outlier Flag",markdown_path="markdown/outlier_flag.md")
            self.orthogonality_table.set_header_label(
                [
                    "Combination #",
                    "2D Combination",
                    "Chromatographic Mode",
                    "Orthogonality Rank",
                    "Orthogonality Utility",
                    "Metric Group Agreement"
                ])


        self.practical_feasibility_table = self.styled_table.get_table_from_sheet(sheet_name='Practical Feasibility')
        self.practical_feasibility_table.selectionChanged.connect(self.show_combination_plot_pop_up)
        self.practical_feasibility_table.add_header_button(column=2, tooltip="Chromatographic Mode filter", widget_to_show=self.chrom_mode_filter_dialog)
        self.practical_feasibility_table.add_header_button(column=3, tooltip="Complexity filter", widget_to_show=self.complexity_filter_dialog)
        self.practical_feasibility_table.add_help_button(column=3,title="Complexity",markdown_path="markdown/complexity.md")
        self.practical_feasibility_table.add_header_button(column=4, tooltip="Compatibility filter", widget_to_show=self.compatibility_filter_dialog)
        self.practical_feasibility_table.add_help_button(column=4,title="Compatibility",markdown_path="markdown/compatibility.md")
        self.practical_feasibility_table.add_help_button(column=5,title="Peak Detection Rate (%)",markdown_path="markdown/peak_detection_rate.md")
        self.practical_feasibility_table.add_header_button(column=6, tooltip="Peak Detection Status filter", widget_to_show=self.peak_detection_status_filter_dialog)
        self.practical_feasibility_table.add_help_button(column=6,title="Peak Detection Status",markdown_path="markdown/peak_detection_status.md")
        self.practical_feasibility_table.set_header_label(
            [
                "Combination #",
                "2D Combination",
                "Chromatographic Mode",
                "Complexity",
                "Compatibility",
                "Peak Detection Rate (%)",
                "Peak Detection Status",
            ])

        self.seperational_potential_table = self.styled_table.get_table_from_sheet(sheet_name='Separation Potential')
        self.seperational_potential_table.selectionChanged.connect(self.show_combination_plot_pop_up)
        self.seperational_potential_table.add_header_button(column=2, tooltip="Custom filter",
                                                           widget_to_show=self.chrom_mode_filter_dialog)
        self.seperational_potential_table.add_help_button(column=3, title="Hypothetical 2D Peak Capacity",markdown_path="markdown/hypothetical_peak_capacity.md")
        self.seperational_potential_table.add_help_button(column=4, title="Elution Domain (%)",markdown_path="markdown/elution_domain.md")
        self.seperational_potential_table.set_header_label(
            [
                "Combination #",
                "2D Combination",
                "Chromatographic Mode",
                "Hypothetical 2D Peak Capacity",
                "Elution Domain (%)",
            ])

        self.final_recommendation_table = self.styled_table.get_table_from_sheet(sheet_name='Final Evaluation')
        self.final_recommendation_table.selectionChanged.connect(self.show_combination_plot_pop_up)
        self.final_recommendation_table.add_header_button(column=2, tooltip="Custom filter",
                                                           widget_to_show=self.chrom_mode_filter_dialog)
        self.final_recommendation_table.add_help_button(column=3, title="Orthogonality Utility",
                                                          markdown_path="markdown/orthogonality_utility.md")
        self.final_recommendation_table.add_help_button(column=4, title="Peak Capacity Utility",
                                                          markdown_path="markdown/peak_capacity_utility.md")
        self.final_recommendation_table.add_help_button(column=5, title="Elution Domain Utility",
                                                          markdown_path="markdown/elution_domain_utility.md")
        self.final_recommendation_table.add_help_button(column=6, title="Final Consensus Score",
                                                          markdown_path="markdown/final_consensus_score.md")

        self.final_recommendation_table.add_help_button(column=7, title="Final Consensus Rank",
                                                          markdown_path="markdown/final_rank_utility.md")


        self.final_recommendation_table.add_header_button(column=8, tooltip="Final Recommendation filter", widget_to_show=self.final_recommendation_filter_dialog)
        self.final_recommendation_table.add_help_button(column=8, title="Final Recommendation",
                                                          markdown_path="markdown/final_recommendation.md")

        self.final_recommendation_table.add_help_button(column=9, title="Criterion Highlight",
                                                          markdown_path="markdown/criterion_highlight.md")

        self.final_recommendation_table.set_header_label(
            [
                "Combination #",
                "2D Combination",
                "Chromatographic Mode",
                "Orthogonality Utility",
                "Peak Capacity Utility",
                "Elution Domain Utility",
                "Final Consensus Score",
                "Final Consensus Rank",
                "Final Recommendation",
                "FLAG"
            ])

        if edition.is_internal_edition():
            self.old_approach_table = self.styled_table.get_table_from_sheet(sheet_name='Old Approach')
            self.old_approach_table.selectionChanged.connect(self.show_combination_plot_pop_up)
            self.old_approach_table.add_header_button(column=2, tooltip="Custom filter",
                                                               widget_to_show=self.chrom_mode_filter_dialog)

            self.old_approach_table.set_header_label(
                [
                    "Combination #",
                    "2D Combination",
                    "Chromatographic Mode",
                    "Suggested Orthogonality Score",
                    "Suggested Orthogonality Rank",
                    "Practical Peak Capacity",
                    "Practical Peak Capacity Rank",
                ])

        table_frame_layout.addWidget(self.styled_table)

        self.table_frame_shadow = BoxShadow()
        self.styled_table.setGraphicsEffect(self.table_frame_shadow)

        return table_frame

    def _create_progress_overlay(self) -> QWidget:
        """Create the modal progress bar overlay widget with status label.

        Returns:
            QWidget: Modal semi-transparent overlay with circular progress bar and status.
        """
        self.progress_bar = RoundProgressBar()
        self.progress_bar.rpb_setBarStyle("Pizza")

        # Add status label
        self.progress_status_label = QLabel("")
        self.progress_status_label.setStyleSheet("""
            QLabel {
                color: #183881;
                font-size: 16px;
                font-weight: bold;
                background-color: transparent;
            }
        """)
        self.progress_status_label.setAlignment(Qt.AlignCenter)

        progress_overlay = QWidget(self)
        # Modal - blocks user interaction (do not set WA_TransparentForMouseEvents)
        progress_overlay.setStyleSheet("background-color: rgba(247, 249, 252, 230);")
        progress_overlay.hide()  # Start hidden

        overlay_layout = QVBoxLayout(progress_overlay)
        overlay_layout.setContentsMargins(0, 0, 0, 0)
        overlay_layout.addStretch()
        overlay_layout.addWidget(self.progress_bar, alignment=Qt.AlignCenter)
        overlay_layout.addSpacing(20)
        overlay_layout.addWidget(self.progress_status_label, alignment=Qt.AlignCenter)
        overlay_layout.addStretch()

        return progress_overlay

    def _get_group_stylesheet(self) -> str:
        """Get the standard group box stylesheet.

        Returns:
            str: QSS stylesheet string for group boxes.
        """
        return f"""
            QGroupBox {{
                font-size: 14px;
                font-weight: bold;
                background-color: #e7e7e7;
                color: #154E9D;
                border: 1px solid #d0d4da;
                border-radius: 12px;
                margin-top: 25px;
            }}
            QPushButton {{
                background-color: #d5dcf9;
                color: #2C3346;
                border: none;
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: 500;
            }}
            QPushButton:hover {{ background-color: #bcc8f5; }}
            QPushButton:pressed {{ background-color: #8fa3ef; }}
            QPushButton:disabled {{ 
                background-color: #E5E9F5;
                color: #FFFFFF;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 0px;
                margin-top: -8px;
            }}
            QLabel {{
                background-color: transparent;
                color: #2C3E50;
                font-family: "Segoe UI";
                font-weight: bold;
            }}
            QRadioButton, QCheckBox {{
                background-color: transparent;
                color: #2C3E50;
                font-family: "Segoe UI";
                font-weight: bold;
            }}
            QRadioButton::indicator:unchecked {{
                image: url("{unchecked_icon_path}");
            }}
            QRadioButton::indicator:checked {{
                image: url("{checked_icon_path}");
            }}
            QComboBox:hover {{ border: 1px solid #a6b2c0; }}
            QComboBox::drop-down {{ border:none; }}
            QComboBox::down-arrow {{ image: url("{drop_down_icon_path}"); }}
        """

    def add_dataset_selector(self, label_text: str, combobox: QComboBox) -> None:
        """Add a labeled combo box to the score selection layout.

        Args:
            label_text (str): Label text for the combo box.
            combobox (QComboBox): The combo box widget to add.
        """
        container = QVBoxLayout()
        container.setSpacing(2)
        container.addWidget(QLabel(label_text))
        container.addWidget(combobox)
        self.om_selection_layout.addLayout(container)

    def resizeEvent(self, event) -> None:
        """Keep progress overlay synchronized with window size.

        Args:
            event: Resize event from Qt.
        """
        super().resizeEvent(event)
        self.progress_overlay.setGeometry(self.stack.geometry())

    # ==========================================================================
    # Page Initialization
    # ==========================================================================

    def init_page(self, om_list: list) -> None:
        """Initialize the page with computed metrics.

        Only performs UI setup (populates the metric checklist).  Score
        computation must be started explicitly by the caller (e.g. via
        ``compute_score()``) after this method returns, so that exactly one
        background worker is launched and there is no race condition on
        ``orthogonality_result_df``.

        Args:
            om_list (list): List of computed orthogonality metric names.

        Side Effects:
            - Updates metric list in checklist
        """
        logging.debug("Running ResultsPage: update_orthogonality_metric_list")
        self.update_orthogonality_metric_list(om_list)

        # initialization of the flag used to populate filter dialog item
        self.not_filled = True

    def update_orthogonality_metric_list(self, om_list: list) -> None:
        """Update the metric checklist with available metrics.

        Args:
            om_list (list): List of metric names to display.

        Side Effects:
            - Clears and repopulates om_list widget
            - Blocks signals during update
        """
        self.om_list.blockSignals(True)
        self.om_list.clear()
        self.om_list.add_items(om_list)
        self.om_list.blockSignals(False)

    def populate_om_score_selector(self) -> None:
        """Populate score selectors with available scores.

        Side Effects:
            - Updates all score selector combo boxes
            - Includes suggested, computed, and individual metric scores
        """
        om_list = self.om_list.get_items()
        om_score_list = ["Suggested score", "Computed score"] + om_list

        for data in self.om_selector_map.values():
            om_score_selector = data["selector"]
            om_score_selector.blockSignals(True)
            om_score_selector.clear()
            om_score_selector.addItems(om_score_list)
            om_score_selector.blockSignals(False)

    # ==========================================================================
    # Score Computation
    # ==========================================================================
    def start_om_computation(self) -> None:
        """Start custom orthogonality score computation in background thread.

        Side Effects:
            - Creates worker thread
            - Connects progress and finished signals
            - Starts computation in thread pool
            - Updates results when complete
        """
        computed_score_dic = {'metric_list':self.om_list.get_checked_items(),
                              'aggregation_method':self.mean_median_button_group.checkedButton().objectName(),
                              'score_used': self.orthogonality_assement_mode_button.currentText()}

        self.model.set_computed_score_dict(computed_score_dic)

        worker = UpdateTableResultsWorker(self)
        worker.signals.progress.connect(self.handle_progress_update)
        worker.signals.finished.connect(self.handle_finished)
        worker.signals.error.connect(self.handle_worker_error)
        self.threadpool.start(worker)

    def compute_score(self) -> None:
        """Compute custom score from checked metrics.

        Delegates to the background worker so the heavy computation does not
        block the UI thread.

        Side Effects:
            - Computes weighted score from selected metrics in a background thread
            - Updates practical 2D peak capacity
            - Recreates results table
        """
        self.start_om_computation()

    def handle_progress_update(self, value: int, operation: str = "") -> None:
        """Update progress bar during computation.

        Args:
            value (int): Progress percentage (0-100).

        Side Effects:
            - Shows/hides progress overlay
            - Updates progress bar value
            - Forces UI repaint
        """
        # Update status message
        if value < 100:

            # Ensure overlay is visible during progress updates
            if not self.progress_overlay.isVisible():
                self.progress_overlay.setGeometry(self.rect())
                self.progress_overlay.raise_()
                self.progress_overlay.show()

            self._current_progress = value
            self._current_operation = operation or "Updating results"
            self.progress_bar.rpb_setValue(value)

            # Update status message
            # Start animation timer (updates every 500ms)
            if not self._progress_animation_timer.isActive():
                self._animation_counter = 0
                self._progress_animation_timer.start(500)  # Update every 500ms

            self._update_loading_message()

        else:
            # Stop animation when complete
            self._progress_animation_timer.stop()

        self.progress_bar.repaint()
        QApplication.processEvents()

    def _animate_progress(self) -> None:
        """Called by timer to animate progress message for intensive computations."""
        self._animation_counter += 1
        self._update_loading_message()

    def _update_loading_message(self) -> None:
        """Update the %FIT progress message with animation."""
        # Animated dots
        dots = "." * (self._animation_counter % 4)
        operation = getattr(self, "_current_operation", "Updating results")
        self.progress_status_label.setText(f"{operation}{dots} {self._current_progress}%")

    def handle_finished(self) -> None:
        """Handle computation completion.

        Side Effects:
            - Sets progress to 100%
            - Schedules overlay hide after a short completion delay
            - Updates results table
        """
        logging.info("Computation done")
        self.progress_bar.rpb_setValue(100)
        self.progress_bar.repaint()
        QTimer.singleShot(200, self.hide_progress_overlay)

        self.update_results_table_view()

        self.plot_utils.set_orthogonality_data(self.model.get_orthogonality_dict())
        data = self.model.get_orthogonality_result_df()

        if not data.empty:
            self.plot_utils.set_orthogonality_result_data(data)

        self.vizualation_settings_group.set_chrom_mode_item(["All mode"]+self.model.get_chromatographic_mode_list())
        self.vizualation_settings_group._emit_state()

    def handle_worker_error(self, message: str) -> None:
        """Show a user-facing error when result recomputation fails."""
        self._progress_animation_timer.stop()
        self.hide_progress_overlay()
        QMessageBox.critical(
            self,
            "Error",
            f"Failed to update ranking results:\n{message}",
        )

    def hide_progress_overlay(self) -> None:
        """Hide the progress overlay and return to main view."""
        self.progress_overlay.hide()
        self.stack.setCurrentWidget(self.main_widget)

    # ==========================================================================
    # Plot Layout & Visualization
    # ==========================================================================

    def update_om_selector_state(self) -> None:
        """Enable/disable score selectors based on comparison number.

        Side Effects:
            - Enables/disables selector combo boxes
            - Updates plot layout
            - Triggers plot updates for active selectors
        """

        number_of_selectors = int(self.compare_number.currentText())

        for i, selector in enumerate(self.om_selector_list):
            selector.setDisabled(i >= number_of_selectors)

        self.update_plot_layout()

        for i in range(number_of_selectors):
            self.handle_selector_change(str(i), emit_plot=False)

    def update_plot_layout(self) -> None:
        """Reconfigure plot layout based on number of comparisons.

        Creates 1-4 subplots depending on comparison number.

        Side Effects:
            - Clears existing figure
            - Creates new subplots
            - Resets scatter collections
            - Updates om_selector_map
        """
        number_of_selectors = self.compare_number.currentText()
        plot_key = number_of_selectors + "PLOT"

        plot_layout_map = {
            "1PLOT": [111, None, None, None],
            "2PLOT": [121, 122, None, None],
            # "3PLOT": [221, 222, 223, None],
            # "4PLOT": [221, 222, 223, 224],
        }

        layout_list = plot_layout_map[plot_key]
        self.fig.clear()

        for i, layout in enumerate(layout_list):
            index = str(i)
            if layout is not None:
                axe = self.fig.add_subplot(layout)
                self.fig.subplots_adjust(wspace=0.5, hspace=0.5)
                axe.set_box_aspect(1)
                self.draw_figure()

                self.om_selector_map[index]["axe"] = axe
                self.om_selector_map[index]["filtered_scatter_point"] = {}
            else:
                self.om_selector_map[index]["axe"] = None
                self.om_selector_map[index]["filtered_scatter_point"] = None

    def handle_selector_change(self, index: str, emit_plot: bool = True) -> None:
        """Handle score selector change.

        Args:
            index (str): Index of the changed selector ("0"-"3").
            emit_plot (bool): Whether to trigger plot update.

        Side Effects:
            - Updates selected score and axes
            - Plots if emit_plot is True
        """
        selector = self.om_selector_map[index]["selector"]
        self.selected_score = selector.currentText()
        self.selected_axe = self.om_selector_map[index]["axe"]
        self.selected_filtered_scatter_point = self.om_selector_map[index][
            "scatter_collection"
        ]

        self.plot_utils.set_axe(self.selected_axe)
        self.plot_utils.set_scatter_collection(self.selected_filtered_scatter_point)

        if self.selected_axe and self.selected_score and emit_plot:
            logging.debug(
                f"Plot OM vs 2D for index {index} with score {self.selected_score}"
            )
            self.update_figure()

    def draw_figure(self) -> None:
        """Redraw the matplotlib figure canvas."""
        self.fig.canvas.draw()
        self.fig.canvas.flush_events()

    def set_performance_penalty(self):
        """Set performance penalty."""

        penalty = self.on_off_button.currentText()
        show_threshold = penalty == 'On'

        group_box = self.threshold_widget.parentWidget()
        group_box.setUpdatesEnabled(False)
        self.threshold_widget.setVisible(show_threshold)
        group_box.setUpdatesEnabled(True)

        self.model.set_performance_penalty(penalty)

    def set_use_criteria(self):
        """Set performance penalty."""

        criteria = [button.objectName() for button in self.use_in_score_group.buttons() if button.isChecked()]


        self.model.set_use_criteria(criteria)

    def apply_performance_penalty(self):
        """Apply performance penalty."""
        self.model.compute_final_results()
        self.progress_overlay.setGeometry(self.rect())
        self.progress_overlay.raise_()
        self.progress_overlay.show()
        self.handle_progress_update(80)
        self.model.compute_final_results()
        self.handle_finished()

    def plot_visualization_state_changed(self, state = PlotState()):
        """Plot visualization state changed."""
        fn, get_kwargs = self.plot_dispatch[state.plot]
        fn(**get_kwargs(state))

    def update_figure(self, plot_key: str = 'Multi Criteria Space') -> None:
        """Dispatch to the plotting function for *plot_key*.

        Args:
            plot_key (str): One of the keys in :attr:`plot_functions_map`.
        """
        plot_fn = self.plot_functions_map.get(plot_key)
        if plot_fn is not None:
            plot_fn()

    def show_combination_plot_pop_up(self,table):
        """Show combination plot pop up."""
        selected_rows = table.get_selected_rows()
        if not selected_rows:
            return
        data = selected_rows[0].data()

        self.plot_utils.show_combination_plot_dialog(number=data)

    # ==========================================================================
    # Ranking & Filtering
    # ==========================================================================

    def set_ranking_argument(self) -> None:
        """Update ranking criterion and refresh table.

        Side Effects:
            - Sets ranking argument in model
            - Updates results table
        """
        ranking_argument = self.select_ranking_type.currentText()
        self.model.set_orthogonality_ranking_argument(ranking_argument)
        self.update_results_table_view()

    def set_use_suggested_om_score_flag(self) -> None:
        """Toggle between suggested and computed score.

        Side Effects:
            - Sets suggested score flag in model
            - Recomputes practical 2D peak capacity
            - Recreates results table
            - Updates table display
        """

        if self.orthogonality_assement_mode_button.currentText() in 'Custom':
            self.compute_customized_frame.setVisible(True)
        else:
            self.compute_customized_frame.setVisible(False)

    def update_results_table_view(self) -> None:
        """Update the results table with latest data.

        Side Effects:
            - Fetches results dataframe from model
            - Loads data asynchronously into table
            - Sets up sorting/filtering proxy
        """
        # data = self.model.get_orthogonality_result_df()
        data = self.model.get_orthogonality_table()
        if not data.empty:
            self.orthogonality_table.async_set_table_data(data)
            self.orthogonality_table.set_table_proxy()

        data = self.model.get_practical_feasibility_table()
        if not data.empty:
            self.practical_feasibility_table.async_set_table_data(data)
            self.practical_feasibility_table.set_table_proxy()

        data = self.model.get_separational_potential_table()
        if not data.empty:
            self.seperational_potential_table.async_set_table_data(data)
            self.seperational_potential_table.set_table_proxy()

        data = self.model.get_final_recommendation_table()
        result_df = self.model.get_orthogonality_result_df()
        if not data.empty:
            self.final_recommendation_table.async_set_table_data(data)
            self.final_recommendation_table.set_table_proxy()
        if not result_df.empty and 'Final Recommendation tooltip' in result_df.columns:
            tooltip = result_df['Final Recommendation tooltip']
            self.final_recommendation_table.set_tooltip_config({8: tooltip})

        if edition.is_internal_edition():
            data = self.model.get_old_approach_table()
            if not data.empty:
                self.old_approach_table.async_set_table_data(data)
                self.old_approach_table.set_table_proxy()

        if self.not_filled:
            unique_mode = self.model.get_chromatographic_mode_list()
            self.chrom_mode_filter_dialog.build_filter_list(unique_mode)
            self.peak_detection_status_filter_dialog.build_filter_list(PEAK_RATE_STATUS)
            self.complexity_filter_dialog.build_filter_list(FEASABILITY)
            self.compatibility_filter_dialog.build_filter_list(FEASABILITY)
            self.final_recommendation_filter_dialog.build_filter_list(FINAL_RECOMMENDATION)
            self.not_filled = False

    def filter_table_changed(self, filter_spec_list:list = None ) -> None:
        """Filter table changed."""

        self.model.apply_multi_column_filter(filter_spec_list)

        self.vizualation_settings_group._emit_state()
        self.filter_changed.emit()


    def build_filtered_point(self, combination: dict) -> None:
        """Build filter subsets from a combination of regexp/color filters.

        Filters the orthogonality score DataFrame for each named filter in
        ``combination`` and stores the masked subsets in
        ``filter_subset_dict``.

        Args:
            combination (dict): Mapping of filter name to filter settings.
                Each value is a dict with keys ``"regexp"`` (str) and
                ``"color"`` (str, hex color).

        Side Effects:
            - Updates ``self.orthogonality_score``.
            - Populates ``self.filter_subset_dict`` with masked DataFrames.
        """
        #     scatter = self.selected_filtered_scatter_point[group]
        #
        #     if scatter in self.selected_axe.collections:
        #         scatter.remove()
        #         scatter = None

        # combination = {"filter_name": {"regexp": regexp,"color":"#AF23A5"}}

        self.orthogonality_score= self.model.get_orthogonality_score_df()
        data_frame = pd.DataFrame.from_dict(self.orthogonality_score, orient='index')

        self.filter_subset_dict = {}


        for filter_name in combination:
            regexp = combination[filter_name]["regexp"]
            color = combination[filter_name]["color"]

            data_frame_mask1 = data_frame['title'].str.contains(regexp)

            self.filter_subset_dict[filter_name] = {'mask': data_frame_mask1,
                                                     'data_frame1': data_frame[data_frame_mask1],
                                                     'color':color}

    def display_filtered_point(self):
        """Redraw scatter highlights on the results plot for active filters.

        Clears existing scatter collections from ``selected_axe``, then
        re-draws one scatter series per entry in ``filter_subset_dict``.

        Side Effects:
            - Removes all existing scatter collections from ``selected_axe``.
            - Adds new scatter series for each filter subset.
            - Calls ``canvas.draw()`` to refresh the plot.
        """

        score = UI_TO_MODEL_MAPPING[self.selected_score]

        # To clear ALL scatter collections at once:
        while self.selected_axe.collections:
            self.selected_axe.collections[0].remove()

        if self.filter_subset_dict:

            for filter_name in self.filter_subset_dict:
                subset = self.filter_subset_dict[filter_name]['data_frame1']
                facecolor = self.filter_subset_dict[filter_name]['color']

                x = subset[score]
                y = subset['2d_peak_capacity']

                self.selected_axe.scatter(x, y, s=20, color=facecolor, edgecolor="black", linewidths=0.9)

        self.fig.canvas.draw()
        self.fig.canvas.flush_events()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = ResultsPage()
    window.show()
    sys.exit(app.exec())