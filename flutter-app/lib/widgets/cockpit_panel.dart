import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../theme/mongrel_theme.dart';

class HudPill extends StatelessWidget {
  final String text;
  final Color color;
  const HudPill(this.text, {super.key, this.color = MongrelTheme.accent});

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
        decoration: BoxDecoration(
          color: color.withValues(alpha: .09),
          border: Border.all(color: color.withValues(alpha: .4)),
        ),
        child: Text(text.toUpperCase(),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: MongrelTheme.monoStyle(size: 9, color: color, spacing: .6)),
      );
}

/// Chamfered glass MFD panel with illuminated corner brackets.
class CockpitPanel extends StatelessWidget {
  final String title;
  final Widget child;
  final Color? accentColor;
  final VoidCallback? onPopOut;
  final String? status;
  final Color? statusColor;
  final EdgeInsets padding;
  final bool shrinkWrap;

  const CockpitPanel({
    super.key,
    required this.title,
    required this.child,
    this.accentColor,
    this.onPopOut,
    this.status,
    this.statusColor,
    this.padding = const EdgeInsets.all(12),
    this.shrinkWrap = false,
  });

  @override
  Widget build(BuildContext context) {
    final accent = accentColor ?? MongrelTheme.accent;
    return CustomPaint(
      painter: _PanelPainter(accent),
      foregroundPainter: _PanelBorderPainter(accent),
      child: ClipPath(
        clipper: _PanelClipper(),
        child: Column(
          mainAxisSize: shrinkWrap ? MainAxisSize.min : MainAxisSize.max,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Container(
              height: 34,
              padding: const EdgeInsets.symmetric(horizontal: 12),
              decoration: BoxDecoration(
                gradient: LinearGradient(colors: [
                  accent.withValues(alpha: .13),
                  accent.withValues(alpha: .025),
                ]),
                border: Border(
                    bottom: BorderSide(color: accent.withValues(alpha: .2))),
              ),
              child: Row(
                children: [
                  Transform.rotate(
                    angle: math.pi / 4,
                    child: Container(width: 5, height: 5, color: accent),
                  ),
                  const SizedBox(width: 9),
                  Expanded(
                    child: Text(
                      title.toUpperCase(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: MongrelTheme.monoStyle(
                          size: 11,
                          color: accent,
                          weight: FontWeight.w700,
                          spacing: 1.3),
                    ),
                  ),
                  if (status != null) ...[
                    const SizedBox(width: 6),
                    Flexible(
                      flex: 0,
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 125),
                        child: HudPill(status!, color: statusColor ?? accent),
                      ),
                    ),
                  ],
                  if (onPopOut != null)
                    IconButton(
                      padding: EdgeInsets.zero,
                      constraints:
                          const BoxConstraints.tightFor(width: 28, height: 28),
                      icon: const Icon(Icons.open_in_new, size: 16),
                      color: MongrelTheme.textSecondary,
                      onPressed: onPopOut,
                      tooltip: 'Pop out',
                    ),
                ],
              ),
            ),
            if (shrinkWrap)
              Padding(padding: padding, child: child)
            else
              Expanded(child: Padding(padding: padding, child: child)),
          ],
        ),
      ),
    );
  }
}

Path _outline(Size s) {
  const c = 11.0;
  final w = s.width, h = s.height;
  return Path()
    ..moveTo(c, .5)
    ..lineTo(w - .5, .5)
    ..lineTo(w - .5, h - c)
    ..lineTo(w - c, h - .5)
    ..lineTo(.5, h - .5)
    ..lineTo(.5, c)
    ..close();
}

class _PanelClipper extends CustomClipper<Path> {
  @override
  Path getClip(Size size) => _outline(size);
  @override
  bool shouldReclip(covariant CustomClipper<Path> oldClipper) => false;
}

class _PanelPainter extends CustomPainter {
  final Color accent;
  _PanelPainter(this.accent);

  @override
  void paint(Canvas canvas, Size size) {
    final path = _outline(size);
    final rect = Offset.zero & size;
    canvas.drawPath(
        path,
        Paint()
          ..shader = const LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xF20C1B24), Color(0xF2050E15), Color(0xF207131B)],
          ).createShader(rect));
    canvas.save();
    canvas.clipPath(path);
    final hex = Paint()
      ..color = accent.withValues(alpha: .035)
      ..style = PaintingStyle.stroke
      ..strokeWidth = .7;
    const r = 17.0;
    final dx = math.sqrt(3) * r;
    final hp = Path();
    var row = 0;
    for (double y = 0; y < size.height + r; y += r * 1.5, row++) {
      for (double x = (row.isOdd ? dx / 2 : 0) - dx;
          x < size.width + dx;
          x += dx) {
        for (var i = 0; i < 6; i++) {
          final a = math.pi / 6 + i * math.pi / 3;
          final p = Offset(x + math.cos(a) * r, y + math.sin(a) * r);
          if (i == 0) {
            hp.moveTo(p.dx, p.dy);
          } else {
            hp.lineTo(p.dx, p.dy);
          }
        }
        hp.close();
      }
    }
    canvas.drawPath(hp, hex);
    final scan = Paint()..color = Colors.black.withValues(alpha: .10);
    for (double y = 0; y < size.height; y += 4) {
      canvas.drawRect(Rect.fromLTWH(0, y, size.width, 1), scan);
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _PanelPainter oldDelegate) =>
      oldDelegate.accent != accent;
}

class _PanelBorderPainter extends CustomPainter {
  final Color accent;
  _PanelBorderPainter(this.accent);

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawPath(
        _outline(size),
        Paint()
          ..color = accent.withValues(alpha: .25)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1);
    final w = size.width - .5, h = size.height - .5;
    final p = Path()
      ..moveTo(.5, 34)
      ..lineTo(.5, 11)
      ..lineTo(11, .5)
      ..lineTo(65, .5)
      ..moveTo(w - 30, .5)
      ..lineTo(w, .5)
      ..lineTo(w, 22)
      ..moveTo(w, h - 34)
      ..lineTo(w, h - 11)
      ..lineTo(w - 11, h)
      ..lineTo(w - 65, h)
      ..moveTo(30, h)
      ..lineTo(.5, h)
      ..lineTo(.5, h - 22);
    canvas.drawPath(
        p,
        Paint()
          ..color = accent.withValues(alpha: .25)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 4
          ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 3));
    canvas.drawPath(
        p,
        Paint()
          ..color = accent.withValues(alpha: .85)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.4);
  }

  @override
  bool shouldRepaint(covariant _PanelBorderPainter oldDelegate) =>
      oldDelegate.accent != accent;
}
