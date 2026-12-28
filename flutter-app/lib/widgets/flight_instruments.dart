import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../theme/mongrel_theme.dart';

void _text(Canvas c, String text, Offset at,
    {Color color = MongrelTheme.textSecondary,
    double size = 10,
    bool center = true}) {
  final tp = TextPainter(
    text: TextSpan(
        text: text,
        style: MongrelTheme.monoStyle(size: size, color: color, spacing: 0)),
    textDirection: TextDirection.ltr,
  )..layout();
  tp.paint(c, at - Offset(center ? tp.width / 2 : 0, tp.height / 2));
}

class HeadingTape extends StatelessWidget {
  final double? heading;
  const HeadingTape({super.key, required this.heading});

  @override
  Widget build(BuildContext context) {
    final h = heading == null ? null : ((heading! % 360) + 360) % 360;
    return Container(
      height: 48,
      decoration: BoxDecoration(
        color: MongrelTheme.panel.withValues(alpha: .8),
        border: Border.all(color: MongrelTheme.panelBorder),
      ),
      child: Row(children: [
        Container(
          width: 104,
          height: double.infinity,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: MongrelTheme.accent.withValues(alpha: .1),
            border: const Border(
                right: BorderSide(color: MongrelTheme.panelBorder)),
          ),
          child: Text(
              h == null
                  ? 'HDG —'
                  : 'HDG ${h.round().toString().padLeft(3, "0")}°',
              style: MongrelTheme.monoStyle(
                  size: 12,
                  color: MongrelTheme.accent,
                  weight: FontWeight.w700,
                  spacing: .3)),
        ),
        Expanded(
            child: ClipRect(
                child: CustomPaint(
                    painter: _HeadingPainter(h), size: Size.infinite))),
      ]),
    );
  }
}

class _HeadingPainter extends CustomPainter {
  final double? heading;
  _HeadingPainter(this.heading);

  @override
  void paint(Canvas canvas, Size size) {
    if (heading == null) {
      _text(canvas, 'AWAITING HEADING', size.center(Offset.zero));
      return;
    }
    final h = heading!;
    final cx = size.width / 2;
    final px = math.max(2.0, size.width / 150);
    canvas.save();
    canvas.clipRect(Offset.zero & size);
    final start = ((h - size.width / px / 2) / 5).floor() * 5;
    final end = h + size.width / px / 2;
    for (var d = start; d <= end; d += 5) {
      final x = cx + (d - h) * px;
      final n = ((d % 360) + 360) % 360;
      final fade =
          (1 - ((x - cx).abs() / (size.width / 2)) * .8).clamp(.15, 1.0);
      final major = n % 15 == 0;
      canvas.drawLine(
          Offset(x, size.height - 3),
          Offset(x, size.height - (major ? 13 : 7)),
          Paint()
            ..color = MongrelTheme.accent
                .withValues(alpha: fade * (major ? .8 : .35)));
      if (major) {
        const cardinal = {
          0: 'N',
          45: 'NE',
          90: 'E',
          135: 'SE',
          180: 'S',
          225: 'SW',
          270: 'W',
          315: 'NW'
        };
        final label = cardinal[n] ?? n.toString().padLeft(3, '0');
        _text(canvas, label, Offset(x, 18),
            color: (cardinal.containsKey(n)
                    ? MongrelTheme.textPrimary
                    : MongrelTheme.textSecondary)
                .withValues(alpha: fade),
            size: cardinal.containsKey(n) ? 13 : 10);
      }
    }
    canvas.drawPath(
        Path()
          ..moveTo(cx - 5, 1)
          ..lineTo(cx + 5, 1)
          ..lineTo(cx, 8)
          ..close(),
        Paint()..color = MongrelTheme.statusWarn);
    canvas.drawLine(Offset(cx, 9), Offset(cx, size.height),
        Paint()..color = MongrelTheme.statusWarn.withValues(alpha: .65));
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _HeadingPainter oldDelegate) =>
      oldDelegate.heading != heading;
}

class HudBar extends StatelessWidget {
  final String label;
  final dynamic value;
  final String? display;
  final Color? color;
  final bool segmented;
  const HudBar(
      {super.key,
      required this.label,
      required this.value,
      this.display,
      this.color,
      this.segmented = true});

