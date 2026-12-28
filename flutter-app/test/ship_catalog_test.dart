import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mongrel_hub/services/hub_api.dart';
import 'package:mongrel_hub/theme/mongrel_theme.dart';
import 'package:mongrel_hub/widgets/ship_catalog_picker.dart';
import 'package:mongrel_hub/widgets/ship_hologram_3d.dart';

Map<String, dynamic> fakeCatalog(int count) => {
      'status': 'ready',
      'total': count,
      'cached': count,
      'ships': [
        for (var i = 0; i < count; i++)
          {
            'key': i == 0 ? 'crus_spirit_a1' : 'test_ship_$i',
            'display_name': i == 0 ? 'Crusader A1 Spirit' : 'Test Ship $i',
            'manufacturer': i == 0 ? 'Crusader' : 'Test',
            'cached': true,
            'aliases': i == 0 ? ['crus_a1_spirit'] : <String>[],
          }
      ],
    };

Map<String, dynamic> meshFor(String name) => {
      'vertices': [
        [0, 0, 0],
        [1, 0, 0],
        [0, 1, 0],
        [0, 0, 1]
      ],
      'faces': [
        [0, 1, 2],
        [0, 1, 3]
      ],
      'source': 'Fleetyards',
      'model_name': name,
      'match': 'exact',
      'right_x': -1,
    };

class FakeHub {
  bool catalogDown = false;
  final List<String> meshRequests = [];
  late final HubApi api = HubApi(
      baseUrl: 'http://hub.test',
      client: MockClient((req) async {
        final path = req.url.path;
        if (path == '/api/hologram/catalog') {
          if (catalogDown) return http.Response('{"detail":"down"}', 503);
          final f = File('/tmp/mh_catalog.json');
          final body =
              f.existsSync() ? f.readAsStringSync() : jsonEncode(fakeCatalog(254));
          return http.Response(body, 200,
              headers: {'content-type': 'application/json'});
        }
        if (path.startsWith('/api/hologram/mesh/')) {
          final name = Uri.decodeComponent(path.substring(19));
          meshRequests.add(name);
          return http.Response(jsonEncode(meshFor(name)), 200);
        }
        return http.Response('{}', 404);
      }));
}

Widget host(Widget child) => MaterialApp(
    theme: MongrelTheme.dark,
    home: Scaffold(body: SizedBox(width: 700, height: 600, child: child)));

Future<void> settle(WidgetTester tester) async {
  // Real file I/O in the mesh loader only completes outside fake async.
  await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 80)));
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 120));
    await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 40)));
  }
  await tester.pump(const Duration(milliseconds: 120));
}

