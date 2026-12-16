"""Shared desktop styling for both ResSync applications."""

STYLE = """
QMainWindow, QDialog { background: #f4f6fb; color: #18243b; }
QWidget { color: #18243b; font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 10pt; }
#sidebar { background: #15233d; border: none; }
#brand { color: #ffffff; font-size: 19pt; font-weight: 700; }
#brandSub { color: #aebdd5; font-size: 9pt; }
#nav { background: transparent; border: none; outline: none; color: #cbd5e5; padding: 4px 0; }
#nav::item { color: #cbd5e5; border-radius: 9px; padding: 13px 16px; margin: 3px 0; }
#nav::item:hover { background: #203354; color: #ffffff; }
#nav::item:selected { background: #335de7; color: #ffffff; font-weight: 600; }
#nav QScrollBar:horizontal { background: #1b2d49; height: 8px; margin: 0; }
#nav QScrollBar::handle:horizontal { background: #7187a9; border-radius: 4px; min-width: 25px; }
#nav QScrollBar::add-line:horizontal, #nav QScrollBar::sub-line:horizontal { width: 0; }
#navCaption { color: #879bb9; font-size: 9pt; padding: 8px 5px; }
#workspace { background: #f4f6fb; }
#workspaceSplitter::handle { background: #293d5c; }
#workspaceSplitter::handle:hover { background: #718bb0; }
#settingsContent { background: #f4f6fb; }
QLabel { background: transparent; }
QLabel#subtitle { color: #6f7e96; }
QGroupBox { background: #ffffff; border: 1px solid #e0e7f1; border-radius: 12px; margin-top: 16px; padding: 16px 14px 12px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; color: #233b63; }
QPushButton { background: #ffffff; color: #29405f; border: 1px solid #d7e0ed; border-radius: 8px; padding: 8px 14px; min-height: 18px; }
QPushButton:hover { border-color: #7594ef; background: #f1f5ff; }
QPushButton:pressed { background: #e5edff; }
QPushButton:disabled { color: #a3afc0; background: #ffffff; border-color: #e2e6ed; }
QPushButton[primary="true"] { background: #345fe7; color: white; border-color: #345fe7; font-weight: 600; }
QPushButton[primary="true"]:hover { background: #244dcc; border-color: #244dcc; }
QLineEdit, QSpinBox, QComboBox, QTextEdit, QPlainTextEdit, QTableWidget { background: #ffffff; border: 1px solid #dbe3ef; border-radius: 8px; padding: 7px; selection-background-color: #dce7ff; selection-color: #14284a; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus { border: 1px solid #5f81e9; }
QComboBox { min-height: 20px; padding-right: 26px; }
QComboBox::drop-down { border: 0; width: 22px; }
QComboBox QAbstractItemView { background: #ffffff; selection-background-color: #e8efff; color: #18243b; border: 1px solid #dbe3ef; }
QTableWidget { gridline-color: #edf1f6; alternate-background-color: #f7f9fd; }
QHeaderView::section { background: #f1f5fb; color: #62738c; border: 0; border-bottom: 1px solid #dbe3ef; padding: 9px; font-weight: 600; }
QProgressBar { background: #e4eaf4; border: 0; border-radius: 6px; height: 12px; text-align: center; color: #233b63; }
QProgressBar::chunk { background: #426be9; border-radius: 6px; }
QScrollArea { border: 0; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #c4cfdf; border-radius: 3px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""
