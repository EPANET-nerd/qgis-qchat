import json
import urllib.request
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QLineEdit,
    QPushButton, QDialogButtonBox, QHBoxLayout, QLabel, QComboBox,
)
from PyQt5.QtCore import Qt
from qgis.core import QgsSettings


class QChatSettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("QChat Settings")
        self.setMinimumWidth(480)
        self._build_ui()
        self._load_settings()
        self._refresh_models()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()

        # Ollama URL + refresh
        url_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("http://localhost:11434")
        refresh_btn = QPushButton("↻")
        refresh_btn.setFixedWidth(32)
        refresh_btn.setToolTip("Refresh model list from Ollama")
        refresh_btn.clicked.connect(self._refresh_models)
        url_row.addWidget(self.url_edit)
        url_row.addWidget(refresh_btn)
        form.addRow("Ollama URL:", url_row)

        # Model combo
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QComboBox.NoInsert)
        self.model_combo.setPlaceholderText("Select or type a model name")
        form.addRow("Model:", self.model_combo)

        layout.addLayout(form)

        test_btn = QPushButton("Test Connection")
        test_btn.clicked.connect(self._test_connection)
        layout.addWidget(test_btn)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _refresh_models(self):
        base_url = self.url_edit.text().strip() or "http://localhost:11434"
        current = self.model_combo.currentText().strip()
        try:
            with urllib.request.urlopen(f"{base_url}/api/tags", timeout=5) as resp:
                data = json.loads(resp.read())
            models = sorted(m["name"] for m in data.get("models", []))
            self.model_combo.blockSignals(True)
            self.model_combo.clear()
            self.model_combo.addItems(models)
            if current:
                idx = self.model_combo.findText(current, Qt.MatchFixedString)
                if idx >= 0:
                    self.model_combo.setCurrentIndex(idx)
                else:
                    self.model_combo.setEditText(current)
            self.model_combo.blockSignals(False)
            if models:
                self.status_label.setText(
                    f'<span style="color:green">Found {len(models)} model(s).</span>'
                )
            else:
                self.status_label.setText(
                    '<span style="color:orange">Ollama reachable but no models installed.</span>'
                )
        except Exception as e:
            self.status_label.setText(
                f'<span style="color:red">Could not reach Ollama: {e}</span>'
            )

    def _test_connection(self):
        from .ollama_backend import OllamaBackend
        backend = OllamaBackend(
            base_url=self.url_edit.text().strip() or "http://localhost:11434",
            model=self._selected_model(),
        )
        ok, msg = backend.validate_connection()
        color = "green" if ok else "red"
        self.status_label.setText(f'<span style="color:{color}">{msg}</span>')

    def _selected_model(self) -> str:
        return self.model_combo.currentText().strip() or "llama3.1:8b"

    def _load_settings(self):
        s = QgsSettings()
        self.url_edit.setText(s.value("qchat/ollama_url", "http://localhost:11434"))
        self.model_combo.setEditText(s.value("qchat/model", "llama3.1:8b"))

    def accept(self):
        s = QgsSettings()
        s.setValue("qchat/ollama_url", self.url_edit.text().strip() or "http://localhost:11434")
        s.setValue("qchat/model", self._selected_model())
        super().accept()
