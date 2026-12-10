from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QTextEdit, QVBoxLayout, QWidget
from release_notes import history_text


class AboutPage(QWidget):
    def __init__(self):
        super().__init__()
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>关于 ResSync</h2>"))
        label=QLabel('作者：shan.he<br>GitHub：<a href="https://github.com/heshanu3d/res_sync">github.com/heshanu3d/res_sync</a>')
        label.setOpenExternalLinks(True);label.setTextInteractionFlags(label.textInteractionFlags() | Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(label)
        layout.addWidget(QLabel("<h3>版本更新说明</h3>"))
        history=QTextEdit();history.setReadOnly(True);history.setPlainText(history_text());layout.addWidget(history)
