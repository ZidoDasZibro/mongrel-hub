import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mongrel_hub/models/blueprint_farmer.dart';
import 'package:mongrel_hub/screens/blueprint_farmer_screen.dart';
import 'package:mongrel_hub/screens/dashboard_screen.dart';
import 'package:mongrel_hub/services/hub_api.dart';
import 'package:mongrel_hub/theme/mongrel_theme.dart';

class FakeFarmer {
  final BpMap data = bpMap(jsonDecode(
      File('test/fixtures/blueprint_farmer.json').readAsStringSync()));
  final List<http.Request> requests = [];
  bool offline = false;
  late final HubApi api = HubApi(client: MockClient(handle));

  BpMap get plan => bpMap(data['plan']);
  String get id => '${bpMap(plan['blueprint'])['id']}';

  Future<http.Response> handle(http.Request r) async {
    requests.add(r);
    if (offline) throw http.ClientException('offline');
    const prefix = '/api/blueprint-farmer';
    if (!r.url.path.startsWith(prefix)) {
      if (r.url.path.startsWith('/api/hologram/')) {
        return http.Response('', 404);
      }
      return json({});
    }
    final path = r.url.path.substring(prefix.length);
    final body = r.method == 'POST' && r.body.isNotEmpty
        ? bpMap(jsonDecode(r.body))
        : <String, dynamic>{};
    final p = data['plan'] as Map<String, dynamic>;
    final s = (data['session'] as Map)['session'] as Map;
    if (r.method == 'POST') {
      switch (path) {
        case '/owned':
          p['ownership'] = {
            'owned': body['reset'] == true ? false : body['owned'],
            'manual': body['reset'] != true,
            'source': 'manual',
          };
          return json({'saved': true});
        case '/reputation':
          final rep = (p['reputation'] as List).first as Map;
          if (body['reset'] == true) {
            rep['source'] = 'inferred';
            rep['exact'] = false;
          } else {
            rep['source'] = 'manual';
            rep['exact'] = body.containsKey('value');
            rep['value'] = body['value'] ?? 750;
            rep['rank'] = 'Contractor';
          }
          p['summary'] = 'Updated farming plan';
          (p['recommended'] as Map)['mission']['status'] = 'UNLOCKED';
          (p['recommended'] as Map)['mission']['label'] = 'UNLOCKED';
          return json({'saved': true, 'reputation': rep});
        case '/session':
          if (body.containsKey('blueprint')) {
            s['target'] = body['blueprint'] == null
                ? null
                : {'id': id, 'name': (p['blueprint'] as Map)['name']};
          }
          if (body['reset'] == true) s['target_runs'] = 0;
          return json({'saved': true, 'session': s});
        case '/sync':
          return json(data['session']);
        case '/refresh':
          return json({'refreshed': true});
      }
    }
    switch (path) {
      case '/catalog':
        return json(data['catalog']);
      case '/plan':
        return json(p);
      case '/session':
        return json(data['session']);
      case '/reputation':
        return json({'items': p['reputation']});
      case '/reputation/farm':
        return json(data['farm']);
      case '/history':
        return json(data['history']);
      case '/profile':
        return json({'owned': {}, 'reputation': {}});
    }
    if (path.startsWith('/missions/')) {
      return json((p['sources'] as List).first);
    }
    return http.Response('{"detail":"Not found"}', 404);
  }

  http.Response json(dynamic value) =>
      http.Response.bytes(utf8.encode(jsonEncode(value)), 200,
          headers: {'content-type': 'application/json; charset=utf-8'});

  List<http.Request> posts(String path) => requests
      .where((r) =>
          r.method == 'POST' && r.url.path == '/api/blueprint-farmer$path')
      .toList();

