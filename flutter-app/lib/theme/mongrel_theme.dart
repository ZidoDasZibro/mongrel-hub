import 'package:flutter/material.dart';

double? telemetryNumber(dynamic v) {
  double? n;
  if (v is num) {
    n = v.toDouble();
  } else if (v is String) {
    n = double.tryParse(v);
  }
  return n != null && n.isFinite ? n : null;
}

String telemetryText(dynamic v, {int digits = 0, String suffix = ''}) {
  final n = telemetryNumber(v);
  if (n == null) return v == null ? '—' : '$v$suffix';
  final clean = n.abs() <
          .5 *
              (digits == 0
                  ? 1
                  : digits == 1
                      ? .1
                      : .01)
      ? 0.0
      : n;
  return '${clean.toStringAsFixed(digits)}$suffix';
}

bool telemetryOn(dynamic v) {
  if (v is bool) return v;
  if (v is num) return v > 0;
  if (v is String) {
    return const [
      'true',
      'on',
      'online',
      'active',
      'enabled',
      'deployed',
      'down',
      '1'
    ].contains(v.toLowerCase());
  }
  return false;
}

Map<String, dynamic> telemetryMap(dynamic v) =>
    v is Map ? Map<String, dynamic>.from(v) : <String, dynamic>{};

class ShieldReading {
  final String label;
  final double? value;
  const ShieldReading(this.label, this.value);
}

List<ShieldReading> shieldReadings(Map<String, dynamic> ship) {
  final overall = telemetryNumber(ship['shields']);
  final f = ship['shield_faces'];
  const labels = ['FRONT', 'REAR', 'LEFT', 'RIGHT', 'TOP', 'BOTTOM'];
  if (f is Map && f.isNotEmpty) {
    return f.entries.map((e) {
      final v = e.value;
      return ShieldReading(
          e.key.toString().toUpperCase(),
          telemetryNumber(
              v is Map ? (v['percent'] ?? v['value'] ?? v['level']) : v));
    }).toList();
  }
  if (f is List && f.isNotEmpty) {
    return List.generate(f.length, (i) {
      final v = f[i];
      final label = f.length == 1
          ? 'ALL'
          : i < labels.length
              ? labels[i]
              : 'FACE ${i + 1}';
      if (v is Map) {
        return ShieldReading(
            (v['name'] ?? v['face'] ?? label).toString().toUpperCase(),
            telemetryNumber(v['percent'] ?? v['value'] ?? v['level']));
      }
      return ShieldReading(label, telemetryNumber(v));
    });
  }
  final named = <ShieldReading>[];
  for (final l in labels) {
    final v = telemetryNumber(ship['shield_${l.toLowerCase()}']);
    if (v != null) named.add(ShieldReading(l, v));
  }
  if (named.isNotEmpty) return named;
  return [ShieldReading('ALL', overall)];
}

double? shieldValue(Map<String, dynamic> ship) {
  final direct = telemetryNumber(ship['shields']);
  if (direct != null) return direct;
  final values =
      shieldReadings(ship).map((e) => e.value).whereType<double>().toList();
  if (values.isEmpty) return null;
  return values.reduce((a, b) => a + b) / values.length;
}

/// Original cockpit theme inspired by dark, cyan Star Citizen MFDs.
class MongrelTheme {
  static const Color background = Color(0xFF03080D);
  static const Color panel = Color(0xFF09151D);
  static const Color panelBorder = Color(0xFF183744);
  static const Color accent = Color(0xFF5FD8F5);
  static const Color accentDim = Color(0xFF22AFC9);
  static const Color statusOk = Color(0xFF65E6B5);
  static const Color statusWarn = Color(0xFFFFB63F);
  static const Color statusCrit = Color(0xFFFF4C5F);
  static const Color textPrimary = Color(0xFFEAF6FB);
  static const Color textSecondary = Color(0xFF8FAAB5);
  static const String mono = 'monospace';

  static Color healthColor(double? value) {
    if (value == null) return textSecondary;
    if (value >= 75) return accent;
    if (value >= 50) return Color.lerp(statusWarn, accent, (value - 50) / 25)!;
    if (value >= 25) {
      return Color.lerp(statusCrit, statusWarn, (value - 25) / 25)!;
    }
    return statusCrit;
  }

  static TextStyle monoStyle(
          {double size = 11,
          Color color = textSecondary,
          FontWeight weight = FontWeight.w500,
          double spacing = .8}) =>
      TextStyle(
          fontFamily: mono,
          fontSize: size,
          color: color,
          fontWeight: weight,
          letterSpacing: spacing,
          height: 1.15);

  static ThemeData get dark {
    return ThemeData(
      brightness: Brightness.dark,
      scaffoldBackgroundColor: background,
      colorScheme: const ColorScheme.dark(
        primary: accent,
        secondary: accentDim,
        surface: panel,
        error: statusCrit,
        onPrimary: Colors.black,
        onSurface: textPrimary,
      ),
      textTheme: const TextTheme(
        titleLarge: TextStyle(
            color: textPrimary,
            fontWeight: FontWeight.w600,
            letterSpacing: 0.5),
        titleMedium: TextStyle(color: textPrimary, fontWeight: FontWeight.w500),
        bodyMedium: TextStyle(color: textSecondary),
        bodySmall: TextStyle(color: textSecondary, fontSize: 12),
        labelLarge: TextStyle(
            color: accent, fontWeight: FontWeight.w600, letterSpacing: 1.2),
      ),
      tooltipTheme: TooltipThemeData(
        decoration:
            BoxDecoration(color: panel, border: Border.all(color: panelBorder)),
        textStyle: monoStyle(color: textPrimary),
      ),
      cardTheme: const CardThemeData(
        color: panel,
        elevation: 0,
        shape: BeveledRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(10)),
          side: BorderSide(color: panelBorder, width: 1),
        ),
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: background,
        foregroundColor: textPrimary,
        elevation: 0,
        titleTextStyle: TextStyle(
          color: accent,
          fontSize: 16,
          fontWeight: FontWeight.w700,
          letterSpacing: 2,
        ),
      ),
    );
  }
}
