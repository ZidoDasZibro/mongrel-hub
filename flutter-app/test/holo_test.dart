import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mongrel_hub/models/ship_meshes.dart';
import 'package:mongrel_hub/theme/mongrel_theme.dart';
import 'package:mongrel_hub/widgets/ship_hologram_3d.dart';
import 'package:mongrel_hub/widgets/cockpit_panel.dart';
import 'package:mongrel_hub/screens/dashboard_screen.dart';

void main() {
  test('ship selection and mesh import', () {
    expect(ShipIdentity.parse('MISC_Razor_EX').kind, 'razor');
    expect(ShipIdentity.parse('ESPR_Prowler_Utility').kind, 'prowler');
    for (final name in [
      'MISC_Razor_EX',
      'ESPR_Prowler_Utility',
      'ANVL_Arrow',
      'ANVL_Vanguard',
      'ANVL_Valkyrie',
      'DRAK_Caterpillar',
      'MISC_Prospector',
      'RSI_Polaris'
    ]) {
      final mesh = ShipMeshes.forShip(name);
      expect(mesh.faces.length, greaterThan(100));
    }
    final fallback = ShipMeshes.forShip('MISC_Razor_EX');
    final obj =
        ShipMeshes.parseObj('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 -1\n', fallback);
    expect(obj.imported, true);
    final json = ShipMeshes.parseJson(
        '{"vertices":[[0,0,0],[1,0,0],[0,1,0]],"faces":[[0,1,2]]}', fallback);
    expect(json.faces.length, 1);
  });

  testWidgets('render ship gallery', (tester) async {
    await tester.runAsync(() async {
      final mono =
          File('/usr/share/fonts/google-noto/NotoSansMono-Regular.ttf');
      final candidates = [
        mono.path,
        '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',
      ];
      for (final p in candidates) {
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
    const names = [
      'MISC_Razor_EX',
      'ESPR_Prowler_Utility',
      'ANVL_Arrow',
      'ANVL_Vanguard',
      'ANVL_Valkyrie',
      'DRAK_Caterpillar',
      'MISC_Prospector',
      'RSI_Polaris'
    ];
    await tester.pumpWidget(MaterialApp(
      theme: MongrelTheme.dark,
      home: RepaintBoundary(
        key: key,
        child: Scaffold(
          body: GridView.count(
            crossAxisCount: 4,
            childAspectRatio: .8,
            children: [
              for (var i = 0; i < names.length; i++)
                CockpitPanel(
                  title: names[i],
                  padding: EdgeInsets.zero,
                  child: ShipHologram3D(ship: {
                    'name': names[i],
                    'hull': i == 2
                        ? 40
                        : i == 3
                            ? 15
                            : 100,
                    'shields': i == 0 ? 0 : 85,
                    'shield_faces': i == 0 ? [0] : [100, 80, 60, 20],
                    'engines': true,
                    'speed': 120,
                    'gear': 'DEPLOYED',
                  }),
                ),
            ],
          ),
        ),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));
    expect(tester.takeException(), isNull);
    await tester.runAsync(() async {
      final boundary =
          key.currentContext!.findRenderObject() as RenderRepaintBoundary;
      final image = await boundary.toImage();
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      await File('/tmp/mongrel-holo-gallery.png')
          .writeAsBytes(bytes!.buffer.asUint8List());
      image.dispose();
    });
    await tester.tap(find.byTooltip('Zoom in').first);
    await tester.pump();
    expect(find.text('115%'), findsOneWidget);
    await tester.tap(find.byTooltip('Reset view').first);
    await tester.pump();
    expect(find.text('115%'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  for (final size in [
    const Size(1280, 720),
    const Size(800, 1000),
    const Size(390, 844)
  ]) {
    testWidgets(
        'dashboard tabs at ${size.width.toInt()}x${size.height.toInt()}',
        (tester) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(
          MaterialApp(theme: MongrelTheme.dark, home: const DashboardScreen()));
      await tester.pump(const Duration(seconds: 1));
      await tester.pump(const Duration(milliseconds: 100));
      for (final tab in [
        'FLIGHT',
        'ON FOOT',
        'MINING',
        'FLEET',
        'MAP',
        'ORG'
      ]) {
        final f = find.text(tab).first;
        await tester.ensureVisible(f);
        await tester.tap(f);
        await tester.pump(const Duration(milliseconds: 200));
        expect(tester.takeException(), isNull, reason: tab);
      }
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 5));
    });
  }
}
