import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mongrel_hub/models/ship_meshes.dart';
import 'package:mongrel_hub/services/hub_api.dart';
import 'package:mongrel_hub/theme/mongrel_theme.dart';
import 'package:mongrel_hub/widgets/ship_damage.dart';
import 'package:mongrel_hub/widgets/ship_hologram_3d.dart';

const triangle = <String, dynamic>{
  'status': 'ready',
  'source': 'Fleetyards',
  'model_name': 'Test ship',
  'right_x': -1,
  'vertices': [
    [0, 0, 0],
    [1, 0, 0],
    [0, 1, 2]
  ],
  'faces': [
    {
      'indices': [0, 1, 2],
      'part': 'hull'
    }
  ],
};

class FakeApi extends HubApi {
  final List<String> requests = [];
  final Map<String, Completer<Map<String, dynamic>>> waiting = {};
  int pending = 0;
  FakeApi(String id) : super(baseUrl: 'http://fake-$id');

  @override
  Future<Map<String, dynamic>> hologramMesh(String name) async {
    requests.add(name);
    if (name == 'UNKNOWN_SHIP') return {'status': 'unavailable'};
    if (waiting.containsKey(name)) return waiting[name]!.future;
    if (pending > 0) {
      pending--;
      return {'status': 'pending'};
    }
    return triangle;
  }
}

