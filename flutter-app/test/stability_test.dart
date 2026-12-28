import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mongrel_hub/models/ship_meshes.dart';
import 'package:mongrel_hub/screens/dashboard_screen.dart';
import 'package:mongrel_hub/services/hub_api.dart';
import 'package:mongrel_hub/widgets/ship_hologram_3d.dart';

void main() {
  test('rejects malformed mesh geometry and bounds cache', () {
    final fallback = ShipMeshes.forShip('MISC_Razor_EX');
    for (final data in [
      {
        'vertices': [
          [0, 0, 0],
          [1, 0, 0],
          [0, 1, 0]
        ],
        'faces': [
          [0, 1, 9]
        ]
      },
      {
        'vertices': [
          [0, 0, 0],
          [1, 0, 0],
          [0, 1, 0]
        ],
        'faces': [
          [0, 1, 1.5]
        ]
      },
      {
        'vertices': [
          [0, 0],
          [1, 0, 0],
          [0, 1, 0]
        ],
        'faces': [
          [0, 1, 2]
        ]
      },
      {
        'vertices': [
          [0, 0, 0],
          [1, 0, 0],
          [0, 1, 0]
        ],
        'faces': [
          [0, 1, 2]
        ],
        'engines': [
          [1e300, 0, 0]
        ]
      },
    ]) {
      expect(() => ShipMeshes.parseJson(jsonEncode(data), fallback),
          throwsFormatException);
    }
    final cache = <String, ShipMesh>{};
    for (var i = 0; i < 30; i++) {
      cache['ship$i'] = fallback;
      trimMeshCache(cache);
    }
    expect(cache.length, lessThanOrEqualTo(12));
    expect(cache.containsKey('ship29'), isTrue);
  });

  testWidgets('caps animation and pauses when hidden or disabled',
      (tester) async {
    Widget app({bool active = true, bool ticker = true}) => MaterialApp(
          home: Scaffold(
            body: TickerMode(
              enabled: ticker,
              child: ShipHologram3D(
                ship: const {'name': 'MISC_Razor_EX'},
                active: active,
              ),
            ),
          ),
        );
    await tester.pumpWidget(app());
    await tester.pump();
    hologramAnimationFrames = 0;
    for (var i = 0; i < 100; i++) {
      await tester.pump(const Duration(milliseconds: 10));
    }
    expect(hologramAnimationFrames, inInclusiveRange(20, 24));

    await tester.pumpWidget(app(active: false));
    hologramAnimationFrames = 0;
    await tester.pump(const Duration(seconds: 1));
    expect(hologramAnimationFrames, 0);

    await tester.pumpWidget(app(ticker: false));
    hologramAnimationFrames = 0;
    await tester.pump(const Duration(seconds: 1));
    expect(hologramAnimationFrames, 0);

    await tester.pumpWidget(app());
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    hologramAnimationFrames = 0;
    await tester.pump(const Duration(seconds: 1));
    expect(hologramAnimationFrames, 0);

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump(const Duration(milliseconds: 500));
    expect(hologramAnimationFrames, greaterThan(0));
    await tester.pumpWidget(const SizedBox());
    expect(tester.takeException(), isNull);
  });

  testWidgets('dashboard reconnects after backend outage', (tester) async {
    var online = false;
    var requests = 0;
    final client = MockClient((request) async {
      requests++;
      if (!online) throw http.ClientException('Backend restarting');
      if (request.url.path == '/api/telemetry/latest') {
        return http.Response(
            jsonEncode({
              'status': 'live',
              'source': 'test',
              'ship': {'name': 'MISC_Razor_EX', 'hull': 80},
            }),
            200);
      }
      if (request.url.path.startsWith('/api/hologram/')) {
        return http.Response('', 404);
      }
      return http.Response('{}', 200);
    });
    final api = HubApi(baseUrl: 'http://recovery-test', client: client);
    tester.view.physicalSize = const Size(1280, 720);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MaterialApp(home: DashboardScreen(api: api)));
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(const Duration(seconds: 2));
    expect(find.text('OFFLINE'), findsWidgets);
    expect(tester.takeException(), isNull);

    online = true;
    await tester.pump(const Duration(seconds: 10));
    await tester.pump(const Duration(seconds: 1));
    expect(find.text('LIVE'), findsOneWidget);

    online = false;
    await tester.pump(const Duration(seconds: 2));
    await tester.pump(const Duration(seconds: 1));
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
    final afterDispose = requests;
    await tester.pump(const Duration(seconds: 20));
    expect(requests, afterDispose);
    expect(tester.takeException(), isNull);
  });
}
