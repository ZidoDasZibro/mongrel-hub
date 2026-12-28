import 'dart:convert';
import 'dart:math' as math;

class V3 {
  final double x, y, z;
  const V3(this.x, this.y, this.z);
  V3 operator +(V3 o) => V3(x + o.x, y + o.y, z + o.z);
  V3 operator -(V3 o) => V3(x - o.x, y - o.y, z - o.z);
  V3 operator *(double s) => V3(x * s, y * s, z * s);
  double dot(V3 o) => x * o.x + y * o.y + z * o.z;
  V3 cross(V3 o) => V3(y * o.z - z * o.y, z * o.x - x * o.z, x * o.y - y * o.x);
  double get length => math.sqrt(dot(this));
  V3 get unit {
    final l = length;
    return l < 1e-9 ? const V3(0, 1, 0) : this * (1 / l);
  }
}

enum ShipPart { hull, wing, canopy, engine, detail, gear }

class MeshFace {
  final List<int> indices;
  final ShipPart part;
  const MeshFace(this.indices, this.part);
}

class ShipMesh {
  final String id, label, category;
  final List<V3> vertices;
  final List<MeshFace> faces;
  final List<V3> engines;
  final double engineRadius;
  final bool imported;
  final V3 extent;
  final String? source, modelName;
  final double rightX;

  ShipMesh({
    required this.id,
    required this.label,
    required this.category,
    required this.vertices,
    required this.faces,
    required this.engines,
    this.engineRadius = .13,
    this.imported = false,
    this.source,
    this.modelName,
    this.rightX = 1,
  }) : extent = _extent(vertices);

  static V3 _extent(List<V3> vs) {
    var x = .1, y = .1, z = .1;
    for (final v in vs) {
      if (v.x.isFinite) x = math.max(x, v.x.abs());
      if (v.y.isFinite) y = math.max(y, v.y.abs());
      if (v.z.isFinite) z = math.max(z, v.z.abs());
    }
    return V3(x, y, z);
  }

  static bool _validCoordinate(V3 v) =>
      v.x.isFinite &&
      v.y.isFinite &&
      v.z.isFinite &&
      v.x.abs() <= 1e12 &&
      v.y.abs() <= 1e12 &&
      v.z.abs() <= 1e12;

  /// Centers and scales geometry. Coordinates: +X right, +Y up, +Z nose.
  ShipMesh normalized() {
    if (vertices.isEmpty || faces.isEmpty) {
      throw const FormatException('Mesh has no geometry');
    }
    var lo = vertices.first, hi = vertices.first;
    for (final v in vertices) {
      if (!_validCoordinate(v)) {
        throw const FormatException('Invalid vertex');
      }
      lo = V3(math.min(lo.x, v.x), math.min(lo.y, v.y), math.min(lo.z, v.z));
      hi = V3(math.max(hi.x, v.x), math.max(hi.y, v.y), math.max(hi.z, v.z));
    }
    for (final f in faces) {
      if (f.indices.length < 3 ||
          f.indices.length > 256 ||
          f.indices.any((i) => i < 0 || i >= vertices.length)) {
        throw const FormatException('Invalid face');
      }
    }
    if (engines.any((e) => !_validCoordinate(e)) ||
        !engineRadius.isFinite ||
        engineRadius < 0) {
      throw const FormatException('Invalid engine geometry');
    }
    final c = (lo + hi) * .5;
    final d = hi - lo;
    final largest = math.max(d.x, math.max(d.y, d.z));
    if (largest <= 1e-9) throw const FormatException('Degenerate mesh');
    final s = 3.6 / largest;
    return ShipMesh(
      id: id,
      label: label,
      category: category,
      vertices: vertices.map((v) => (v - c) * s).toList(growable: false),
      faces: faces,
      engines: engines.map((v) => (v - c) * s).toList(growable: false),
      engineRadius: engineRadius * s,
      imported: imported,
      source: source,
      modelName: modelName,
      rightX: rightX,
    );
  }
}

class ShipIdentity {
  final String raw, name, manufacturer, manufacturerCode, kind;
  const ShipIdentity(
      this.raw, this.name, this.manufacturer, this.manufacturerCode, this.kind);

