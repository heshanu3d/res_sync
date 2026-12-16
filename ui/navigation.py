from PyQt6.QtCore import QPointF, QSize, Qt
from PyQt6.QtGui import QColor, QDrag, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QAbstractItemView, QHeaderView, QInputDialog, QMenu, QMessageBox, QTreeWidget, QTreeWidgetItem

from common import error, ident

ROLE = Qt.ItemDataRole.UserRole


class Navigation(QTreeWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setObjectName("nav")
        self.setHeaderHidden(True)
        self.setIndentation(18)
        self.setRootIsDecorated(False)
        self.setExpandsOnDoubleClick(False)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
        self.setIconSize(QSize(16,16))
        self.group_icons={False:self.group_icon(False), True:self.group_icon(True)}
        self.itemExpanded.connect(self.update_group_icon)
        self.itemCollapsed.connect(self.update_group_icon)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        if window.mode == "server":
            self.setDragEnabled(True)
            self.setAcceptDrops(True)
            self.setDropIndicatorShown(True)
            self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
            self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.itemClicked.connect(self.select_item)

    def node(self, title, kind, key=None, page=None, parent=None):
        item = QTreeWidgetItem(parent if parent is not None else self, [title])
        item.setData(0, ROLE, (kind, key, page))
        item.setToolTip(0, title)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if self.window.mode == "server" and kind == "domain":
            flags |= Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled
        if self.window.mode == "server" and kind == "group":
            flags |= Qt.ItemFlag.ItemIsDropEnabled
        item.setFlags(flags)
        if kind == "group": self.update_group_icon(item)
        return item

    @staticmethod
    def group_icon(expanded):
        pixmap=QPixmap(16,16);pixmap.fill(Qt.GlobalColor.transparent)
        painter=QPainter(pixmap);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen=QPen(QColor("#cbd5e5"),1.8);pen.setCapStyle(Qt.PenCapStyle.RoundCap);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        points=(QPointF(4.5,6),QPointF(8,9.5),QPointF(11.5,6)) if expanded else (QPointF(6,4.5),QPointF(9.5,8),QPointF(6,11.5))
        painter.drawPolyline(*points);painter.end()
        return QIcon(pixmap)

    def update_group_icon(self, item):
        data=item.data(0, ROLE)
        if data and data[0] == "group": item.setIcon(0,self.group_icons[item.isExpanded()])

    def drawBranches(self, painter, rect, index):
        # Group controls live inside the row as icons, not in the branch gutter.
        pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.header().setMinimumSectionSize(max(1,self.viewport().width()))

    def select_item(self, item, _column):
        kind, _, page = item.data(0, ROLE)
        if kind == "group":
            item.setExpanded(not item.isExpanded())
        elif page is not None:
            self.window.pages.setCurrentIndex(page)

    def startDrag(self, actions):
        item = self.currentItem()
        if item and item.data(0, ROLE)[0] == "domain":
            # The drop handler persists the reorder and rebuilds the whole tree.
            # QAbstractItemView.startDrag would remove the original model row
            # after a MoveAction, which can delete a newly rebuilt visible node.
            drag = QDrag(self)
            drag.setMimeData(self.mimeData([item]))
            drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)

    def dragMoveEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if event.source() is self and (item is None or item.data(0, ROLE)[0] in ("group", "domain")):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        source = self.currentItem()
        target = self.itemAt(event.position().toPoint())
        if event.source() is not self or not source or source.data(0, ROLE)[0] != "domain":
            event.ignore(); return
        kind, key, _ = target.data(0, ROLE) if target else ("empty", None, None)
        if kind not in ("empty", "group", "domain"):
            event.ignore(); return
        domain_id = source.data(0, ROLE)[1]
        if kind == "domain" and key == domain_id:
            event.ignore(); return
        target_group = key if kind == "group" else None
        if kind == "domain":
            other = next(d for d in self.window.domains.get("domains", []) if d["id"] == key)
            target_group = other.get("group_id")
        if self.window.move_domain(domain_id, target_group, key if kind == "domain" else None):
            event.setDropAction(Qt.DropAction.CopyAction); event.accept()
        else:
            event.ignore()

    def menu(self, point):
        if self.window.mode != "server": return
        item = self.itemAt(point)
        menu = QMenu(self)
        menu.addAction("新建分组", self.window.add_group)
        if item and item.data(0, ROLE)[0] == "group":
            group_id = item.data(0, ROLE)[1]
            menu.addAction("重命名分组", lambda: self.window.rename_group(group_id))
            menu.addAction("删除分组", lambda: self.window.delete_group(group_id))
        menu.exec(self.viewport().mapToGlobal(point))