void main() {
  setUp(() {
    HologramCatalogCache.last = null;
  });

  test('catalog parsing, search and fallback', () {
    final f = File('/tmp/mh_catalog.json');
    final data = f.existsSync()
        ? jsonDecode(f.readAsStringSync()) as Map<String, dynamic>
        : fakeCatalog(254);
    final c = parseHologramCatalog(data);
    expect(c.fallback, false);
    expect(c.ships.length, 254);
    expect(c.cachedCount, 254);
    final spirit = c.ships.where((s) => s.matches('a1 spirit')).toList();
    expect(spirit.map((s) => s.key), contains('crus_spirit_a1'));
    expect(c.ships.where((s) => s.matches('CRUS_Spirit_A1')).length,
        greaterThanOrEqualTo(1));
    expect(c.manufacturers, contains('Crusader'));
    final fb = parseHologramCatalog({'error': 'offline'});
    expect(fb.fallback, true);
    expect(fb.ships.length, 11);
  });

  testWidgets('preview menu opens full searchable catalog and selects a ship',
      (tester) async {
    tester.view.physicalSize = const Size(1400, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final hub = FakeHub();
    await tester.pumpWidget(host(ShipHologram3D(
        ship: const {'class_name': 'DRAK_Cutlass_Black'}, api: hub.api)));
    await settle(tester);
    await tester.tap(find.byTooltip('Preview ship models'));
    await settle(tester);
    expect(find.text('FOLLOW LIVE SHIP'), findsOneWidget);
    expect(find.text('PREVIEW SHIP CATALOG (254 SHIPS)…'), findsOneWidget);
    expect(find.text('MISC Razor EX'), findsNothing);
    await tester.tap(find.text('PREVIEW SHIP CATALOG (254 SHIPS)…'));
    await settle(tester);
    expect(find.text('SHIP HOLOGRAM CATALOG'), findsOneWidget);
    expect(find.text('254 SHIPS · 254 MODELS CACHED'), findsOneWidget);
    expect(find.text('FOLLOW LIVE SHIP'), findsOneWidget);
    await tester.enterText(
        find.byKey(const ValueKey('catalog-search')), 'a1 spirit');
    await settle(tester);
    final a1 = find.byKey(const ValueKey('catalog-ship-crus_spirit_a1'));
    expect(a1, findsOneWidget);
    await tester.tap(a1);
    await settle(tester);
    expect(find.text('SHIP HOLOGRAM CATALOG'), findsNothing);
    expect(find.text('CRUSADER A1 SPIRIT'), findsOneWidget);
    expect(find.text('PREVIEW'), findsOneWidget);
    expect(find.textContaining('FLEETYARDS'), findsOneWidget);
    expect(hub.meshRequests, contains('crus_spirit_a1'));

    // Back to following the live ship.
    await tester.tap(find.byTooltip('Preview ship models'));
    await settle(tester);
    await tester.tap(find.widgetWithText(CheckedPopupMenuItem<String>, 'FOLLOW LIVE SHIP'));
    await settle(tester);
    expect(find.text('PREVIEW'), findsNothing);
    expect(find.text('CUTLASS BLACK'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('catalog dialog falls back to built-in ships when hub is down',
      (tester) async {
    final hub = FakeHub()..catalogDown = true;
    await tester.pumpWidget(host(
        HologramCatalogDialog(api: hub.api, current: null)));
    await settle(tester);
    expect(find.textContaining('HUB CATALOG UNREACHABLE'), findsOneWidget);
    expect(find.text('MISC Razor EX'), findsOneWidget);
    expect(find.byTooltip('Retry loading catalog'), findsOneWidget);
    hub.catalogDown = false;
    await tester.tap(find.byTooltip('Retry loading catalog'));
    await settle(tester);
    expect(find.text('254 SHIPS · 254 MODELS CACHED'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('live ship transitions load the cached mesh each time',
      (tester) async {
    final hub = FakeHub();
    Widget app(Map<String, dynamic> ship) =>
        host(ShipHologram3D(ship: ship, api: hub.api));
    await tester.pumpWidget(app(const {}));
    await settle(tester);
    expect(find.text('NO ACTIVE SHIP'), findsOneWidget);
    for (final entry in const {
      'CRUS_Spirit_A1': 'SPIRIT A1',
      'DRAK_Cutlass_Black': 'CUTLASS BLACK',
      'crus_spirit_c1': 'SPIRIT C1',
      'AEGS_Avenger_Titan': 'AVENGER TITAN',
    }.entries) {
      await tester.pumpWidget(app({'class_name': entry.key}));
      await settle(tester);
      // Meshes fetched earlier stay in the widget's static remote cache.
      expect(find.textContaining('FLEETYARDS'), findsWidgets,
          reason: entry.key);
      expect(find.text('FALLBACK MODEL'), findsNothing, reason: entry.key);
      expect(find.text(entry.value), findsOneWidget, reason: entry.key);
      // On foot again, then boarded again.
      await tester.pumpWidget(app(const {}));
      await settle(tester);
      expect(find.text('NO ACTIVE SHIP'), findsOneWidget);
    }
    await tester.pumpWidget(app(const {'class_name': 'CRUS_Spirit_A1'}));
    await settle(tester);
    expect(find.text('FLEETYARDS'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });
}