  static const manufacturers = <String, String>{
    'MISC': 'MUSASHI INDUSTRIAL',
    'ESPR': 'ESPERIA',
    'AEGS': 'AEGIS DYNAMICS',
    'ANVL': 'ANVIL AEROSPACE',
    'DRAK': 'DRAKE INTERPLANETARY',
    'RSI': 'ROBERTS SPACE INDUSTRIES',
    'ORIG': 'ORIGIN JUMPWORKS',
    'CRUS': 'CRUSADER INDUSTRIES',
    'CNOU': 'CONSOLIDATED OUTLAND',
    'ARGO': 'ARGO ASTRONAUTICS',
    'GRIN': 'GREYCAT INDUSTRIAL',
    'TMBL': 'TUMBRIL LAND SYSTEMS',
    'XIAN': 'AOPOA',
    'BANU': 'BANU',
    'GAMA': 'GATA',
    'KRIG': 'KRUGER INTERGALACTIC',
    'MRAI': 'MIRA AI',
  };

  String get key => raw.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), '_');

  factory ShipIdentity.parse(String? input) {
    final raw = (input ?? '').trim();
    if (raw.isEmpty) {
      return const ShipIdentity(
          '', 'NO SHIP', 'AWAITING TELEMETRY', '', 'fighter');
    }
    final parts =
        raw.split(RegExp(r'[_\s-]+')).where((p) => p.isNotEmpty).toList();
    final first = parts.isEmpty ? '' : parts.first.toUpperCase();
    final known = manufacturers.containsKey(first);
    final words = known ? parts.skip(1).toList() : parts;
    final name = words.join(' ').toUpperCase();
    final n = raw.toLowerCase();
    bool has(List<String> keys) => keys.any(n.contains);
    String kind;
    if (has(['razor'])) {
      kind = 'razor';
    } else if (has(['prowler'])) {
      kind = 'prowler';
    } else if (has(
        ['prospector', 'mole', 'vulture', 'reclaimer', 'mining', 'salvage'])) {
      kind = 'mining';
    } else if (has([
      'idris',
      'polaris',
      'hammerhead',
      'javelin',
      'carrack',
      '890',
      'perseus',
      'corvette',
      'odyssey'
    ])) {
      kind = 'corvette';
    } else if (has([
      'valkyrie',
      'dropship',
      'terrapin',
      'cutlass_steel',
      'cutlass steel'
    ])) {
      kind = 'dropship';
    } else if (has([
      'hull',
      'caterpillar',
      'hercules',
      'freelancer',
      'nomad',
      'raft',
      'starfarer',
      'mercury',
      'cargo',
      'taurus'
    ])) {
      kind = 'cargo';
    } else if (has([
      'constellation',
      'corsair',
      'vanguard',
      'redeemer',
      'scorpius',
      'hurricane',
      'cutlass',
      'retaliator',
      'heavy',
      'f8',
      'guardian',
      'zeus'
    ])) {
      kind = 'heavy';
    } else {
      kind = 'fighter';
    }
    return ShipIdentity(
        raw,
        name.isEmpty ? raw.toUpperCase() : name,
        known ? manufacturers[first]! : 'STAR CITIZEN',
        known ? first : '',
        kind);
  }
}

class _Builder {
  final vertices = <V3>[];
  final faces = <MeshFace>[];
  final engines = <V3>[];

  int add(V3 v) {
    vertices.add(v);
    return vertices.length - 1;
  }

  void rings(List<List<V3>> rs, ShipPart part) {
    final ids = rs.map((r) => r.map(add).toList()).toList();
    final n = rs.first.length;
    for (var j = 0; j < ids.length - 1; j++) {
      for (var i = 0; i < n; i++) {
        final k = (i + 1) % n;
        faces.add(MeshFace(
            [ids[j][i], ids[j][k], ids[j + 1][k], ids[j + 1][i]], part));
      }
    }
    faces.add(MeshFace(ids.first.reversed.toList(), part));
    faces.add(MeshFace(ids.last, part));
  }

  /// Sections are [z, half-width, half-height, optional y offset].
  void loft(List<List<double>> sections,
      {double x = 0,
      double y = 0,
      int sides = 8,
      ShipPart part = ShipPart.hull}) {
    final rs = <List<V3>>[];
    for (final s in sections) {
      final ring = <V3>[];
      for (var i = 0; i < sides; i++) {
        final a = (i + .5) * 2 * math.pi / sides;
        ring.add(V3(x + math.cos(a) * s[1],
            y + (s.length > 3 ? s[3] : 0) + math.sin(a) * s[2], s[0]));
      }
      rs.add(ring);
    }
    rings(rs, part);
  }

