import 'package:flutter/material.dart';
import '../theme/mongrel_theme.dart';

enum DamagePreview { live, healthy, damaged, destroyed }

class DamageEntry {
  final String id, label, status, severity;
  final double? health;
  final bool flashing;
  const DamageEntry({
    required this.id,
    required this.label,
    required this.status,
    required this.severity,
    this.health,
    this.flashing = false,
  });

  bool get isProblem =>
      severity == 'caution' ||
      severity == 'critical' ||
      severity == 'destroyed';

  Color get color => damageColor(severity);
}

Color damageColor(String severity) {
  switch (severity) {
    case 'nominal':
      return MongrelTheme.accent;
    case 'caution':
      return MongrelTheme.statusWarn;
    case 'critical':
      return MongrelTheme.statusCrit;
    case 'destroyed':
      return const Color(0xFF8F2435);
    default:
      return MongrelTheme.textSecondary;
  }
}

String healthSeverity(double? value) {
  if (value == null) return 'unknown';
  if (value <= 0) return 'destroyed';
  if (value < 30) return 'critical';
  if (value < 75) return 'caution';
  return 'nominal';
}

Color hullDamageColor(double? value) {
  switch (healthSeverity(value)) {
    case 'destroyed':
      return const Color(0xFF8F2435);
    case 'critical':
      return MongrelTheme.statusCrit;
    case 'caution':
      return value! >= 50
          ? Color.lerp(MongrelTheme.statusWarn, MongrelTheme.accent,
              ((value - 50) / 25).clamp(0.0, 1.0) * .45)!
          : MongrelTheme.statusWarn;
    case 'nominal':
      return MongrelTheme.accent;
    default:
      return MongrelTheme.textSecondary;
  }
}

class ShipDamage {
  final double? hull;
  final List<ShieldReading> shields;
  final List<DamageEntry> systems;
  final List<DamageEntry> parts;
  final List<DamageEntry> weapons;
  final Map<String, bool> power;

  const ShipDamage({
    required this.hull,
    required this.shields,
    required this.systems,
    required this.parts,
    required this.weapons,
    required this.power,
  });

  factory ShipDamage.fromShip(Map<String, dynamic> ship) {
    final d = telemetryMap(ship['damage']);
    final hull = telemetryNumber(d['hull'] ?? ship['hull']);
    final shields = <ShieldReading>[];
    final detailed = d['shield_faces'];
    if (detailed is List && detailed.isNotEmpty) {
      for (var i = 0; i < detailed.length; i++) {
        final f = telemetryMap(detailed[i]);
        shields.add(ShieldReading(
          _direction(f['direction']?.toString() ?? 'FACE ${i + 1}'),
          telemetryNumber(f['value']),
        ));
      }
    } else {
      shields.addAll(shieldReadings(ship));
    }

    final systems = <DamageEntry>[];
    final ann = telemetryMap(d['annunciators']);
    for (final e in ann.entries) {
      final a = telemetryMap(e.value);
      final state = a['state']?.toString();
      final severity = a['severity']?.toString() ?? 'unknown';
      if (state == null || state == 'UNSPECIFIED') continue;
      systems.add(DamageEntry(
        id: e.key,
        label: a['label']?.toString() ?? e.key.toUpperCase(),
        status: state.replaceAll('_', ' '),
        severity: severity,
        flashing: a['flashing'] == true,
      ));
    }

    // Only use explicit part data if a future telemetry source supplies it.
    final parts = <DamageEntry>[];
    final rawParts = d['parts'] ?? ship['parts'];
    if (rawParts is List) {
      for (final raw in rawParts) {
        final p = telemetryMap(raw);
        final id = (p['id'] ?? p['name'])?.toString();
        final h = telemetryNumber(p['health']);
        if (id == null || h == null) continue;
        final destroyed = p['destroyed'] == true || h <= 0;
        parts.add(DamageEntry(
          id: id.toLowerCase(),
          label: (p['name'] ?? id).toString().replaceAll('_', ' '),
          status: destroyed ? 'DESTROYED' : telemetryText(h, suffix: '%'),
          severity: destroyed ? 'destroyed' : healthSeverity(h),
          health: h,
        ));
      }
    }

    final weapons = <DamageEntry>[];
    if (d['weapons'] is List) {
      var i = 0;
      for (final raw in d['weapons'] as List) {
        final w = telemetryMap(raw);
        final powered = w['is_powered'];
        final ready = w['ready_to_fire'];
        weapons.add(DamageEntry(
          id: 'weapon_${i++}',
          label: w['name']?.toString() ?? 'Weapon',
          status: powered == false
              ? 'UNPOWERED'
              : ready == true
                  ? 'READY'
                  : powered == true
                      ? 'POWERED / NOT READY'
                      : 'UNKNOWN',
          severity: powered == true ? 'nominal' : 'off',
        ));
      }
    }
    final power = <String, bool>{};
    telemetryMap(d['power']).forEach((k, v) {
      if (v is bool) power[k] = v;
    });
    return ShipDamage(
      hull: hull,
      shields: shields,
      systems: systems,
      parts: parts,
      weapons: weapons,
      power: power,
    );
  }

