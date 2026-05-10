from PyQt5.QtCore import QThread, pyqtSignal

from .qgis_tool_registry import SUBMIT_PLAN_TOOL


class QChatWorker(QThread):
    message_received = pyqtSignal(str)
    plan_ready = pyqtSignal(str, str)       # (description, steps)
    tool_call_started = pyqtSignal(str, dict)
    tool_result_ready = pyqtSignal(str, str)
    error_occurred = pyqtSignal(str)
    finished_signal = pyqtSignal(list)      # emits updated messages list

    MAX_LOOPS = 8

    def __init__(self, backend, registry, messages: list):
        super().__init__()
        self.backend = backend
        self.registry = registry
        self.messages = list(messages)

    def run(self):
        try:
            tools = self.registry.get_tools()

            for _ in range(self.MAX_LOOPS):
                response = self.backend.chat(self.messages, tools)

                if response.tool_calls:
                    serialized = [
                        {"function": {"name": tc.name, "arguments": tc.arguments}}
                        for tc in response.tool_calls
                    ]
                    self.messages.append({
                        "role": "assistant",
                        "content": response.content,
                        "tool_calls": serialized,
                    })

                    # Check if submit_plan is in this batch
                    plan_tc = next(
                        (tc for tc in response.tool_calls if tc.name == SUBMIT_PLAN_TOOL),
                        None,
                    )

                    if plan_tc:
                        # Emit plan for user approval and stop — dialog will continue
                        description = plan_tc.arguments.get("description", "")
                        steps = plan_tc.arguments.get("steps", "")
                        self.plan_ready.emit(description, steps)
                        # Don't add a tool result — the dialog will do that on approval/rejection
                        break

                    # Normal tool execution
                    for tc in response.tool_calls:
                        self.tool_call_started.emit(tc.name, tc.arguments)
                        result = self.registry.call(tc.name, tc.arguments)
                        self.tool_result_ready.emit(tc.name, result)
                        self.messages.append({
                            "role": "tool",
                            "name": tc.name,
                            "content": result,
                        })

                else:
                    self.messages.append({
                        "role": "assistant",
                        "content": response.content,
                    })
                    self.message_received.emit(response.content)
                    break

            else:
                self.error_occurred.emit(
                    "Maximum tool-call iterations reached without a final response."
                )

        except Exception as e:
            self.error_occurred.emit(str(e))

        finally:
            self.finished_signal.emit(self.messages)