  void beam(V3 a, V3 b, double ra, double rb,
      {int sides = 6, ShipPart part = ShipPart.detail}) {
    final axis = (b - a).unit;
    final ref = axis.y.abs() < .9 ? const V3(0, 1, 0) : const V3(1, 0, 0);
    final u = axis.cross(ref).unit;
    final v = axis.cross(u).unit;
    List<V3> ring(V3 c, double r) => List.generate(sides, (i) {
          final t = i * 2 * math.pi / sides;
          return c + u * (math.cos(t) * r) + v * (math.sin(t) * r);
        });
    rings([ring(a, ra), ring(b, rb)], part);
  }

  void box(double x, double y, double z, double w, double h, double l,
      {ShipPart part = ShipPart.detail, double taper = 1}) {
    loft([
      [z - l / 2, w / 2, h / 2],
      [z + l / 2, w / 2 * taper, h / 2 * taper],
    ], x: x, y: y, sides: 4, part: part);
  }

  /// Horizontal plate; outline entries are [x, z, optional y].
  void wing(List<List<double>> outline, double side,
      {double y = 0, double thickness = .07, ShipPart part = ShipPart.wing}) {
    final top = <int>[], bottom = <int>[];
    for (final p in outline) {
      final py = y + (p.length > 2 ? p[2] : 0);
      top.add(add(V3(p[0] * side, py + thickness / 2, p[1])));
      bottom.add(add(V3(p[0] * side, py - thickness / 2, p[1])));
    }
    for (var i = 1; i < outline.length - 1; i++) {
      faces.add(MeshFace([top[0], top[i], top[i + 1]], part));
      faces.add(MeshFace([bottom[0], bottom[i + 1], bottom[i]], part));
    }
    for (var i = 0; i < outline.length; i++) {
      final j = (i + 1) % outline.length;
      faces.add(MeshFace([top[i], bottom[i], bottom[j], top[j]], part));
    }
  }

  /// Vertical fin; outline entries are [z, y].
  void fin(double x, List<List<double>> outline,
      {double y = 0, double cant = 0, double thickness = .06}) {
    final a = <int>[], b = <int>[];
    for (final p in outline) {
      a.add(add(V3(x + p[1] * cant - thickness / 2, y + p[1], p[0])));
      b.add(add(V3(x + p[1] * cant + thickness / 2, y + p[1], p[0])));
    }
    faces.add(MeshFace(a, ShipPart.wing));
    faces.add(MeshFace(b.reversed.toList(), ShipPart.wing));
    for (var i = 0; i < outline.length; i++) {
      final j = (i + 1) % outline.length;
      faces.add(MeshFace([a[i], a[j], b[j], b[i]], ShipPart.wing));
    }
  }

  void nacelle(double x, double y, double rear, double length, double r,
      {bool pointed = true}) {
    loft([
      [rear, r * .78, r * .78],
      [rear + length * .08, r, r],
      [rear + length * .22, r * 1.04, r * .94],
      [rear + length * .28, r * .88, r * .82],
      [rear + length * .72, r * .94, r * .86],
      [rear + length * .86, r * .8, r * .7],
      [rear + length, pointed ? r * .12 : r * .62, pointed ? r * .12 : r * .5],
    ], x: x, y: y, sides: 10, part: ShipPart.engine);
    loft([
      [rear - .12, r * .88, r * .88],
      [rear, r * .65, r * .65],
    ], x: x, y: y, sides: 10, part: ShipPart.detail);
    engines.add(V3(x, y, rear - .13));
  }

  void canopy(double z, double y, double w, double l) {
    loft([
      [z - l * .5, w * .35, .025],
      [z - l * .25, w * .85, w * .48],
      [z, w, w * .7],
      [z + l * .25, w * .78, w * .48],
      [z + l * .5, w * .15, .02],
    ], y: y, sides: 8, part: ShipPart.canopy);
  }

