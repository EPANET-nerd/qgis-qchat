from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QScrollArea,
    QWidget, QLabel, QLineEdit, QPushButton, QFrame, QSizePolicy,
)
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QFont
from qgis.core import QgsSettings

from .ollama_backend import OllamaBackend
from .qgis_tool_registry import QGISToolRegistry, SUBMIT_PLAN_TOOL
from .worker import QChatWorker


SYSTEM_PROMPT = """\
You are QChat, an AI assistant embedded in QGIS. You help users manage layers, \
query features, run geoprocessing, and write PyQGIS code.

IMPORTANT RULES:
1. For operations that make permanent or hard-to-reverse changes — specifically \
`remove_layer`, `run_buffer`, `run_clip`, `run_dissolve`, and `run_merge_layers` — \
you MUST call `submit_plan` FIRST with a plain-English description and a numbered \
list of steps. Do NOT call those tools before receiving approval.
2. After the user approves (you will receive a tool result confirming approval), \
execute the plan using the available QGIS tools.
3. For all other operations — including `list_layers`, `get_layer_info`, \
`zoom_to_layer`, `set_layer_visibility`, `add_vector_layer`, \
`select_features_by_expression`, `get_selected_count`, `clear_selection`, \
`get_feature_attributes`, and `write_python_to_console` — call them directly \
without using `submit_plan`.
4. For simple questions or explanations that do not require QGIS actions, \
respond directly without calling any tools.\
"""

BUBBLE_STYLES = {
    "user":         "background:#cce5ff; border-radius:8px; padding:8px; margin:2px 40px 2px 80px;",
    "assistant":    "background:#f0f0f0; border-radius:8px; padding:8px; margin:2px 80px 2px 40px;",
    "tool_call":    "background:#fff3cd; border-radius:8px; padding:6px; margin:2px 80px 2px 40px; font-style:italic;",
    "tool_result":  "background:#d4edda; border-radius:8px; padding:6px; margin:2px 80px 2px 40px; font-style:italic;",
    "error":        "background:#f8d7da; border-radius:8px; padding:8px; margin:2px 40px 2px 40px; color:#721c24;",
}

BUBBLE_ALIGN = {
    "user":        Qt.AlignRight,
    "assistant":   Qt.AlignLeft,
    "tool_call":   Qt.AlignLeft,
    "tool_result": Qt.AlignLeft,
    "error":       Qt.AlignLeft,
}


class PlanBubble(QWidget):
    """Assistant-style chat bubble containing the plan text and inline Approve / Cancel buttons."""

    approved = pyqtSignal()
    rejected = pyqtSignal()

    def __init__(self, description: str, steps: str, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 2, 40, 2)  # matches assistant bubble margins
        outer.setSpacing(0)

        # Bubble frame — same background as assistant bubbles
        bubble = QFrame()
        bubble.setStyleSheet(
            "QFrame {"
            "  background: #f0f0f0;"
            "  border-radius: 8px;"
            "  padding: 8px;"
            "}"
        )
        bubble.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        inner = QVBoxLayout(bubble)
        inner.setContentsMargins(10, 8, 10, 8)
        inner.setSpacing(6)

        # Plan text
        def _esc(t):
            return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")

        body = "<b>Here's my plan:</b><br>" + _esc(description)
        if steps.strip():
            body += "<br><br>" + _esc(steps)

        text_label = QLabel(body)
        text_label.setWordWrap(True)
        text_label.setTextFormat(Qt.RichText)
        text_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        inner.addWidget(text_label)

        # Inline button row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self._approve_btn = QPushButton("✓  Approve")
        self._approve_btn.setStyleSheet(
            "QPushButton { background:#28a745; color:white; border-radius:4px; padding:4px 14px; }"
            "QPushButton:hover { background:#218838; }"
            "QPushButton:disabled { background:#aaa; color:#eee; }"
        )
        self._cancel_btn = QPushButton("✗  Cancel")
        self._cancel_btn.setStyleSheet(
            "QPushButton { background:#6c757d; color:white; border-radius:4px; padding:4px 14px; }"
            "QPushButton:hover { background:#5a6268; }"
            "QPushButton:disabled { background:#aaa; color:#eee; }"
        )
        self._approve_btn.clicked.connect(self._on_approve)
        self._cancel_btn.clicked.connect(self._on_cancel)

        btn_row.addWidget(self._approve_btn)
        btn_row.addWidget(self._cancel_btn)
        btn_row.addStretch()
        inner.addLayout(btn_row)

        outer.addWidget(bubble)

    def _on_approve(self):
        self._approve_btn.setEnabled(False)
        self._cancel_btn.setEnabled(False)
        self._approve_btn.setText("✓  Approved")
        self.approved.emit()

    def _on_cancel(self):
        self._approve_btn.setEnabled(False)
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.setText("✗  Cancelled")
        self.rejected.emit()


class QChatDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("QChat")
        self.resize(640, 560)
        self.history = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._worker = None
        self._registry = None

        self._build_ui()
        self._init_backend()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)

        self._msg_container = QWidget()
        self._msg_layout = QVBoxLayout(self._msg_container)
        self._msg_layout.setAlignment(Qt.AlignTop)
        self._msg_layout.setSpacing(4)
        self._msg_layout.addStretch()

        self._scroll.setWidget(self._msg_container)
        layout.addWidget(self._scroll, stretch=1)

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setFrameShadow(QFrame.Sunken)
        layout.addWidget(sep)

        input_row = QHBoxLayout()
        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask QChat… (Enter to send)")
        self._input.returnPressed.connect(self._send)
        self._send_btn = QPushButton("Send")
        self._send_btn.clicked.connect(self._send)
        self._send_btn.setDefault(True)
        self._send_btn.setAutoDefault(True)
        settings_btn = QPushButton("Settings")
        settings_btn.setDefault(False)
        settings_btn.setAutoDefault(False)
        settings_btn.clicked.connect(self._open_settings)
        input_row.addWidget(self._input, stretch=1)
        input_row.addWidget(self._send_btn)
        input_row.addWidget(settings_btn)
        layout.addLayout(input_row)

    # ------------------------------------------------------------------
    # Backend init
    # ------------------------------------------------------------------

    def _init_backend(self):
        s = QgsSettings()
        base_url = s.value("qchat/ollama_url", "http://localhost:11434")
        model = s.value("qchat/model", "llama3.1:8b")

        self._backend = OllamaBackend(base_url=base_url, model=model)
        self._registry = QGISToolRegistry(self.iface)

        tool_names = [
            t["function"]["name"]
            for t in self._registry.get_tools()
        ]
        self._add_bubble(
            f"QChat ready. Model: <b>{model}</b><br>"
            f"Tools available ({len(tool_names)}): {', '.join(tool_names)}",
            "assistant",
        )

    # ------------------------------------------------------------------
    # Message bubbles
    # ------------------------------------------------------------------

    def _add_bubble(self, text: str, role: str, tool_name: str = None):
        label = QLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.RichText)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        if role == "tool_call":
            args_str = ", ".join(f"{k}={v}" for k, v in (text if isinstance(text, dict) else {}).items()) if isinstance(text, dict) else text
            display = f"<b>→ Calling:</b> {tool_name}({args_str})"
        elif role == "tool_result":
            escaped = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
            display = f"<b>← Result:</b> {escaped}"
        else:
            display = (
                str(text)
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("\n", "<br>")
            )

        label.setText(display)
        label.setStyleSheet(BUBBLE_STYLES[role])
        label.setAlignment(BUBBLE_ALIGN[role])

        self._insert_widget(label)

    def _add_plan_bubble(self, description: str, steps: str) -> PlanBubble:
        bubble = PlanBubble(description, steps)
        self._insert_widget(bubble)
        return bubble

    def _insert_widget(self, widget: QWidget):
        stretch_item = self._msg_layout.takeAt(self._msg_layout.count() - 1)
        self._msg_layout.addWidget(widget)
        self._msg_layout.addStretch()
        QTimer.singleShot(50, self._scroll_to_bottom)

    def _scroll_to_bottom(self):
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    # ------------------------------------------------------------------
    # Sending messages
    # ------------------------------------------------------------------

    def _send(self):
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()

        if text.startswith("/"):
            self._handle_command(text)
            return

        self._add_bubble(text, "user")
        self.history.append({"role": "user", "content": text})
        self._set_input_enabled(False)
        self._start_worker()

    def _handle_command(self, text: str):
        cmd = text.split()[0].lower()
        if cmd == "/clear":
            self._clear_chat()
        else:
            self._add_bubble(f"Unknown command: {cmd}", "error")

    def _clear_chat(self):
        # Remove all message widgets, leaving only the trailing stretch
        while self._msg_layout.count() > 1:
            item = self._msg_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.history = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._add_bubble("Chat cleared.", "assistant")

    def _start_worker(self):
        self._worker = QChatWorker(self._backend, self._registry, self.history)
        self._worker.message_received.connect(self._on_message)
        self._worker.plan_ready.connect(self._on_plan_ready)
        self._worker.tool_call_started.connect(self._on_tool_call)
        self._worker.tool_result_ready.connect(self._on_tool_result)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.finished_signal.connect(self._on_finished)
        self._worker.start()

    def _set_input_enabled(self, enabled: bool):
        self._input.setEnabled(enabled)
        self._send_btn.setEnabled(enabled)

    # ------------------------------------------------------------------
    # Worker signal handlers
    # ------------------------------------------------------------------

    def _on_message(self, text: str):
        self._add_bubble(text, "assistant")

    def _on_plan_ready(self, description: str, steps: str):
        bubble = self._add_plan_bubble(description, steps)

        def on_approve():
            self.history.append({
                "role": "tool",
                "name": SUBMIT_PLAN_TOOL,
                "content": "User approved the plan. Proceed with execution.",
            })
            self._start_worker()

        def on_reject():
            self.history.append({
                "role": "tool",
                "name": SUBMIT_PLAN_TOOL,
                "content": "User cancelled the plan.",
            })
            self.history.append({
                "role": "user",
                "content": "I cancelled that plan. Please ask me what I would like to do differently.",
            })
            self._set_input_enabled(True)
            self._input.setFocus()

        bubble.approved.connect(on_approve)
        bubble.rejected.connect(on_reject)

    def _on_tool_call(self, name: str, args: dict):
        args_str = ", ".join(f"{k}={v}" for k, v in args.items())
        self._add_bubble(args_str, "tool_call", tool_name=name)

    def _on_tool_result(self, name: str, result: str):
        self._add_bubble(result, "tool_result", tool_name=name)

    def _on_error(self, msg: str):
        self._add_bubble(msg, "error")

    def _on_finished(self, updated_messages: list):
        self.history = updated_messages
        # Only re-enable input if we're not waiting for plan approval
        # (plan_ready pauses without finishing the loop cleanly)
        last = updated_messages[-1] if updated_messages else {}
        waiting_for_approval = (
            last.get("role") == "assistant"
            and last.get("tool_calls")
            and any(
                tc.get("function", {}).get("name") == SUBMIT_PLAN_TOOL
                for tc in last.get("tool_calls", [])
            )
        )
        if not waiting_for_approval:
            self._set_input_enabled(True)
            self._input.setFocus()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _open_settings(self):
        from .settings_dialog import QChatSettingsDialog
        dlg = QChatSettingsDialog(parent=self)
        if dlg.exec_() == QChatSettingsDialog.Accepted:
            self._init_backend()
            # Reset conversation (model may have changed)
            self.history = [{"role": "system", "content": SYSTEM_PROMPT}]