void main() {
  test('healthy, damaged and destroyed states', () {
    final base = <String, dynamic>{'name': 'MISC_Razor_EX'};
    final healthy =
        ShipDamage.fromShip(damagePreviewShip(base, DamagePreview.healthy));
    final damaged =
        ShipDamage.fromShip(damagePreviewShip(base, DamagePreview.damaged));
    final destroyed =
        ShipDamage.fromShip(damagePreviewShip(base, DamagePreview.destroyed));
    expect(healthy.hull, 100);
    expect(healthy.problems, isEmpty);
    expect(hullDamageColor(healthy.hull), MongrelTheme.accent);
    expect(damaged.hull, 46);
    expect(damaged.system('thr')!.severity, 'critical');
    expect(damaged.shields.map((s) => s.label),
        ['FRONT', 'REAR', 'LEFT', 'RIGHT']);
    expect(damaged.shields.last.value, 0);
    expect(hullDamageColor(damaged.hull), MongrelTheme.statusWarn);
    expect(healthSeverity(destroyed.hull), 'destroyed');
    final missing = ShipDamage.fromShip({});
    expect(missing.hull, isNull);
    expect(missing.problems, isEmpty);
  });

  test('cached real ship models parse within rendering budget', () {
    final dir = Directory(Platform.environment['MONGREL_SHIP_MODELS'] ?? '../data/ship-models');
    if (!dir.existsSync()) return;
    for (final name in [
      'misc_razor_ex',
      'espr_prowler_utility',
      'anvl_hornet_f7a_mk2',
      'drak_cutlass_black',
      'rsi_constellation_andromeda'
    ]) {
      final file = File('${dir.path}/$name.json');
      if (!file.existsSync()) continue;
      final mesh = ShipMeshes.parseJson(
          file.readAsStringSync(), ShipMeshes.forShip(name));
      expect(mesh.imported, isTrue);
      expect(mesh.source, 'Fleetyards');
      expect(mesh.faces.length, inInclusiveRange(1000, 3000));
      expect(mesh.rightX, -1);
    }
  });

  testWidgets('loads matching model after pending response and falls back',
      (tester) async {
    final api = FakeApi('loading')..pending = 1;
    Widget app(String name) => MaterialApp(
          home: Scaffold(
            body: ShipHologram3D(
              ship: {'name': name, 'class_name': name, 'hull': 100},
              api: api,
            ),
          ),
        );
    Future<void> settle() async {
      for (var i = 0; i < 5; i++) {
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 30)));
        await tester.pump(const Duration(milliseconds: 20));
      }
    }

    await tester.pumpWidget(app('DRAK_Cutlass_Black'));
    await settle();
    expect(find.text('LOADING MODEL'), findsOneWidget);
    await tester.pump(const Duration(seconds: 1));
    await settle();
    expect(find.text('FLEETYARDS'), findsOneWidget);
    expect(api.requests, ['DRAK_Cutlass_Black', 'DRAK_Cutlass_Black']);

    await tester.pumpWidget(app('UNKNOWN_SHIP'));
    await settle();
    expect(find.text('FALLBACK MODEL'), findsOneWidget);
    expect(tester.takeException(), isNull);

    api.waiting['ANVL_Arrow'] = Completer<Map<String, dynamic>>();
    await tester.pumpWidget(app('ANVL_Arrow'));
    await settle();
    await tester.pumpWidget(app('UNKNOWN_SHIP'));
    await settle();
    api.waiting['ANVL_Arrow']!.complete(Map<String, dynamic>.from(triangle));
    await settle();
    expect(find.text('FLEETYARDS'), findsNothing);
    expect(find.text('FALLBACK MODEL'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('damage preview toggle returns to live telemetry',
      (tester) async {
    tester.view.physicalSize = const Size(900, 700);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MaterialApp(
      theme: MongrelTheme.dark,
      home: const Scaffold(
        body: ShipHologram3D(ship: {
          'name': 'MISC_Razor_EX',
          'hull': 91,
          'shields': 80,
          'shield_faces': [80],
        }),
      ),
    ));
    await tester.pump();
    expect(find.text('HULL 91%'), findsOneWidget);
    final toggle = find.byKey(const ValueKey('damage-preview-toggle'));
    await tester.tap(toggle);
    await tester.pump();
    expect(find.text('HULL 100%'), findsOneWidget);
    expect(find.text('DAMAGE BREAKDOWN // SIMULATED'), findsOneWidget);
    await tester.tap(toggle);
    await tester.pump();
    expect(find.text('HULL 46%'), findsOneWidget);
    expect(find.text('THRUSTERS: MAJOR FLASHING'), findsOneWidget);
    await tester.tap(find.text('DETAILS'));
    await tester.pump();
    expect(find.text('SIMULATED DAMAGE DETAILS'), findsOneWidget);
    await tester.tap(find.text('CLOSE'));
    await tester.pump();
    await tester.tap(toggle);
    await tester.pump();
    expect(find.text('HULL DESTROYED'), findsOneWidget);
    await tester.tap(toggle);
    await tester.pump();
    expect(find.text('HULL 91%'), findsOneWidget);
    expect(find.text('DAMAGE BREAKDOWN'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('render healthy and damaged real models', (tester) async {
    await tester.runAsync(() async {
      for (final p in [
        '/usr/share/fonts/google-noto/NotoSansMono-Regular.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',
      ]) {
        if (File(p).existsSync()) {
          final loader = FontLoader('monospace')
            ..addFont(
                Future.value(ByteData.sublistView(File(p).readAsBytesSync())));
          await loader.load();
          break;
        }
      }
    });
    tester.view.physicalSize = const Size(1600, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final key = GlobalKey();
    await tester.pumpWidget(MaterialApp(
      theme: MongrelTheme.dark,
      home: RepaintBoundary(
        key: key,
        child: Scaffold(
          body: GridView.count(
            crossAxisCount: 2,
            childAspectRatio: 1.6,
            children: [
              for (final e in [
                ('MISC_Razor_EX', DamagePreview.healthy),
                ('MISC_Razor_EX', DamagePreview.damaged),
                ('ESPR_Prowler_Utility', DamagePreview.damaged),
                ('DRAK_Cutlass_Black', DamagePreview.destroyed),
              ])
                ShipHologram3D(
                  ship: {'name': e.$1},
                  api: LocalModelApi(),
                  initialDamagePreview: e.$2,
                ),
            ],
          ),
        ),
      ),
    ));
    for (var i = 0; i < 4; i++) {
      await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 40)));
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(tester.takeException(), isNull);
    await tester.runAsync(() async {
      final boundary =
          key.currentContext!.findRenderObject() as RenderRepaintBoundary;
      final image = await boundary.toImage();
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      final gallery = Platform.environment['MONGREL_DAMAGE_GALLERY'];
      if (gallery != null && gallery.isNotEmpty) {
        await File(gallery).writeAsBytes(bytes!.buffer.asUint8List());
      }
      image.dispose();
    });
    await tester.pumpWidget(const SizedBox());
  });
}

class LocalModelApi extends HubApi {
  LocalModelApi() : super(baseUrl: 'http://fake-local-models');

  @override
  Future<Map<String, dynamic>> hologramMesh(String name) async {
    final file = File(
        '${Platform.environment['MONGREL_SHIP_MODELS'] ?? '../data/ship-models'}/${name.toLowerCase()}.json');
    if (!file.existsSync()) return {'status': 'unavailable'};
    return jsonDecode(file.readAsStringSync()) as Map<String, dynamic>;
  }
}