  void turret(double x, double y, double z, {double scale = 1}) {
    loft([
      [z - .16 * scale, .13 * scale, .07 * scale],
      [z, .2 * scale, .13 * scale],
      [z + .16 * scale, .12 * scale, .07 * scale],
    ], x: x, y: y, part: ShipPart.detail);
    for (final s in [-1.0, 1.0]) {
      beam(
          V3(x + s * .07 * scale, y + .03, z),
          V3(x + s * .07 * scale, y + .03, z + .48 * scale),
          .028 * scale,
          .02 * scale,
          sides: 4);
    }
  }

  void gear(double width, double bottom) {
    for (final p in [
      V3(-width, 0, -.65),
      V3(width, 0, -.65),
      const V3(0, 0, .85)
    ]) {
      final top = V3(p.x, -.08, p.z);
      final foot = V3(p.x * 1.12, bottom, p.z + .08);
      beam(top, foot, .045, .035, sides: 4, part: ShipPart.gear);
      beam(top + const V3(0, 0, -.22), foot, .025, .025,
          sides: 4, part: ShipPart.gear);
      box(foot.x, bottom, foot.z, .2, .035, .3, part: ShipPart.gear);
    }
  }
}

class ShipMeshes {
  static final Map<String, ShipMesh> _cache = {};

  static const categories = <String, String>{
    'razor': 'LIGHT RACER / EXPLORER',
    'prowler': 'STEALTH DROPSHIP',
    'fighter': 'LIGHT FIGHTER',
    'heavy': 'HEAVY FIGHTER',
    'dropship': 'TROOP TRANSPORT',
    'cargo': 'FREIGHT TRANSPORT',
    'mining': 'INDUSTRIAL / MINING',
    'corvette': 'CAPITAL / CORVETTE',
  };

  static ShipMesh forShip(String? name) {
    final id = ShipIdentity.parse(name);
    final cacheKey = '${id.kind}:${id.manufacturerCode}';
    return _cache.putIfAbsent(cacheKey, () => _build(id));
  }

  static ShipMesh _build(ShipIdentity id) {
    final b = _Builder();
    switch (id.kind) {
      case 'razor':
        _razor(b);
        break;
      case 'prowler':
        _prowler(b);
        break;
      case 'heavy':
        _heavy(b);
        break;
      case 'dropship':
        _dropship(b);
        break;
      case 'cargo':
        _cargo(b);
        break;
      case 'mining':
        _mining(b);
        break;
      case 'corvette':
        _corvette(b);
        break;
      default:
        _fighter(b, id.manufacturerCode);
    }
    return ShipMesh(
      id: id.kind,
      label: categories[id.kind] ?? 'SPACECRAFT',
      category: categories[id.kind] ?? 'SPACECRAFT',
      vertices: b.vertices,
      faces: b.faces,
      engines: b.engines,
    ).normalized();
  }

  static void _razor(_Builder b) {
    b.loft([
      [-1.35, .16, .12],
      [-1.05, .27, .18],
      [-.45, .32, .22],
      [.15, .31, .21],
      [.65, .23, .15, -.02],
      [1.25, .12, .09, -.04],
      [1.85, .015, .015, -.05],
    ], sides: 10);
    b.canopy(.48, .16, .22, 1.05);
    b.loft([
      [-1.2, .07, .05],
      [-.65, .12, .13],
      [-.1, .08, .08],
    ], y: .2, part: ShipPart.detail);
    for (final s in [-1.0, 1.0]) {
      b.wing([
        [.22, .35],
        [.65, .05, -.02],
        [1.12, -.2, .02],
        [1.25, -.85, .02],
        [.65, -.7, -.02],
        [.22, -.95],
      ], s, thickness: .08);
      // Long racing outriggers give the Razor its open trident silhouette.
      b.loft([
        [-1.55, .13, .12],
        [-1.25, .22, .18],
        [-.65, .23, .17],
        [-.05, .17, .12, .02],
        [.65, .10, .08, .04],
        [1.18, .025, .025, .06],
      ], x: s * 1.12, y: .02, sides: 8, part: ShipPart.hull);
      b.nacelle(s * 1.12, .02, -1.72, .65, .19, pointed: false);
      b.wing([
        [1.2, -.35],
        [1.65, -.85, .12],
        [1.72, -1.25, .16],
        [1.25, -1.05],
      ], s, thickness: .045);
      b.fin(
          s * 1.12,
          [
            [-.55, 0],
            [-1.25, .48],
            [-1.5, .5],
            [-1.4, 0]
          ],
          y: .14,
          cant: s * .65);
      b.wing([
        [.2, .95, -.04],
        [.52, .48, -.06],
        [.48, .25, -.05],
        [.22, .4],
      ], s, thickness: .035);
      for (var i = 0; i < 4; i++) {
        b.box(s * .3, .08, -.25 - i * .18, .08, .08, .09);
      }
      b.beam(V3(s * .35, .2, -.9), V3(s * .35, .62, -1.15), .018, .008,
          sides: 4);
    }
    b.nacelle(0, 0, -1.55, .35, .16, pointed: false);
    b.gear(.65, -.52);
  }

