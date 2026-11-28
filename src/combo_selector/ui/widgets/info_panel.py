"""Combo box widget for selecting matplotlib colormaps with visual previews.

This module provides a specialized QComboBox that displays colormap options
with preview images, making it easy for users to select visualization colormaps.

The widget automatically loads all PNG images from the 'colormaps' resource
directory and displays them as icons in the dropdown.
"""

import sys

from PySide6.QtWidgets import QApplication, QFrame, QLabel, QGridLayout, QHBoxLayout, QSizePolicy
from PySide6.QtCore import Qt

class InfoPanel(QFrame):

    def __init__(self, content: str):

        super().__init__()
        hlayout = QHBoxLayout()
        self.setLayout(hlayout)

        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

        self.setStyleSheet("""
                background-color: #e1e8fd;
                color: #154E9D;
                border-radius: 12px;
                """)

        content_lbl = QLabel(content)
        content_lbl.setObjectName("content_label")
        content_lbl.setTextFormat(Qt.RichText)
        content_lbl.setAlignment(Qt.AlignTop | Qt.AlignLeft)



        hlayout.addWidget(content_lbl)
        hlayout.addStretch()


# =============================================================================
# Usage Example
# =============================================================================

if __name__ == "__main__":
    from PySide6.QtWidgets import QWidget, QVBoxLayout

    app = QApplication(sys.argv)

    window = QWidget()
    window.setWindowTitle("LineWidget Example")
    # window.resize(300, 200)

    layout = QVBoxLayout(window)


    # Horizontal separator
    text =         ('<p style=\"line-height: 40%;\"><strong>Default:</strong>Uses the rank based consensus approach (Borda) with 12</p>'
                   '<p style=\"line-height: 40%;\">orhtogonality metrics grouped into complementary features.</p>'\
                   '<p style=\"line-height: 40%;\"><strong>Custom:</strong> Select the orthogonality metrics and aggregation method</p>'\
                   '<p>(mean, median or ranked-based) for the evaluation.</p>')



    layout.addWidget(InfoPanel(text))



    window.show()
    sys.exit(app.exec())