  @override
  Widget build(BuildContext context) {
    final n = telemetryNumber(value);
    final c = color ?? MongrelTheme.healthColor(n);
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(children: [
            Expanded(
                child: Text(label.toUpperCase(),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: MongrelTheme.monoStyle(size: 10, spacing: .5))),
            const SizedBox(width: 4),
            Text(display ?? telemetryText(n, suffix: '%'),
                style: MongrelTheme.monoStyle(
                    size: 11, color: c, weight: FontWeight.w600, spacing: 0)),
          ]),
          const SizedBox(height: 5),
          SizedBox(
            height: 6,
            child: CustomPaint(
                painter: _BarPainter(
                    n == null ? 0 : (n / 100).clamp(0.0, 1.0), c, segmented)),
          ),
        ],
      ),
    );
  }
}

class _BarPainter extends CustomPainter {
  final double value;
  final Color color;
  final bool segmented;
  _BarPainter(this.value, this.color, this.segmented);

  @override
  void paint(Canvas canvas, Size size) {
    if (!segmented) {
      canvas.drawRect(
          Offset.zero & size, Paint()..color = MongrelTheme.panelBorder);
      canvas.drawRect(Rect.fromLTWH(0, 0, size.width * value, size.height),
          Paint()..color = color);
      return;
    }
    const count = 24;
    const gap = 2.0;
    final w = (size.width - gap * (count - 1)) / count;
    if (w <= 0) return;
    for (var i = 0; i < count; i++) {
      final r = Rect.fromLTWH(i * (w + gap), 0, w, size.height);
      canvas.drawRect(
          r, Paint()..color = MongrelTheme.panelBorder.withValues(alpha: .65));
      final fill = (value * count - i).clamp(0.0, 1.0);
      if (fill > 0) {
        canvas.drawRect(Rect.fromLTWH(r.left, 0, w * fill, size.height),
            Paint()..color = color.withValues(alpha: .9));
      }
    }
  }

  @override
  bool shouldRepaint(covariant _BarPainter oldDelegate) =>
      oldDelegate.value != value ||
      oldDelegate.color != color ||
      oldDelegate.segmented != segmented;
}

class HudValue extends StatelessWidget {
  final String label, value;
  final Color color;
  const HudValue(this.label, this.value,
      {super.key, this.color = MongrelTheme.textPrimary});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Row(children: [
          Expanded(
              child: Text(label.toUpperCase(),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: MongrelTheme.monoStyle(size: 10, spacing: .4))),
          const SizedBox(width: 6),
          Flexible(
              child: Text(value,
                  textAlign: TextAlign.right,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: MongrelTheme.monoStyle(
                      size: 11, color: color, spacing: 0))),
        ]),
      );
}

class VelocityInstrument extends StatelessWidget {
  final Map<String, dynamic> ship;
  const VelocityInstrument({super.key, required this.ship});

  @override
  Widget build(BuildContext context) {
    final speed = telemetryNumber(ship['speed']);
    final mode = ship['master_mode']?.toString().toUpperCase() ?? '—';
    final maxSpeed =
        mode.contains('NAV') || mode.contains('QT') || mode.contains('QUANTUM')
            ? 1200.0
            : 300.0;
    final effectiveMax = speed != null && speed.abs() > maxSpeed
        ? (speed.abs() / 500).ceil() * 500.0
        : maxSpeed;
    return SingleChildScrollView(
      child: Column(children: [
        SizedBox(
          height: 158,
          width: double.infinity,
          child:
              CustomPaint(painter: _VelocityPainter(speed, effectiveMax, mode)),
        ),
        Row(children: [
          Expanded(
              child: _metric('G-FORCE',
                  telemetryText(ship['g_force'], digits: 2, suffix: ' G'))),
          const SizedBox(width: 8),
          Expanded(child: _metric('MASTER MODE', mode)),
        ]),
        const SizedBox(height: 12),
        HudBar(
          label: 'Boost reserve',
          value: ship['boost'] is bool
              ? (ship['boost'] == true ? 100 : 0)
              : ship['boost'],
          display: ship['boost'] is bool
              ? (ship['boost'] == true ? 'ACTIVE' : 'OFF')
              : null,
          color: MongrelTheme.statusWarn,
        ),
      ]),
    );
  }