  static String _direction(String s) {
    final u = s.toUpperCase();
    if (u == 'BACK') return 'REAR';
    return u;
  }

  DamageEntry? system(String id) {
    for (final s in systems) {
      if (s.id == id) return s;
    }
    return null;
  }

  List<DamageEntry> get problems => [
        ...parts.where((p) => p.isProblem),
        ...systems.where((s) => s.isProblem),
      ];

  int get shieldProblems =>
      shields.where((s) => s.value != null && s.value! < 30).length;
}

Map<String, dynamic> damagePreviewShip(
    Map<String, dynamic> source, DamagePreview preview) {
  if (preview == DamagePreview.live) return source;
  final damaged = preview != DamagePreview.healthy;
  final destroyed = preview == DamagePreview.destroyed;
  final hull = destroyed
      ? 0.0
      : damaged
          ? 46.0
          : 100.0;
  final faces = destroyed
      ? [0.0, 0.0, 0.0, 0.0]
      : damaged
          ? [100.0, 55.0, 18.0, 0.0]
          : [100.0, 100.0, 100.0, 100.0];
  const labels = {
    'pwr': 'Power',
    'wpn': 'Weapons',
    'thr': 'Thrusters',
    'shld': 'Shields',
    'cool': 'Cooling',
    'qdrv': 'Quantum drive',
    'radr': 'Radar',
    'hit': 'Projectile hit',
  };
  final ann = <String, dynamic>{};
  labels.forEach((key, label) {
    var state = 'NOMINAL';
    var severity = 'nominal';
    if (damaged && (key == 'thr' || key == 'shld')) {
      state = 'MAJOR_FLASHING';
      severity = 'critical';
    } else if (damaged && (key == 'cool' || key == 'hit')) {
      state = 'MINOR_ON';
      severity = 'caution';
    } else if (key == 'hit') {
      state = 'NOMINAL';
    }
    if (destroyed) {
      state = 'MAJOR_ON';
      severity = 'critical';
    }
    ann[key] = {
      'label': label,
      'state': state,
      'severity': severity,
      'flashing': state.endsWith('FLASHING'),
    };
  });
  return {
    ...source,
    'name': source['name'] ?? 'MISC_Razor_EX',
    'hull': hull,
    'shields': faces.reduce((a, b) => a + b) / faces.length,
    'shield_faces': faces,
    'power': !destroyed,
    'engines': !destroyed,
    'damage': {
      'hull': hull,
      'per_part_available': false,
      'annunciators': ann,
      'power': {
        'powerplants': !destroyed,
        'engines': !destroyed,
        'coolers': true,
        'shield_generators': !destroyed,
      },
      'weapons': [
        {
          'name': 'Preview weapon',
          'is_powered': !destroyed,
          'ready_to_fire': !destroyed
        }
      ],
    },
  };
}

class DamageBreakdown extends StatelessWidget {
  final ShipDamage damage;
  final bool simulated;
  final VoidCallback onToggle;
  const DamageBreakdown({
    super.key,
    required this.damage,
    required this.simulated,
    required this.onToggle,
  });