  static void _prowler(_Builder b) {
    b.loft([
      [-1.45, .35, .18],
      [-1.05, .65, .32],
      [-.35, .72, .38],
      [.35, .55, .3],
      [.95, .32, .18, -.04],
      [1.4, .04, .04, -.08],
    ], sides: 10);
    b.canopy(.65, .23, .29, .85);
    for (final s in [-1.0, 1.0]) {
      // Curved Tevarin blades sweep outward and hook forward.
      const centers = [
        [.45, -.15, .0, .65],
        [.95, -.65, .03, .62],
        [1.4, -.85, .12, .52],
        [1.75, -.55, .24, .4],
        [1.9, .05, .32, .28],
        [1.78, .75, .34, .16],
        [1.5, 1.35, .28, .025],
      ];
      final rs = <List<V3>>[];
      for (var i = 0; i < centers.length; i++) {
        final c = centers[i];
        final prev = centers[math.max(0, i - 1)];
        final next = centers[math.min(centers.length - 1, i + 1)];
        final dx = next[0] - prev[0], dz = next[1] - prev[1];
        final len = math.sqrt(dx * dx + dz * dz);
        final px = -dz / len, pz = dx / len;
        final w = c[3];
        rs.add([
          V3(s * (c[0] + px * w), c[2], c[1] + pz * w),
          V3(s * c[0], c[2] + .12 + w * .18, c[1]),
          V3(s * (c[0] - px * w), c[2], c[1] - pz * w),
          V3(s * c[0], c[2] - .08 - w * .12, c[1]),
        ]);
      }
      b.rings(rs, ShipPart.wing);
      b.nacelle(s * .62, -.02, -1.65, 1.25, .29);
      b.nacelle(s * 1.35, .02, -1.35, .85, .19);
      b.loft([
        [-.8, .12, .12],
        [-.3, .24, .2],
        [.45, .2, .16],
        [.95, .03, .04],
      ], x: s * .72, y: -.12, part: ShipPart.detail);
      b.fin(
          s * .4,
          [
            [-.2, 0],
            [-1.0, .48],
            [-1.45, .55],
            [-1.2, 0]
          ],
          y: .25,
          cant: s * .8);
      b.beam(V3(s * .4, -.15, .65), V3(s * .55, -.18, 1.55), .07, .015);
    }
    b.box(0, -.32, -.35, .75, .12, 1.1);
    b.gear(.65, -.62);
  }

  static void _fighter(_Builder b, String maker) {
    final wide = maker == 'DRAK'
        ? 1.12
        : maker == 'ORIG'
            ? .92
            : 1.0;
    b.loft([
      [-1.4, .25, .16],
      [-1.0, .4, .23],
      [-.3, .43, .25],
      [.4, .32, .2],
      [1.1, .18, .12, -.03],
      [1.8, .015, .02, -.05],
    ], sides: 8);
    b.canopy(.45, .17, .23, 1.0);
    for (final s in [-1.0, 1.0]) {
      b.wing([
        [.25, .65],
        [.85 * wide, -.1, -.04],
        [1.65 * wide, -.65, .08],
        [1.55 * wide, -1.05, .08],
        [.8, -.85],
        [.25, -1.1],
      ], s, thickness: .09);
      b.nacelle(s * .65, -.02, -1.55, 1.65, .23);
      b.fin(
          s * .7,
          [
            [-.45, 0],
            [-1.15, .62],
            [-1.45, .65],
            [-1.35, 0]
          ],
          y: .12,
          cant: s * .4);
      b.beam(V3(s * 1.3, .02, -.65), V3(s * 1.3, .02, .65), .065, .025);
      b.wing([
        [.25, 1.0],
        [.65, .65],
        [.6, .45],
        [.25, .55]
      ], s, thickness: .04);
      for (var i = 0; i < 3; i++) {
        b.box(s * .22, .23, -.35 - i * .22, .2, .035, .1);
      }
    }
    b.gear(.6, -.5);
  }

