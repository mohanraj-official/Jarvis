"""A tiny window for the UI Automation live test: a text box, a button and a label.
Clicking the button copies the text into the label ("Echo: <text>")."""

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

app = QApplication(sys.argv)
w = QWidget()
w.setWindowTitle("JARVIS UIA test target")
lay = QVBoxLayout(w)
edit = QLineEdit()
edit.setAccessibleName("Message box")
edit.setObjectName("message")
label = QLabel("Echo: (nothing)")
label.setAccessibleName("Echo: (nothing)")
button = QPushButton("Copy")
button.setAccessibleName("Copy")


def copy() -> None:
    label.setText(f"Echo: {edit.text()}")
    label.setAccessibleName(f"Echo: {edit.text()}")


button.clicked.connect(copy)
for x in (edit, button, label):
    lay.addWidget(x)
w.resize(360, 160)
w.show()
QTimer.singleShot(60_000, app.quit)  # never outlive the test by long
sys.exit(app.exec())