  Widget _metric(String label, String value) => Container(
        padding: const EdgeInsets.all(8),
        decoration: BoxDecoration(
          border: Border.all(color: MongrelTheme.panelBorder),
          color: MongrelTheme.accent.withValues(alpha: .035),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: MongrelTheme.monoStyle(size: 8, spacing: .4)),
          const SizedBox(height: 5),
          Text(value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: MongrelTheme.monoStyle(
                  size: 15, color: MongrelTheme.textPrimary, spacing: 0)),
        ]),
      );
}

class _VelocityPainter extends CustomPainter {
  final double? speed;
  final double maxSpeed;
  final String mode;
  _VelocityPainter(this.speed, this.maxSpeed, this.mode);

  @override
  void paint(Canvas canvas, Size size) {
    final c = Offset(size.width / 2, size.height / 2 + 3);
    final r = math.min(size.width / 2 - 12, size.height / 2 - 8);
    if (r <= 0) return;
    const start = math.pi * .75;
    const sweep = math.pi * 1.5;
    final rect = Rect.fromCircle(center: c, radius: r);
    final fraction = ((speed ?? 0).abs() / maxSpeed).clamp(0.0, 1.0);
    canvas.drawArc(
        rect,
        start,
        sweep,
        false,
        Paint()
          ..color = MongrelTheme.panelBorder
          ..style = PaintingStyle.stroke
          ..strokeWidth = 7);
    canvas.drawArc(
        rect,
        start,
        sweep * fraction,
        false,
        Paint()
          ..color = MongrelTheme.accent.withValues(alpha: .35)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 12
          ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 5));
    canvas.drawArc(
        rect,
        start,
        sweep * fraction,
        false,
        Paint()
          ..color = MongrelTheme.accent
          ..style = PaintingStyle.stroke
          ..strokeWidth = 7);
    for (var i = 0; i <= 30; i++) {
      final a = start + sweep * i / 30;
      final inner = r - (i % 5 == 0 ? 17 : 12);
      canvas.drawLine(
          c + Offset(math.cos(a), math.sin(a)) * inner,
          c + Offset(math.cos(a), math.sin(a)) * (r - 8),
          Paint()
            ..color = MongrelTheme.accent
                .withValues(alpha: i / 30 <= fraction ? .9 : .3)
            ..strokeWidth = 1);
    }
    canvas.drawCircle(
        c,
        r - 24,
        Paint()
          ..color = MongrelTheme.accent.withValues(alpha: .12)
          ..style = PaintingStyle.stroke);
    _text(canvas, telemetryText(speed), c - const Offset(0, 5),
        color: MongrelTheme.textPrimary, size: r > 65 ? 36 : 27);
    _text(canvas, 'M/S', c + const Offset(0, 22), size: 10);
    _text(canvas, mode, c + Offset(0, r - 2),
        color: MongrelTheme.accent, size: 11);
    _text(canvas, '0', c + Offset(-r * .72, r * .72 + 9), size: 8);
    _text(canvas, maxSpeed.round().toString(), c + Offset(r * .72, r * .72 + 9),
        size: 8);
  }

  @override
  bool shouldRepaint(covariant _VelocityPainter oldDelegate) =>
      oldDelegate.speed != speed ||
      oldDelegate.maxSpeed != maxSpeed ||
      oldDelegate.mode != mode;
}

class NavigationInstrument extends StatelessWidget {
  final Map<String, dynamic> ship;
  const NavigationInstrument({super.key, required this.ship});

  @override
  Widget build(BuildContext context) {
    final pitch = telemetryNumber(ship['pitch']);
    final roll = telemetryNumber(ship['roll']);
    final vs = telemetryNumber(ship['vertical_speed']) ?? 0;
    final speed = (telemetryNumber(ship['speed']) ?? 0).abs();
    final estimated =
        pitch ?? (math.atan2(vs, math.max(speed, 1)) * 180 / math.pi);
    return SingleChildScrollView(
      child: Column(children: [
        SizedBox(
            height: 112,
            width: double.infinity,
            child: CustomPaint(painter: _HorizonPainter(estimated, roll ?? 0))),
        const SizedBox(height: 5),
        Text(pitch == null ? 'FLIGHT PATH / ESTIMATED' : 'ATTITUDE',
            style: MongrelTheme.monoStyle(size: 8, spacing: .6)),
        const SizedBox(height: 6),
        HudValue('Altitude', telemetryText(ship['altitude'], suffix: ' m')),
        HudValue('Radar alt',
            telemetryText(ship['radar_altitude'], digits: 1, suffix: ' m')),
        HudValue('Vertical',
            telemetryText(ship['vertical_speed'], digits: 1, suffix: ' m/s')),
      ]),
    );
  }
}