  static void _heavy(_Builder b) {
    b.loft([
      [-1.5, .4, .25],
      [-1.0, .65, .34],
      [0, .7, .36],
      [.7, .5, .27],
      [1.3, .3, .16, -.04],
      [1.75, .06, .06, -.06],
    ], sides: 8);
    b.canopy(.75, .25, .3, .85);
    for (final s in [-1.0, 1.0]) {
      b.wing([
        [.4, .5],
        [1.5, -.15, -.08],
        [1.65, -1.15, -.08],
        [.4, -1.2]
      ], s, thickness: .14);
      b.nacelle(s * 1.25, .08, -1.65, 1.8, .28);
      b.nacelle(s * .55, -.12, -1.8, 1.0, .23, pointed: false);
      b.fin(
          s * 1.25,
          [
            [-.5, 0],
            [-1.2, .55],
            [-1.6, .5],
            [-1.5, 0]
          ],
          y: .25,
          cant: s * .25);
      b.beam(V3(s * .85, -.1, -.1), V3(s * .85, -.1, 1.45), .09, .04);
      b.box(s * .4, .32, -.65, .25, .12, .8);
    }
    b.turret(0, .4, -.35, scale: 1.2);
    b.turret(0, -.4, .1);
    b.gear(.85, -.62);
  }

  static void _dropship(_Builder b) {
    b.loft([
      [-1.5, .65, .35],
      [-1.1, .85, .48],
      [.4, .85, .48],
      [1.0, .65, .35],
      [1.5, .3, .18, -.08],
      [1.65, .12, .1, -.1],
    ], sides: 8);
    b.canopy(.95, .3, .43, .7);
    for (final s in [-1.0, 1.0]) {
      b.wing([
        [.6, .65],
        [1.65, .35, .12],
        [1.8, -.65, .12],
        [.6, -1.0]
      ], s, thickness: .16);
      b.nacelle(s * 1.5, .08, -1.35, 1.65, .34, pointed: false);
      b.box(s * .88, -.05, -.1, .3, .55, 1.6, part: ShipPart.hull);
      for (var i = 0; i < 4; i++) {
        b.box(s * 1.04, .0, .45 - i * .35, .04, .3, .2);
      }
      b.fin(
          s * .65,
          [
            [-.65, 0],
            [-1.2, .7],
            [-1.6, .7],
            [-1.5, 0]
          ],
          y: .3,
          cant: s * .3);
    }
    b.box(0, -.05, -1.55, 1.0, .5, .12);
    b.turret(0, .52, -.1);
    b.gear(.9, -.75);
  }

  static void _cargo(_Builder b) {
    b.loft([
      [-1.7, .3, .25],
      [-.8, .32, .28],
      [.65, .3, .25],
      [1.0, .55, .32],
      [1.45, .48, .25],
      [1.8, .18, .12, -.06],
    ], sides: 8);
    b.canopy(1.2, .25, .34, .65);
    for (final s in [-1.0, 1.0]) {
      b.beam(V3(s * .85, 0, -1.6), V3(s * .85, 0, 1.0), .1, .1, sides: 6);
      for (var i = 0; i < 3; i++) {
        final z = -1.05 + i * .72;
        b.loft([
          [z - .32, .38, .36],
          [z - .26, .43, .42],
          [z + .26, .43, .42],
          [z + .32, .38, .36],
        ],
            x: s * .5,
            y: -.02,
            sides: 4,
            part: i == 1 ? ShipPart.detail : ShipPart.hull);
      }
      b.wing([
        [.3, -.8],
        [1.5, -1.0],
        [1.5, -1.5],
        [.3, -1.6]
      ], s, thickness: .15);
      b.nacelle(s * 1.3, 0, -1.9, 1.25, .3, pointed: false);
      b.fin(
          s * .8,
          [
            [-1.0, 0],
            [-1.5, .55],
            [-1.8, .55],
            [-1.7, 0]
          ],
          y: .25);
    }
    b.gear(.9, -.7);
  }

