import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../theme/mongrel_theme.dart';

class TacticalMapPainter extends CustomPainter {
  final List<dynamic> members;
  final double heading;
  final Map<String, dynamic>? jumpPath;
  TacticalMapPainter(this.members, this.heading, {this.jumpPath});

  static Offset? _extractPoint(dynamic raw) {
    if (raw is! Map) return null;
    final x = telemetryNumber(raw['x']);
    final y = telemetryNumber(raw['z'] ?? raw['y']);
    if (x == null || y == null) return null;
    return Offset(x, y);
  }

  static bool hasValidJumpPath(Map<String, dynamic>? jp) {
    if (jp == null) return false;
    return _extractPoint(jp['from']) != null && _extractPoint(jp['to']) != null;
  }

  @override
  void paint(Canvas canvas, Size size) {
    final c = size.center(Offset.zero);
    final r = math.max(10.0, math.min(size.width, size.height) / 2 - 35);
    final p = Paint()
      ..color = MongrelTheme.accent.withValues(alpha: .2)
      ..style = PaintingStyle.stroke;
    for (var i = 1; i <= 4; i++) {
      canvas.drawCircle(c, r * i / 4, p);
    }
    canvas.drawLine(c - Offset(r, 0), c + Offset(r, 0), p);
    canvas.drawLine(c - Offset(0, r), c + Offset(0, r), p);
    for (var i = 0; i < 36; i++) {
      final a = i * math.pi / 18;
      final d = Offset(math.sin(a), -math.cos(a));
      canvas.drawLine(c + d * (r - (i % 3 == 0 ? 10 : 4)), c + d * r, p);
    }
    final points = <Offset>[];
    for (final m in members) {
      final pt = _extractPoint(m);
      if (pt != null) points.add(pt);
    }
    final jpFrom = jumpPath != null ? _extractPoint(jumpPath!['from']) : null;
    final jpTo = jumpPath != null ? _extractPoint(jumpPath!['to']) : null;
    var extent = 1.0;
    for (final pt in points) {
      extent = math.max(extent, math.max(pt.dx.abs(), pt.dy.abs()));
    }
    if (jpFrom != null && jpTo != null) {
      extent = math.max(extent, math.max(jpFrom.dx.abs(), jpFrom.dy.abs()));
      extent = math.max(extent, math.max(jpTo.dx.abs(), jpTo.dy.abs()));
    }
    final scale = r * .85 / extent;
    for (final pt in points) {
      canvas.drawCircle(
          c + pt * scale, 4, Paint()..color = MongrelTheme.statusWarn);
    }
    if (jpFrom != null && jpTo != null) {
      final start = c + jpFrom * scale;
      final end = c + jpTo * scale;
      final routePaint = Paint()
        ..color = const Color(0xFF38BDF8)
        ..strokeWidth = 2.0
        ..style = PaintingStyle.stroke;
      final delta = end - start;
      final dist = delta.distance;
      if (dist > 0) {
        final dir = delta / dist;
        const dash = 6.0;
        const gap = 4.0;
        var walked = 0.0;
        while (walked < dist) {
          final segEnd = math.min(walked + dash, dist);
          canvas.drawLine(start + dir * walked, start + dir * segEnd, routePaint);
          walked += dash + gap;
        }
      }
      // Nearest-snare marker: outer ring + red diamond
      canvas.drawCircle(
          end,
          9,
          Paint()
            ..color = const Color(0xFFEF4444).withValues(alpha: .85)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.5);
      final diamond = Path()
        ..moveTo(end.dx, end.dy - 6)
        ..lineTo(end.dx + 6, end.dy)
        ..lineTo(end.dx, end.dy + 6)
        ..lineTo(end.dx - 6, end.dy)
        ..close();
      canvas.drawPath(diamond, Paint()..color = const Color(0xFFEF4444));
    }
    canvas.save();
    canvas.translate(c.dx, c.dy);
    canvas.rotate(heading * math.pi / 180);
    canvas.drawPath(
        Path()
          ..moveTo(0, -13)
          ..lineTo(9, 10)
          ..lineTo(0, 5)
          ..lineTo(-9, 10)
          ..close(),
        Paint()..color = MongrelTheme.accent);
    canvas.restore();
    final tp = TextPainter(
      text: TextSpan(
          text: 'N',
          style: MongrelTheme.monoStyle(size: 12, color: MongrelTheme.accent)),
      textDirection: TextDirection.ltr,
    )..layout();
    tp.paint(canvas, c + Offset(-tp.width / 2, -r - 20));
  }

  @override
  bool shouldRepaint(covariant TacticalMapPainter oldDelegate) => true;
}