  @override
  Widget build(BuildContext context) {
    final problems = damage.problems;
    final hasData = damage.hull != null ||
        damage.systems.isNotEmpty ||
        damage.shields.any((s) => s.value != null);
    final off = damage.power.entries.where((e) => !e.value).toList();
    return Container(
      margin: const EdgeInsets.fromLTRB(10, 0, 10, 5),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
      decoration: BoxDecoration(
        color: const Color(0xCC06121A),
        border: Border.all(
          color: (problems.isNotEmpty
                  ? MongrelTheme.statusWarn
                  : MongrelTheme.panelBorder)
              .withValues(alpha: .55),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(children: [
            Expanded(
              child: Text(
                simulated
                    ? 'DAMAGE BREAKDOWN // SIMULATED'
                    : 'DAMAGE BREAKDOWN',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: MongrelTheme.monoStyle(
                  size: 9,
                  color:
                      simulated ? MongrelTheme.statusWarn : MongrelTheme.accent,
                  spacing: .6,
                ),
              ),
            ),
            InkWell(
              onTap: () => _details(context),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 2),
                child: Text('DETAILS',
                    style: MongrelTheme.monoStyle(size: 8, spacing: .4)),
              ),
            ),
            Tooltip(
              message: 'Collapse damage breakdown',
              child: InkWell(
                onTap: onToggle,
                child: const Icon(Icons.expand_more,
                    size: 15, color: MongrelTheme.textSecondary),
              ),
            ),
          ]),
          const SizedBox(height: 4),
          if (!hasData)
            Text('NO SHIP DAMAGE TELEMETRY',
                style: MongrelTheme.monoStyle(size: 9, spacing: .3))
          else ...[
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Wrap(
                spacing: 10,
                runSpacing: 3,
                children: [
                  _chip('HULL', damage.hull, hullDamageColor(damage.hull)),
                  for (final f in damage.shields)
                    _chip(f.label == 'ALL' ? 'SHIELD' : f.label, f.value,
                        MongrelTheme.healthColor(f.value)),
                ],
              ),
            ),
            const SizedBox(height: 4),
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 30),
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Wrap(
                  spacing: 9,
                  runSpacing: 3,
                  children: [
                    if (damage.hull != null && damage.hull! <= 0)
                      _label('HULL DESTROYED', MongrelTheme.statusCrit),
                    for (final p in problems)
                      _label(
                          '${p.label.toUpperCase()}: ${p.status}',
                          p.severity == 'destroyed'
                              ? MongrelTheme.statusCrit
                              : p.color),
                    if (problems.isEmpty &&
                        !(damage.hull != null && damage.hull! <= 0))
                      _label(
                        damage.systems.isEmpty
                            ? 'SUBSYSTEM STATUS NOT REPORTED'
                            : 'NO SUBSYSTEM WARNINGS',
                        damage.systems.isEmpty
                            ? MongrelTheme.textSecondary
                            : MongrelTheme.statusOk,
                      ),
                    if (off.isNotEmpty)
                      Tooltip(
                        message: off
                            .map(
                                (e) => e.key.replaceAll('_', ' ').toUpperCase())
                            .join(', '),
                        child: _label('${off.length} POWER GROUPS OFF',
                            MongrelTheme.textSecondary),
                      ),
                  ],
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _chip(String label, double? value, Color color) =>
      _label('$label ${telemetryText(value, suffix: "%")}', color);

  Widget _label(String text, Color color) => Text(text,
      style: MongrelTheme.monoStyle(size: 9, color: color, spacing: .2));

  void _details(BuildContext context) {
    Widget row(String label, String value, Color color) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: Row(children: [
            Expanded(
                child: Text(label.toUpperCase(),
                    style: MongrelTheme.monoStyle(size: 11, spacing: .2))),
            const SizedBox(width: 12),
            Flexible(
                child: Text(value,
                    textAlign: TextAlign.right,
                    style: MongrelTheme.monoStyle(
                        size: 11, color: color, spacing: .2))),
          ]),
        );
    showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        backgroundColor: MongrelTheme.panel,
        title: Text(
            simulated ? 'SIMULATED DAMAGE DETAILS' : 'SHIP DAMAGE DETAILS',
            style:
                MongrelTheme.monoStyle(size: 14, color: MongrelTheme.accent)),
        content: SizedBox(
          width: 480,
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              mainAxisSize: MainAxisSize.min,
              children: [
                row('Hull', telemetryText(damage.hull, suffix: '%'),
                    hullDamageColor(damage.hull)),
                for (final f in damage.shields)
                  row('Shield ${f.label}', telemetryText(f.value, suffix: '%'),
                      MongrelTheme.healthColor(f.value)),
                if (damage.parts.isNotEmpty) ...[
                  const Divider(),
                  for (final p in damage.parts) row(p.label, p.status, p.color),
                ],
                if (damage.systems.isNotEmpty) ...[
                  const Divider(),
                  for (final s in damage.systems)
                    row(s.label, s.status, s.color),
                ],
                if (damage.power.isNotEmpty) ...[
                  const Divider(),
                  Text('POWER SWITCHES',
                      style: MongrelTheme.monoStyle(
                          size: 10, color: MongrelTheme.accent)),
                  for (final p in damage.power.entries)
                    row(
                        p.key.replaceAll('_', ' '),
                        p.value ? 'ON' : 'OFF',
                        p.value
                            ? MongrelTheme.accent
                            : MongrelTheme.textSecondary),
                ],
                if (damage.weapons.isNotEmpty) ...[
                  const Divider(),
                  for (final w in damage.weapons)
                    row(w.label, w.status, w.color),
                ],
                const SizedBox(height: 12),
                Text(
                  damage.parts.isEmpty
                      ? 'The game reports overall hull health, shield faces and subsystem warnings. It does not report health for individual wings or hull sections. Marker positions are schematic.'
                      : 'Part colors reflect the reported part health.',
                  style: const TextStyle(
                      fontSize: 11, color: MongrelTheme.textSecondary),
                ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: const Text('CLOSE')),
        ],
      ),
    );
  }
}