  static void _mining(_Builder b) {
    b.loft([
      [-1.4, .4, .3],
      [-.9, .7, .45],
      [-.1, .65, .45],
      [.5, .45, .32],
      [.9, .3, .2],
    ], sides: 8);
    b.canopy(.4, .3, .32, .8);
    b.beam(const V3(0, -.05, .6), const V3(0, -.12, 1.35), .2, .13, sides: 8);
    b.beam(const V3(0, -.12, 1.35), const V3(0, -.12, 1.85), .13, .04,
        sides: 8);
    for (final s in [-1.0, 1.0]) {
      b.beam(V3(s * .5, 0, .2), V3(s * 1.15, -.05, .65), .12, .1);
      b.beam(V3(s * 1.15, -.05, .65), V3(s * .95, -.12, 1.55), .1, .06);
      b.beam(V3(s * .95, -.12, 1.55), V3(s * .65, -.12, 1.8), .07, .015);
      for (var i = 0; i < 2; i++) {
        b.loft([
          [-1.2 + i * .85, .2, .2],
          [-1.1 + i * .85, .3, .3],
          [-.55 + i * .85, .3, .3],
          [-.45 + i * .85, .2, .2],
        ], x: s * .95, y: -.2, sides: 8, part: ShipPart.detail);
      }
      b.nacelle(s * .65, .25, -1.75, 1.0, .27, pointed: false);
      b.fin(
          s * .45,
          [
            [-.7, 0],
            [-1.1, .5],
            [-1.4, .5],
            [-1.3, 0]
          ],
          y: .35);
    }
    b.beam(const V3(0, .4, -.5), const V3(0, .85, -.6), .04, .025);
    b.loft([
      [-.7, .3, .04],
      [-.5, .3, .04]
    ], y: .85, sides: 10, part: ShipPart.detail);
    b.gear(.8, -.75);
  }

  static void _corvette(_Builder b) {
    b.loft([
      [-1.8, .45, .25],
      [-1.4, .65, .35],
      [-.4, .7, .38],
      [.6, .52, .28],
      [1.4, .3, .17, -.04],
      [1.95, .03, .05, -.06],
    ], sides: 8);
    b.loft([
      [-1.1, .3, .12],
      [-.9, .4, .25],
      [-.2, .35, .25],
      [.1, .2, .1],
    ], y: .4, sides: 6, part: ShipPart.hull);
    b.canopy(-.15, .57, .28, .55);
    for (final s in [-1.0, 1.0]) {
      b.loft([
        [-1.6, .2, .2],
        [-1.1, .32, .25],
        [.5, .28, .2],
        [1.1, .08, .08],
      ], x: s * .85, y: -.08, part: ShipPart.hull);
      b.wing([
        [.4, .3],
        [1.25, -.4],
        [1.3, -1.4],
        [.4, -1.5]
      ], s, thickness: .16);
      b.nacelle(s * .4, 0, -2.05, .65, .28, pointed: false);
      b.nacelle(s * 1.05, -.03, -1.9, 1.0, .25, pointed: false);
      b.fin(
          s * .65,
          [
            [-.8, 0],
            [-1.4, .65],
            [-1.75, .7],
            [-1.65, 0]
          ],
          y: .2,
          cant: s * .35);
      for (var i = 0; i < 3; i++) {
        b.turret(s * .48, .3, .85 - i * .65, scale: .65);
      }
    }
    b.beam(const V3(0, .65, -.65), const V3(0, 1.15, -.8), .06, .015);
    b.turret(0, .3, 1.15);
    b.gear(.7, -.65);
  }

