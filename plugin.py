import os
from PyQt5.QtWidgets import QAction
from PyQt5.QtGui import QIcon


class QChatPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None

    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), "icon.png")
        icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()
        self.action = QAction(icon, "QChat", self.iface.mainWindow())
        self.action.setToolTip("Open QChat — natural language QGIS assistant")
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu("QChat", self.action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        self.iface.removePluginMenu("QChat", self.action)
        self.iface.removeToolBarIcon(self.action)
        if self.dialog:
            self.dialog.close()
            self.dialog = None

    def run(self):
        if self.dialog is None:
            from .dialog import QChatDialog
            self.dialog = QChatDialog(self.iface, parent=self.iface.mainWindow())
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
