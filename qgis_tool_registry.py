"""
Tool registry for QChat.

Wraps QGISTools methods as OpenAI-style function schemas for Ollama,
and adds the special submit_plan tool that drives the approval workflow.
"""

import inspect
import typing

from .qgis_tools import QGISTools


_TYPE_MAP = {
    float: "number",
    int: "number",
    str: "string",
    bool: "boolean",
    list: "array",
    dict: "object",
}

SUBMIT_PLAN_TOOL = "submit_plan"

_SUBMIT_PLAN_SCHEMA = {
    "type": "function",
    "function": {
        "name": SUBMIT_PLAN_TOOL,
        "description": (
            "Present a plan to the user for approval before executing permanent or hard-to-reverse "
            "operations: remove_layer, run_buffer, run_clip, run_dissolve, run_merge_layers. "
            "Do NOT use this for read-only or easily reversible operations such as list_layers, "
            "get_layer_info, zoom_to_layer, set_layer_visibility, add_vector_layer, "
            "select_features_by_expression, get_selected_count, clear_selection, "
            "get_feature_attributes, or write_python_to_console — call those directly."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": "One or two sentences describing what you will do.",
                },
                "steps": {
                    "type": "string",
                    "description": "Numbered list of concrete steps, one per line.",
                },
            },
            "required": ["description", "steps"],
        },
    },
}


class QGISToolRegistry:
    def __init__(self, iface):
        self._tools = QGISTools(iface)
        self._dispatch: dict = {}
        self._schemas: list = [_SUBMIT_PLAN_SCHEMA]

        for name, method in inspect.getmembers(self._tools, predicate=inspect.ismethod):
            if name.startswith("_"):
                continue
            self._dispatch[name] = method
            self._schemas.append(self._build_schema(method))

    def _build_schema(self, fn) -> dict:
        try:
            hints = typing.get_type_hints(fn)
        except Exception:
            hints = {}
        hints.pop("return", None)

        sig = inspect.signature(fn)
        properties = {}
        required = []

        for param_name, param in sig.parameters.items():
            if param_name == "self":
                continue
            py_type = hints.get(param_name, str)
            json_type = _TYPE_MAP.get(py_type, "string")
            properties[param_name] = {
                "type": json_type,
                "description": param_name.replace("_", " "),
            }
            if param.default is inspect.Parameter.empty:
                required.append(param_name)

        return {
            "type": "function",
            "function": {
                "name": fn.__name__,
                "description": inspect.getdoc(fn) or fn.__name__,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                },
            },
        }

    def get_tools(self) -> list:
        return self._schemas

    def call(self, name: str, arguments: dict) -> str:
        if name not in self._dispatch:
            return f"Unknown tool: {name}"
        fn = self._dispatch[name]
        try:
            hints = typing.get_type_hints(fn)
            hints.pop("return", None)
            coerced = {}
            for k, v in arguments.items():
                if k in hints:
                    # Handle bool specially because bool("false") == True
                    if hints[k] is bool and isinstance(v, str):
                        coerced[k] = v.lower() not in ("false", "0", "no", "")
                    else:
                        try:
                            coerced[k] = hints[k](v)
                        except (ValueError, TypeError):
                            coerced[k] = v
                else:
                    coerced[k] = v
            return str(fn(**coerced))
        except Exception as e:
            return f"Error running {name}: {e}"
