def write_to_python_console(code: str) -> str:
    """Open the QGIS Python Console and write code to a new editor tab for review."""
    try:
        from qgis.console import show_console
        console_dock = show_console()
        tab_widget = console_dock.console.tabEditorWidget
        tab_widget.newTabEditor(tabName="QChat Script")
        new_tab = tab_widget.currentWidget()
        new_tab._editor.setText(code)
        return "Code written to Python Console editor tab. Review it and click 'Run Script' to execute."
    except Exception as e:
        return f"Could not write to Python Console: {e}"