  int count(String path) =>
      requests.where((r) => r.url.path == '/api/blueprint-farmer$path').length;
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 5; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> tapKey(WidgetTester tester, String key) async {
  final f = find.byKey(ValueKey(key)).first;
  await tester.ensureVisible(f);
  await settle(tester);
  await tester.tap(f);
  await settle(tester);
}

void main() {
  final boundary = GlobalKey();

  Future<void> mount(WidgetTester tester, FakeFarmer f,
      {Size size = const Size(1920, 1080), bool dashboard = false}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(f.api.close);
    await tester.pumpWidget(MaterialApp(
      theme: MongrelTheme.dark,
      home: RepaintBoundary(
        key: boundary,
        child: dashboard
            ? DashboardScreen(api: f.api)
            : Scaffold(
                body: Padding(
                padding: const EdgeInsets.all(10),
                child: BlueprintFarmerScreen(api: f.api),
              )),
      ),
    ));
    await settle(tester);
  }

  test('parses catalog, farming plan and session', () async {
    final f = FakeFarmer();
    addTearDown(f.api.close);
    final c = await f.api.blueprintCatalog(
        query: "7CA 'Nargun' & shield",
        category: 'shield',
        ownership: 'farmable',
        limit: 40,
        offset: 40);
    expect(c.total, 42);
    expect(c.items.first['name'], "7CA 'Nargun'");
    expect(c.items.first['source_count'], 6);
    expect(c.categories, contains('shield'));
    expect(f.requests.last.url.queryParameters, {
      'q': "7CA 'Nargun' & shield",
      'category': 'shield',
      'ownership': 'farmable',
      'limit': '40',
      'offset': '40',
    });
    final p = await f.api.blueprintPlan(f.id, system: 'Pyro');
    expect(p.recommended['grind_runs'], 4);
    expect(bpList(p.recommended['steps']), hasLength(2));
    expect(p.sources, hasLength(3));
    expect(p.reputation.first['faction'], 'Foxwell Enforcement');
    expect(f.requests.last.url.queryParameters['system'], 'Pyro');
    final s = await f.api.blueprintSession();
    expect(s.sync['game_files'], 370);
    expect(s.target, isEmpty);
    expect(bpDate('2026-12-28T00:00:00Z'), '28/12/2026 01:00 CET');
    expect(bpDate('2026-07-01T00:00:00Z'), '01/07/2026 02:00 CEST');
    expect(bpNum(91750), '91,750');
    expect(bpPct(.1666667), '16.7%');
    expect(BlueprintPlan({}).sources, isEmpty);
  });

  test('sends all profile, tracking, sync and refresh requests', () async {
    final f = FakeFarmer();
    addTearDown(f.api.close);
    const track = 'faction|scope';
    await f.api.blueprintProfile();
    await f.api.blueprintMission('mission/id');
    expect(f.requests.last.url.toString(), contains('mission%2Fid'));
    await f.api.blueprintReputation();
    await f.api.blueprintReputationFarm(track, target: 750);
    expect(
        f.requests.last.url.queryParameters, {'track': track, 'target': '750'});
    await f.api.blueprintHistory();
    expect(f.requests.last.url.queryParameters['limit'], '150');
    await f.api.setBlueprintReputationRank(track, 'Contractor');
    await f.api.setBlueprintReputationValue(track, 900);
    await f.api.resetBlueprintReputation(track);
    expect(f.posts('/reputation').map((r) => jsonDecode(r.body)).toList(), [
      {'track': track, 'rank': 'Contractor'},
      {'track': track, 'value': 900},
      {'track': track, 'reset': true},
    ]);
    await f.api.setBlueprintOwned(f.id, true);
    await f.api.resetBlueprintOwned(f.id);
    expect(f.posts('/owned').map((r) => jsonDecode(r.body)).toList(), [
      {'blueprint': f.id, 'owned': true},
      {'blueprint': f.id, 'reset': true},
    ]);
    await f.api.trackBlueprint(f.id);
    await f.api.trackBlueprint(null);
    await f.api.resetBlueprintSession();
    expect(f.posts('/session').map((r) => jsonDecode(r.body)).toList(), [
      {'blueprint': f.id, 'include_current_game_session': true},
      {'blueprint': null},
      {'reset': true},
    ]);
    await f.api.syncBlueprintLogs();
    await f.api.refreshBlueprintCatalog();
    expect(f.posts('/sync'), hasLength(1));
    expect(f.posts('/refresh'), hasLength(1));
    expect(f.posts('/sync').single.headers['content-type'],
        startsWith('application/json'));
  });

  test('reports backend errors instead of parsing them as data', () async {
    final api = HubApi(
        client: MockClient((_) async =>
            http.Response('{"detail":"Unknown reputation rank"}', 400)));
    addTearDown(api.close);
    await expectLater(
        api.setBlueprintReputationRank('x', 'y'),
        throwsA(isA<BlueprintApiException>()
            .having((e) => e.message, 'message', 'Unknown reputation rank')));
  });

  testWidgets('dashboard opens Blueprints and renders desktop plan',
      (tester) async {
    final f = FakeFarmer();
    await mount(tester, f, dashboard: true);
    expect(f.count('/catalog'), 0);
    await tester.tap(find.text('BLUEPRINTS'));
    await settle(tester);
    expect(find.byKey(const ValueKey('bp-wide')), findsOneWidget);
    expect(find.text('Choose a blueprint'), findsOneWidget);
    await tapKey(tester, 'bp-pick-${f.id}');
    expect(find.text('SMARTEST PATH'), findsOneWidget);
    expect(find.text('DIRECT DROP SOURCES (3)'), findsOneWidget);
    expect(find.text('REP NEEDED (+1 TIER)'), findsWidgets);

    final before = f.count('/session');
    await tester.tap(find.text('FLIGHT'));
    await settle(tester);
    await tester.pump(const Duration(seconds: 12));
    expect(f.count('/session'), before);
    await tester.tap(find.text('BLUEPRINTS'));
    await settle(tester);
    expect(find.text('SMARTEST PATH'), findsOneWidget);
    expect(f.count('/session'), greaterThan(before));
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('searches, filters, paginates and edits shared profile',
      (tester) async {
    final f = FakeFarmer();
    await mount(tester, f);
    await tester.enterText(find.byKey(const ValueKey('bp-search')), 'Nargun');
    await tester.pump(const Duration(milliseconds: 200));
    await settle(tester);
    expect(
        f.requests.any((r) =>
            r.url.path.endsWith('/catalog') &&
            r.url.queryParameters['q'] == 'Nargun'),
        isTrue);
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await settle(tester);
    expect(find.text('SMARTEST PATH'), findsOneWidget);

    await tapKey(tester, 'bp-next');
    expect(
        f.requests
            .where((r) => r.url.path.endsWith('/catalog'))
            .last
            .url
            .queryParameters['offset'],
        '40');

    await tapKey(tester, 'bp-ownership');
    await tester.tap(find.text('Missing, with missions').last);
    await settle(tester);
    expect(
        f.requests
            .where((r) => r.url.path.endsWith('/catalog'))
            .last
            .url
            .queryParameters['ownership'],
        'farmable');

    await tapKey(tester, 'bp-category');
    await tester.tap(find.text('shield').last);
    await settle(tester);
    expect(
        f.requests
            .where((r) => r.url.path.endsWith('/catalog'))
            .last
            .url
            .queryParameters['category'],
        'shield');

    final rep = bpList(f.plan['reputation']).first;
    final rank =
        bpList(rep['ranks']).firstWhere((r) => r['name'] == 'Contractor');
    await tapKey(tester, 'bp-rank-${rep['id']}');
    await tester.tap(find.text('Contractor — 750').last);
    await settle(tester);
    expect(jsonDecode(f.posts('/reputation').single.body),
        {'track': rep['id'], 'rank': rank['id']});
    expect(find.text('Updated farming plan'), findsOneWidget);

    final exactDetails = find.text('Exact reputation / reset').first;
    await tester.ensureVisible(exactDetails);
    await tester.tap(exactDetails);
    await settle(tester);
    final exact = find.byKey(ValueKey('bp-exact-${rep['id']}')).first;
    await tester.ensureVisible(exact);
    await tester.enterText(exact, '900');
    await tapKey(tester, 'bp-save-exact-${rep['id']}');
    expect(jsonDecode(f.posts('/reputation').last.body)['value'], 900);

    await tapKey(tester, 'bp-toggle-owned');
    expect(jsonDecode(f.posts('/owned').last.body)['owned'], true);
    await tester.ensureVisible(find.text('RESET OWNERSHIP'));
    await tester.tap(find.text('RESET OWNERSHIP'));
    await settle(tester);
    expect(jsonDecode(f.posts('/owned').last.body)['reset'], true);

    await tapKey(tester, 'bp-system');
    await tester.tap(find.text('Pyro').last);
    await settle(tester);
    expect(
        f.requests
            .where((r) => r.url.path.endsWith('/plan'))
            .last
            .url
            .queryParameters['system'],
        'Pyro');

    await tapKey(tester, 'bp-track');
    expect(find.text('TRACKING'), findsOneWidget);
    await tester.ensureVisible(find.text('RESET COUNTER'));
    await tester.tap(find.text('RESET COUNTER'));
    await settle(tester);
    expect(jsonDecode(f.posts('/session').last.body), {'reset': true});

    final s = (f.data['session'] as Map)['session'] as Map;
    s['target_received'] = true;
    s['target_drop'] = {'time': '2026-12-28T01:00:00Z'};
    s['drops'] = [
      {'name': "7CA 'Nargun'", 'time': '2026-12-28T01:00:00Z'}
    ];
    await tester.pump(const Duration(seconds: 5));
    await settle(tester);
    expect(find.textContaining('Blueprint received:'), findsOneWidget);

    await tester.ensureVisible(find.text('STOP TRACKING'));
    await tester.tap(find.text('STOP TRACKING'));
    await settle(tester);
    expect(jsonDecode(f.posts('/session').last.body), {'blueprint': null});

    await tapKey(tester, 'bp-sync');
    await tapKey(tester, 'bp-refresh');
    expect(f.posts('/sync'), hasLength(1));
    expect(f.posts('/refresh'), hasLength(1));

    await tapKey(tester, 'bp-section-reputation');
    expect(find.text('FACTION REPUTATION'), findsWidgets);
    expect(f.count('/reputation'), greaterThanOrEqualTo(1));
    await tapKey(tester, 'bp-section-history');
    expect(find.text('MISSION HISTORY'), findsWidgets);
    expect(f.count('/history'), 1);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('renders narrow mobile layout without overflow', (tester) async {
    final f = FakeFarmer();
    await mount(tester, f, size: const Size(390, 844));
    expect(find.byKey(const ValueKey('bp-narrow')), findsOneWidget);
    await tapKey(tester, 'bp-pick-${f.id}');
    expect(find.text('SMARTEST PATH'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tapKey(tester, 'bp-section-reputation');
    expect(tester.takeException(), isNull);
    await tapKey(tester, 'bp-section-history');
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('shows connection errors and retries', (tester) async {
    final f = FakeFarmer()..offline = true;
    await mount(tester, f);
    expect(find.textContaining('Could not reach Mongrel Hub'), findsOneWidget);
    f.offline = false;
    await tester.tap(find.text('RETRY'));
    await settle(tester);
    expect(find.byKey(ValueKey('bp-pick-${f.id}')), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('captures desktop and mobile previews when requested',
      (tester) async {
    final dir = Platform.environment['BP_PREVIEW_DIR'];
    if (dir == null) return;
    await tester.runAsync(() async {
      final files = {
        'Roboto': '/usr/share/fonts/google-noto/NotoSans-Regular.ttf',
        'monospace': '/usr/share/fonts/google-noto/NotoSansMono-Regular.ttf',
        'MaterialIcons':
            '${Platform.environment['FLUTTER_ROOT'] ?? ''}/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
      };
      for (final e in files.entries) {
        final file = File(e.value);
        if (file.existsSync()) {
          final loader = FontLoader(e.key)
            ..addFont(
                Future.value(ByteData.sublistView(file.readAsBytesSync())));
          await loader.load();
        }
      }
    });
    final f = FakeFarmer();
    await mount(tester, f, dashboard: true);
    await tester.tap(find.text('BLUEPRINTS'));
    await settle(tester);
    await tapKey(tester, 'bp-pick-${f.id}');

    Future<void> capture(String name) async {
      await tester.runAsync(() async {
        final b = boundary.currentContext!.findRenderObject()
            as RenderRepaintBoundary;
        final image = await b.toImage();
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        await File('$dir/$name.png').writeAsBytes(bytes!.buffer.asUint8List());
        image.dispose();
      });
    }

    await capture('desktop');
    tester.view.physicalSize = const Size(390, 844);
    await settle(tester);
    await capture('mobile');
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });
}
