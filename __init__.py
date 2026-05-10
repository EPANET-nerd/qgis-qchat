def classFactory(iface):
    from .plugin import QChatPlugin
    return QChatPlugin(iface)
