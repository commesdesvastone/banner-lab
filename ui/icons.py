"""Кастомні векторні іконки BANNER LAB (без системних Windows-емодзі)."""
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QIcon, QPixmap, QPainter, QPen, QBrush, QColor, QPainterPath


def _canvas(size: int = 32):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


def ico_export(color: str = "#ffffff") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    # Arrow down
    p.drawLine(QPointF(16, 5), QPointF(16, 19))
    p.drawPolyline([QPointF(10.5, 14), QPointF(16, 19.5), QPointF(21.5, 14)])
    # Tray
    p.drawPolyline([QPointF(6, 20), QPointF(6, 25), QPointF(26, 25), QPointF(26, 20)])
    p.end()
    return QIcon(pm)


def ico_update(color: str = "#b8b3c7") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    r = QRectF(6.5, 6.5, 19, 19)
    p.drawArc(r, 35 * 16, 130 * 16)
    p.drawArc(r, 215 * 16, 130 * 16)
    # Arrowheads
    p.drawPolyline([QPointF(21, 7), QPointF(24.5, 10.5), QPointF(20, 12)])
    p.drawPolyline([QPointF(11, 25), QPointF(7.5, 21.5), QPointF(12, 20)])
    p.end()
    return QIcon(pm)


def ico_trash(color: str = "#f87171") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(6, 9), QPointF(26, 9))
    p.drawLine(QPointF(12, 9), QPointF(13, 6))
    p.drawLine(QPointF(13, 6), QPointF(19, 6))
    p.drawLine(QPointF(19, 6), QPointF(20, 9))
    p.drawRoundedRect(QRectF(8.5, 9, 15, 17), 3, 3)
    p.drawLine(QPointF(13.5, 13.5), QPointF(13.5, 21.5))
    p.drawLine(QPointF(18.5, 13.5), QPointF(18.5, 21.5))
    p.end()
    return QIcon(pm)


def ico_trim(color: str = "#ff5c85") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawRoundedRect(QRectF(5, 8, 22, 16), 3.5, 3.5)
    p.drawLine(QPointF(11, 8), QPointF(11, 24))
    p.drawLine(QPointF(21, 8), QPointF(21, 24))
    p.end()
    return QIcon(pm)


def ico_film(color: str = "#ff5c85") -> QIcon:
    pm, p = _canvas(32)
    p.setPen(QPen(QColor(color), 2.1))
    p.setBrush(QBrush(QColor(255, 46, 99, 32)))
    p.drawRoundedRect(QRectF(9, 4.5, 14, 23), 3.5, 3.5)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawRoundedRect(QRectF(6, 13, 20, 6), 2.5, 2.5)
    p.end()
    return QIcon(pm)


def ico_play(playing: bool = False, color: str = "#ffffff") -> QIcon:
    pm, p = _canvas(48)
    p.setBrush(QBrush(QColor(color)))
    p.setPen(Qt.PenStyle.NoPen)
    if playing:
        p.drawRoundedRect(15, 13, 6, 22, 2, 2)
        p.drawRoundedRect(27, 13, 6, 22, 2, 2)
    else:
        p.drawPolygon([QPointF(18, 13), QPointF(18, 35), QPointF(36, 24)])
    p.end()
    return QIcon(pm)


def ico_zip(color: str = "#d6d3e0") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawRoundedRect(QRectF(6, 7, 20, 18), 3.5, 3.5)
    p.drawLine(QPointF(6, 13), QPointF(26, 13))
    p.drawLine(QPointF(13, 17.5), QPointF(19, 17.5))
    p.end()
    return QIcon(pm)


def ico_undo(redo: bool = False, color: str = "#b8b3c7") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if not redo:
        path = QPainterPath(QPointF(8, 13))
        path.cubicTo(QPointF(12, 7), QPointF(24, 8), QPointF(24, 17))
        path.cubicTo(QPointF(24, 22), QPointF(19, 24), QPointF(13, 24))
        p.drawPath(path)
        p.drawPolyline([QPointF(7.5, 8.5), QPointF(7.5, 14), QPointF(13, 14)])
    else:
        path = QPainterPath(QPointF(24, 13))
        path.cubicTo(QPointF(20, 7), QPointF(8, 8), QPointF(8, 17))
        path.cubicTo(QPointF(8, 22), QPointF(13, 24), QPointF(19, 24))
        p.drawPath(path)
        p.drawPolyline([QPointF(24.5, 8.5), QPointF(24.5, 14), QPointF(19, 14)])
    p.end()
    return QIcon(pm)


def ico_compact(color: str = "#b8b3c7") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawRoundedRect(QRectF(5, 6, 22, 20), 3.5, 3.5)
    p.drawLine(QPointF(18, 6), QPointF(18, 26))
    p.end()
    return QIcon(pm)


def ico_preview(color: str = "#d6d3e0") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawRoundedRect(QRectF(8, 4.5, 16, 23), 3.5, 3.5)
    p.drawRoundedRect(QRectF(11, 12, 10, 7), 2, 2)
    p.end()
    return QIcon(pm)


def ico_wand(color: str = "#ff5c85") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(7, 25), QPointF(21, 11))
    p.drawLine(QPointF(21, 5), QPointF(21, 9))
    p.drawLine(QPointF(19, 7), QPointF(23, 7))
    p.drawLine(QPointF(25, 11), QPointF(25, 15))
    p.drawLine(QPointF(23, 13), QPointF(27, 13))
    p.drawLine(QPointF(13, 6), QPointF(13, 9))
    p.drawLine(QPointF(11.5, 7.5), QPointF(14.5, 7.5))
    p.end()
    return QIcon(pm)


def ico_info(color: str = "#ff5c85") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawEllipse(QRectF(5, 5, 22, 22))
    p.drawLine(QPointF(16, 15), QPointF(16, 21.5))
    p.setBrush(QBrush(QColor(color))); p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(16, 10.5), 1.6, 1.6)
    p.end()
    return QIcon(pm)


def ico_arrow_right(color: str = "#ff5c85") -> QIcon:
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(6, 16), QPointF(25, 16))
    p.drawPolyline([QPointF(18, 9.5), QPointF(25, 16), QPointF(18, 22.5)])
    p.end()
    return QIcon(pm)


def ico_fullscreen(exit_: bool = False, color: str = "#b9b4c6") -> QIcon:
    """Дві діагональні стрілки: назовні — «на весь екран», всередину — «вийти»."""
    pm, p = _canvas(32)
    pen = QPen(QColor(color), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if not exit_:
        p.drawLine(QPointF(18, 14), QPointF(25, 7)); p.drawPolyline([QPointF(19, 7), QPointF(25, 7), QPointF(25, 13)])
        p.drawLine(QPointF(14, 18), QPointF(7, 25)); p.drawPolyline([QPointF(7, 19), QPointF(7, 25), QPointF(13, 25)])
    else:
        p.drawLine(QPointF(25, 7), QPointF(18, 14)); p.drawPolyline([QPointF(18, 8), QPointF(18, 14), QPointF(24, 14)])
        p.drawLine(QPointF(7, 25), QPointF(14, 18)); p.drawPolyline([QPointF(8, 18), QPointF(14, 18), QPointF(14, 24)])
    p.end()
    return QIcon(pm)