class _HorizonPainter extends CustomPainter {
  final double pitch, roll;
  _HorizonPainter(this.pitch, this.roll);

  @override
  void paint(Canvas canvas, Size size) {
    final c = size.center(Offset.zero);
    final r = math.min(size.height / 2 - 2, size.width / 2 - 2);
    canvas.save();
    canvas.clipPath(Path()..addOval(Rect.fromCircle(center: c, radius: r)));
    canvas.drawCircle(
        c, r, Paint()..color = MongrelTheme.accent.withValues(alpha: .05));
    canvas.translate(c.dx, c.dy);
    canvas.rotate(-roll * math.pi / 180);
    for (var p = -60; p <= 60; p += 10) {
      final y = (pitch - p) * 1.5;
      final w = p == 0 ? r * 1.4 : (p % 20 == 0 ? 30.0 : 18.0);
      final paint = Paint()
        ..color = MongrelTheme.accent.withValues(alpha: p == 0 ? .8 : .4)
        ..strokeWidth = p == 0 ? 1.3 : 1;
      canvas.drawLine(Offset(-w, y), Offset(-9, y), paint);
      canvas.drawLine(Offset(9, y), Offset(w, y), paint);
      if (p != 0 && p % 20 == 0) {
        _text(canvas, '$p', Offset(w + 12, y), size: 8);
      }
    }
    canvas.restore();
    canvas.drawCircle(
        c,
        r,
        Paint()
          ..color = MongrelTheme.accent.withValues(alpha: .45)
          ..style = PaintingStyle.stroke);
    final marker = Path()
      ..moveTo(c.dx - 30, c.dy)
      ..lineTo(c.dx - 12, c.dy)
      ..lineTo(c.dx, c.dy + 6)
      ..lineTo(c.dx + 12, c.dy)
      ..lineTo(c.dx + 30, c.dy);
    canvas.drawPath(
        marker,
        Paint()
          ..color = MongrelTheme.statusWarn
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2);
    canvas.drawCircle(c, 2, Paint()..color = MongrelTheme.statusWarn);
  }

  @override
  bool shouldRepaint(covariant _HorizonPainter oldDelegate) =>
      oldDelegate.pitch != pitch || oldDelegate.roll != roll;
}

class ShipSystems extends StatelessWidget {
  final Map<String, dynamic> ship, countermeasures;
  const ShipSystems(
      {super.key, required this.ship, required this.countermeasures});

  @override
  Widget build(BuildContext context) {
    final power = ship['power'];
    final engines = ship['engines'];
    final decoy = countermeasures['decoy'] ?? ship['decoy'] ?? ship['decoys'];
    final noise = countermeasures['noise'] ?? ship['noise'];
    return SingleChildScrollView(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        HudBar(label: 'Hull integrity', value: ship['hull']),
        HudBar(label: 'Shields', value: shieldValue(ship)),
        HudBar(label: 'Hydrogen / H2', value: ship['fuel_h2']),
        HudBar(label: 'Quantum fuel', value: ship['fuel_qt']),
        if (power is num)
          HudBar(label: 'Power', value: power)
        else
          HudValue(
              'Power',
              power == null
                  ? '—'
                  : telemetryOn(power)
                      ? 'ONLINE'
                      : 'OFFLINE',
              color: telemetryOn(power)
                  ? MongrelTheme.statusOk
                  : MongrelTheme.textSecondary),
        HudValue(
            'Engines',
            engines == null
                ? '—'
                : telemetryOn(engines)
                    ? 'ONLINE'
                    : 'OFFLINE',
            color: telemetryOn(engines)
                ? MongrelTheme.statusOk
                : MongrelTheme.textSecondary),
        HudValue(
            'Landing gear',
            ship['gear'] == null
                ? '—'
                : ship['gear'] is bool
                    ? (ship['gear'] == true ? 'DEPLOYED' : 'RETRACTED')
                    : ship['gear'].toString().toUpperCase(),
            color: telemetryOn(ship['gear'])
                ? MongrelTheme.statusWarn
                : MongrelTheme.textPrimary),
        const SizedBox(height: 8),
        Row(children: [
          Expanded(child: _counter('DECOY', decoy)),
          const SizedBox(width: 8),
          Expanded(child: _counter('NOISE', noise)),
        ]),
      ]),
    );
  }

  Widget _counter(String label, dynamic value) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 8),
        decoration:
            BoxDecoration(border: Border.all(color: MongrelTheme.panelBorder)),
        child: Column(children: [
          Text(telemetryText(value),
              style: MongrelTheme.monoStyle(
                  size: 21, color: MongrelTheme.textPrimary, spacing: 0)),
          const SizedBox(height: 3),
          Text(label, style: MongrelTheme.monoStyle(size: 9)),
        ]),
      );
}