  /// Loads Wavefront OBJ. Use +Y up and +Z toward the nose.
  static ShipMesh parseObj(String source, ShipMesh fallback) {
    final vs = <V3>[];
    final fs = <MeshFace>[];
    var part = ShipPart.hull;
    for (final raw in const LineSplitter().convert(source)) {
      final line = raw.split('#').first.trim();
      if (line.isEmpty) continue;
      final t = line.split(RegExp(r'\s+'));
      if (t[0] == 'v' && t.length >= 4) {
        vs.add(V3(double.parse(t[1]), double.parse(t[2]), double.parse(t[3])));
      } else if ((t[0] == 'o' || t[0] == 'g' || t[0] == 'usemtl') &&
          t.length > 1) {
        part = _part(t.sublist(1).join(' '));
      } else if (t[0] == 'f' && t.length >= 4) {
        final ids = t.skip(1).map((token) {
          final i = int.parse(token.split('/').first);
          return i < 0 ? vs.length + i : i - 1;
        }).toList();
        fs.add(MeshFace(ids, part));
      }
      if (vs.length > 30000 || fs.length > 12000) {
        throw const FormatException('Mesh exceeds real-time rendering budget');
      }
    }
    return _imported(vs, fs, const [], fallback);
  }

  /// JSON: {vertices:[[x,y,z],...], faces:[[i,j,k,...],...], engines:[[x,y,z],...]}.
  static ShipMesh parseJson(String source, ShipMesh fallback) {
    final d = jsonDecode(source) as Map<String, dynamic>;
    V3 vec(dynamic v) {
      final a = v as List;
      if (a.length < 3) throw const FormatException('Invalid vertex');
      return V3((a[0] as num).toDouble(), (a[1] as num).toDouble(),
          (a[2] as num).toDouble());
    }

    final rawVertices = d['vertices'] as List;
    final rawFaces = d['faces'] as List;
    final rawEngines = d['engines'] as List? ?? const [];
    if (rawVertices.length > 30000 ||
        rawFaces.length > 12000 ||
        rawEngines.length > 256) {
      throw const FormatException('Mesh exceeds real-time rendering budget');
    }
    List<int> indices(dynamic value) {
      final list = value as List;
      if (list.length < 3 || list.length > 256) {
        throw const FormatException('Invalid face');
      }
      return list.map((i) {
        if (i is! num ||
            !i.isFinite ||
            i != i.truncateToDouble() ||
            i < 0 ||
            i >= rawVertices.length) {
          throw const FormatException('Invalid vertex index');
        }
        return i.toInt();
      }).toList(growable: false);
    }

    final vs = rawVertices.map(vec).toList();
    final fs = rawFaces.map((f) {
      if (f is List) {
        return MeshFace(indices(f), ShipPart.hull);
      }
      final m = f as Map;
      return MeshFace(
          indices(m['indices']), _part(m['part']?.toString() ?? 'hull'));
    }).toList();
    final es = rawEngines.map(vec).toList();
    final mesh = _imported(vs, fs, es, fallback);
    if (d['source'] == null && d['right_x'] == null) return mesh;
    final modelSource = d['source']?.toString();
    final modelName = d['model_name']?.toString();
    final match = d['match']?.toString();
    return ShipMesh(
      id: mesh.id,
      label: modelName ?? mesh.label,
      category: modelSource == null
          ? mesh.category
          : (modelSource.toUpperCase() +
              (match == 'base' || match == 'variant'
                  ? ' / BASE MODEL ${modelName ?? ""}'.toUpperCase()
                  : ' / SHIP MODEL')),
      vertices: mesh.vertices,
      faces: mesh.faces,
      engines: mesh.engines,
      engineRadius:
          es.isNotEmpty && d['engine_radius'] is num ? .065 : mesh.engineRadius,
      imported: true,
      source: modelSource,
      modelName: modelName,
      rightX: d['right_x'] == -1 ? -1 : 1,
    );
  }

  static ShipPart _part(String s) {
    final n = s.toLowerCase();
    for (final p in ShipPart.values) {
      if (n.contains(p.name)) return p;
    }
    if (n.contains('glass') || n.contains('cockpit')) return ShipPart.canopy;
    return ShipPart.hull;
  }

  static ShipMesh _imported(
      List<V3> vs, List<MeshFace> fs, List<V3> es, ShipMesh fallback) {
    final mesh = ShipMesh(
      id: fallback.id,
      label: fallback.label,
      category: fallback.category,
      vertices: vs,
      faces: fs,
      engines: es,
      imported: true,
    ).normalized();
    if (es.isNotEmpty) return mesh;
    return ShipMesh(
      id: mesh.id,
      label: mesh.label,
      category: mesh.category,
      vertices: mesh.vertices,
      faces: mesh.faces,
      engines: fallback.engines,
      engineRadius: fallback.engineRadius,
      imported: true,
    );
  }
}
