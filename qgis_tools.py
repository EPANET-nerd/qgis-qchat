"""
QGIS tool implementations for QChat.

All public methods on QGISTools are registered as LLM-callable tools.
They receive iface via the constructor and interact with the live QGIS session.
"""

from qgis.core import (
    QgsProject,
    QgsVectorLayer,
    QgsExpression,
    QgsFeatureRequest,
    QgsWkbTypes,
)


class QGISTools:
    def __init__(self, iface):
        self._iface = iface

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _find_layer(self, name: str):
        """Case-insensitive partial match; returns first match or None."""
        name_lower = name.lower()
        for layer in QgsProject.instance().mapLayers().values():
            if name_lower in layer.name().lower():
                return layer
        return None

    def _layer_or_error(self, layer_name: str):
        layer = self._find_layer(layer_name)
        if layer is None:
            raise ValueError(
                f"No layer matching '{layer_name}'. "
                f"Available: {', '.join(l.name() for l in QgsProject.instance().mapLayers().values()) or 'none'}"
            )
        return layer

    # ------------------------------------------------------------------
    # Layer management
    # ------------------------------------------------------------------

    def list_layers(self) -> str:
        """List all layers currently loaded in the QGIS project."""
        layers = list(QgsProject.instance().mapLayers().values())
        if not layers:
            return "No layers in the current project."
        lines = []
        for lyr in layers:
            type_name = lyr.type().name if hasattr(lyr.type(), "name") else str(lyr.type())
            visible = "visible" if self._iface.layerTreeView().layerTreeModel().rootGroup().findLayer(lyr) and \
                      QgsProject.instance().layerTreeRoot().findLayer(lyr).isVisible() else "hidden"
            feat_count = lyr.featureCount() if hasattr(lyr, "featureCount") else "n/a"
            lines.append(f"• {lyr.name()} [{type_name}] — {feat_count} features, {visible}")
        return "\n".join(lines)

    def get_layer_info(self, layer_name: str) -> str:
        """Get detailed information about a layer: CRS, extent, geometry type, and feature count."""
        layer = self._layer_or_error(layer_name)
        parts = [f"Name: {layer.name()}"]
        parts.append(f"Type: {layer.type().name if hasattr(layer.type(), 'name') else str(layer.type())}")
        parts.append(f"CRS: {layer.crs().authid()} — {layer.crs().description()}")
        ext = layer.extent()
        parts.append(f"Extent: xmin={ext.xMinimum():.4f}, ymin={ext.yMinimum():.4f}, xmax={ext.xMaximum():.4f}, ymax={ext.yMaximum():.4f}")
        if hasattr(layer, "featureCount"):
            parts.append(f"Feature count: {layer.featureCount()}")
        if hasattr(layer, "wkbType"):
            parts.append(f"Geometry: {QgsWkbTypes.displayString(layer.wkbType())}")
        if hasattr(layer, "fields"):
            field_names = [f.name() for f in layer.fields()]
            parts.append(f"Fields ({len(field_names)}): {', '.join(field_names[:10])}" +
                         (" …" if len(field_names) > 10 else ""))
        return "\n".join(parts)

    def zoom_to_layer(self, layer_name: str) -> str:
        """Zoom the map canvas to the full extent of a layer."""
        layer = self._layer_or_error(layer_name)
        self._iface.setActiveLayer(layer)
        self._iface.zoomToActiveLayer()
        return f"Zoomed to layer '{layer.name()}'."

    def set_layer_visibility(self, layer_name: str, visible: bool) -> str:
        """Show or hide a layer in the map. visible=true to show, false to hide."""
        layer = self._layer_or_error(layer_name)
        node = QgsProject.instance().layerTreeRoot().findLayer(layer)
        if node is None:
            return f"Layer '{layer.name()}' not found in layer tree."
        node.setItemVisibilityChecked(visible)
        state = "visible" if visible else "hidden"
        return f"Layer '{layer.name()}' is now {state}."

    def add_vector_layer(self, file_path: str, layer_name: str) -> str:
        """Add a vector file (shapefile, GeoJSON, GPKG, etc.) to the project."""
        layer = QgsVectorLayer(file_path, layer_name, "ogr")
        if not layer.isValid():
            return f"Failed to load layer from '{file_path}'. Check the file path and format."
        QgsProject.instance().addMapLayer(layer)
        return f"Added layer '{layer_name}' with {layer.featureCount()} features."

    def remove_layer(self, layer_name: str) -> str:
        """Remove a layer from the project."""
        layer = self._layer_or_error(layer_name)
        name = layer.name()
        QgsProject.instance().removeMapLayer(layer.id())
        return f"Removed layer '{name}'."

    # ------------------------------------------------------------------
    # Feature selection & queries
    # ------------------------------------------------------------------

    def select_features_by_expression(self, layer_name: str, expression: str) -> str:
        """Select features on a layer using a QGIS expression (e.g. '"population" > 10000')."""
        layer = self._layer_or_error(layer_name)
        if not hasattr(layer, "selectByExpression"):
            return f"Layer '{layer.name()}' does not support feature selection."
        expr = QgsExpression(expression)
        if expr.hasParserError():
            return f"Expression error: {expr.parserErrorString()}"
        layer.selectByExpression(expression)
        count = layer.selectedFeatureCount()
        return f"Selected {count} feature(s) on layer '{layer.name()}' matching: {expression}"

    def get_selected_count(self, layer_name: str) -> str:
        """Return the number of currently selected features on a layer."""
        layer = self._layer_or_error(layer_name)
        if not hasattr(layer, "selectedFeatureCount"):
            return f"Layer '{layer.name()}' does not support selections."
        return f"{layer.selectedFeatureCount()} feature(s) selected on '{layer.name()}'."

    def clear_selection(self, layer_name: str) -> str:
        """Clear all selected features on a layer."""
        layer = self._layer_or_error(layer_name)
        if not hasattr(layer, "removeSelection"):
            return f"Layer '{layer.name()}' does not support selections."
        layer.removeSelection()
        return f"Selection cleared on layer '{layer.name()}'."

    def get_feature_attributes(self, layer_name: str, feature_id: int) -> str:
        """Get all attribute values for a specific feature by its ID."""
        layer = self._layer_or_error(layer_name)
        if not hasattr(layer, "getFeature"):
            return f"Layer '{layer.name()}' does not support feature access."
        feature = layer.getFeature(feature_id)
        if not feature.isValid():
            return f"Feature with ID {feature_id} not found in layer '{layer.name()}'."
        fields = layer.fields()
        attrs = {fields[i].name(): feature[i] for i in range(len(fields))}
        lines = [f"{k}: {v}" for k, v in attrs.items()]
        return f"Feature {feature_id} attributes:\n" + "\n".join(lines)

    # ------------------------------------------------------------------
    # Geoprocessing
    # ------------------------------------------------------------------

    def run_buffer(self, input_layer: str, distance_meters: float, output_layer_name: str) -> str:
        """Buffer a vector layer by a given distance (in the layer's CRS units) and add the result to the project."""
        import processing
        layer = self._layer_or_error(input_layer)
        result = processing.run("native:buffer", {
            "INPUT": layer,
            "DISTANCE": distance_meters,
            "SEGMENTS": 16,
            "END_CAP_STYLE": 0,
            "JOIN_STYLE": 0,
            "MITER_LIMIT": 2,
            "DISSOLVE": False,
            "OUTPUT": "memory:",
        })
        out_layer = result["OUTPUT"]
        out_layer.setName(output_layer_name)
        QgsProject.instance().addMapLayer(out_layer)
        return f"Buffer complete. Layer '{output_layer_name}' added with {out_layer.featureCount()} features."

    def run_clip(self, input_layer: str, overlay_layer: str, output_layer_name: str) -> str:
        """Clip one vector layer by another (cookie-cutter) and add the result to the project."""
        import processing
        layer = self._layer_or_error(input_layer)
        clip = self._layer_or_error(overlay_layer)
        result = processing.run("native:clip", {
            "INPUT": layer,
            "OVERLAY": clip,
            "OUTPUT": "memory:",
        })
        out_layer = result["OUTPUT"]
        out_layer.setName(output_layer_name)
        QgsProject.instance().addMapLayer(out_layer)
        return f"Clip complete. Layer '{output_layer_name}' added with {out_layer.featureCount()} features."

    def run_dissolve(self, input_layer: str, field: str, output_layer_name: str) -> str:
        """Dissolve features in a vector layer by a common field value and add the result to the project."""
        import processing
        layer = self._layer_or_error(input_layer)
        field_list = [field] if field.strip() else []
        result = processing.run("native:dissolve", {
            "INPUT": layer,
            "FIELD": field_list,
            "OUTPUT": "memory:",
        })
        out_layer = result["OUTPUT"]
        out_layer.setName(output_layer_name)
        QgsProject.instance().addMapLayer(out_layer)
        return f"Dissolve complete. Layer '{output_layer_name}' added with {out_layer.featureCount()} features."

    def run_merge_layers(self, layer_names: str, output_layer_name: str) -> str:
        """Merge multiple vector layers into one. Provide layer names as a comma-separated list."""
        import processing
        names = [n.strip() for n in layer_names.split(",") if n.strip()]
        layers = []
        for name in names:
            lyr = self._find_layer(name)
            if lyr is None:
                return f"Layer '{name}' not found."
            layers.append(lyr)
        if len(layers) < 2:
            return "Need at least two layers to merge."
        result = processing.run("native:mergevectorlayers", {
            "LAYERS": layers,
            "CRS": layers[0].crs(),
            "OUTPUT": "memory:",
        })
        out_layer = result["OUTPUT"]
        out_layer.setName(output_layer_name)
        QgsProject.instance().addMapLayer(out_layer)
        return f"Merge complete. Layer '{output_layer_name}' added with {out_layer.featureCount()} features."

    # ------------------------------------------------------------------
    # Python Console
    # ------------------------------------------------------------------

    def write_python_to_console(self, code: str) -> str:
        """Generate PyQGIS Python code and write it to the QGIS Python Console editor tab for the user to review and run."""
        from .console_bridge import write_to_python_console
        return write_to_python_console(code)