class PlayerVitals extends StatelessWidget {
  final Map<String, dynamic> player;
  const PlayerVitals({super.key, required this.player});

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      child: LayoutBuilder(builder: (context, c) {
        final bars = Column(children: [
          HudBar(label: 'Health', value: player['health']),
          HudBar(label: 'Oxygen', value: player['oxygen']),
          HudBar(label: 'Nutrition', value: player['hunger']),
          HudBar(label: 'Hydration', value: player['thirst']),
        ]);
        final details = Column(children: [
          Row(children: [
            const Icon(Icons.monitor_heart_outlined,
                size: 25, color: MongrelTheme.accent),
            const SizedBox(width: 8),
            Flexible(
                child: Text(telemetryText(player['heart_rate']),
                    style: MongrelTheme.monoStyle(
                        size: 28,
                        color: MongrelTheme.textPrimary,
                        spacing: 0))),
            const SizedBox(width: 5),
            Text('BPM', style: MongrelTheme.monoStyle(size: 9)),
          ]),
          const SizedBox(height: 4),
          SizedBox(
              height: 16,
              width: double.infinity,
              child: CustomPaint(
                  painter:
                      _PulsePainter(telemetryNumber(player['heart_rate'])))),
          const SizedBox(height: 4),
          _compactValue('Body temp',
              telemetryText(player['temperature'], digits: 1, suffix: '°C')),
          _compactValue(
              'External',
              telemetryText(player['external_temperature'],
                  digits: 1, suffix: '°C')),
          _compactValue('Gravity',
              telemetryText(player['gravity'], digits: 2, suffix: ' G')),
          if (player['radiation'] != null)
            _compactValue(
                'Radiation', telemetryText(player['radiation'], digits: 2)),
        ]);
        if (c.maxWidth >= 340) {
          return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(child: bars),
            const SizedBox(width: 20),
            Expanded(child: details),
          ]);
        }
        return Column(children: [bars, details]);
      }),
    );
  }
}

Widget _compactValue(String label, String value) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(children: [
        Expanded(
            child: Text(label.toUpperCase(),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: MongrelTheme.monoStyle(size: 10, spacing: .4))),
        const SizedBox(width: 6),
        Text(value,
            style: MongrelTheme.monoStyle(
                size: 11, color: MongrelTheme.textPrimary, spacing: 0)),
      ]),
    );

// Decorative pulse trace; the numeric heart rate above is live telemetry.
class _PulsePainter extends CustomPainter {
  final double? rate;
  _PulsePainter(this.rate);
  @override
  void paint(Canvas canvas, Size size) {
    final p = Path();
    final mid = size.height / 2;
    p.moveTo(0, mid);
    if (rate != null && rate! > 0) {
      for (var i = 0; i < 3; i++) {
        final x = size.width * i / 3;
        final w = size.width / 3;
        p.lineTo(x + w * .25, mid);
        p.lineTo(x + w * .35, mid - 3);
        p.lineTo(x + w * .43, mid + 3);
        p.lineTo(x + w * .5, 2);
        p.lineTo(x + w * .58, size.height - 2);
        p.lineTo(x + w * .66, mid);
        p.lineTo(x + w, mid);
      }
    } else {
      p.lineTo(size.width, mid);
    }
    canvas.drawPath(
        p,
        Paint()
          ..color = MongrelTheme.accent.withValues(alpha: .65)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.2);
  }

  @override
  bool shouldRepaint(covariant _PulsePainter oldDelegate) =>
      oldDelegate.rate != rate;
}
