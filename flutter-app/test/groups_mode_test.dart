import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mongrel_hub/screens/dashboard_screen.dart';
import 'package:mongrel_hub/services/hub_api.dart';
import 'package:mongrel_hub/theme/mongrel_theme.dart';
import 'package:mongrel_hub/widgets/cockpit_panel.dart';
import 'package:mongrel_hub/widgets/group_panel.dart';
import 'package:mongrel_hub/widgets/mode_indicator.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response jsonResponse(Object data, [int status = 200]) =>
    http.Response(jsonEncode(data), status,
        headers: {'content-type': 'application/json; charset=utf-8'});

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => SharedPreferences.setMockInitialValues({}));

  test('new hub API methods send the expected requests', () async {
    final requests = <http.Request>[];
    final api = HubApi(
      baseUrl: 'http://hub.test:8000',
      client: MockClient((request) async {
        requests.add(request);
        return jsonResponse({'ok': true});
      }),
    );
    addTearDown(api.close);

    await api.createGroup('Salvage', 'Pilot One');
    await api.joinGroup('ab234', 'Pilot One');
    await api.leaveGroup('AB234', 'Pilot One');
    await api.myGroups('Pilot One');
    await api.beacons(system: 'Stanton', group: 'ab234');
    await api.dropBeacon(
        kind: 'medic',
        x: 1,
        y: 2,
        z: 3,
        label: 'Help',
        system: 'Stanton',
        ttlS: 60,
        member: 'Pilot One',
        group: 'AB234');
    await api.currentMode();
    await api.layout();
    await api.saveLayout(['hologram', 'map']);
    await api.blueprintGuidance('Laser & Scope', system: 'Stanton');

    expect(
        requests.every((r) => r.url.host == 'hub.test' && r.url.port == 8000),
        isTrue);
    expect(requests.map((r) => '${r.method} ${r.url.path}').toList(), [
      'POST /api/groups/create',
      'POST /api/groups/join',
      'POST /api/groups/leave',
      'GET /api/groups/mine/Pilot%20One',
      'GET /api/beacons/list',
      'POST /api/beacons/create',
      'GET /api/mode/current',
      'GET /api/layout/',
      'POST /api/layout/',
      'GET /api/blueprint-farmer/guidance',
    ]);
    expect(
        requests.first.headers['content-type'], startsWith('application/json'));
    expect(jsonDecode(requests[0].body),
        {'name': 'Salvage', 'leader': 'Pilot One'});
    expect(
        jsonDecode(requests[1].body), {'code': 'AB234', 'member': 'Pilot One'});
    expect(
        jsonDecode(requests[2].body), {'code': 'AB234', 'member': 'Pilot One'});
    expect(requests[4].url.queryParameters,
        {'system': 'Stanton', 'group': 'AB234'});
    expect(jsonDecode(requests[5].body), {
      'kind': 'medic',
      'x': 1,
      'y': 2,
      'z': 3,
      'label': 'Help',
      'system': 'Stanton',
      'ttl_s': 60,
      'member': 'Pilot One',
      'group': 'AB234',
    });
    expect(jsonDecode(requests[8].body), {
      'panels': ['hologram', 'map']
    });
    expect(requests[9].url.queryParameters,
        {'blueprint': 'Laser & Scope', 'system': 'Stanton'});
  });

  test('post returns server and network errors consistently', () async {
    var offline = false;
    final api = HubApi(client: MockClient((request) async {
      if (offline) throw http.ClientException('offline');
      return jsonResponse({'detail': 'Group not found'}, 404);
    }));
    expect(await api.joinGroup('ZZZZZ', 'Pilot'),
        {'error': 404, 'detail': 'Group not found'});
    offline = true;
    expect(
        (await api.post('/api/groups/create'))['error'], contains('offline'));
    api.close();
    expect(await api.post('/api/groups/create'), {'error': 'Client closed'});
  });

  testWidgets('ModeIndicator polls, maps modes, notifies changes and disposes',
      (tester) async {
    String mode = 'flight';
    var offline = false;
    var polls = 0;
    final changes = <String>[];
    final api = HubApi(client: MockClient((request) async {
      expect(request.url.path, '/api/mode/current');
      polls++;
      if (offline) throw http.ClientException('offline');
      return jsonResponse({'mode': mode, 'source': 'test', 'timestamp': 1});
    }));
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: ModeIndicator(api: api, onMode: changes.add))));
    await tester.pump();
    expect(find.text('FLIGHT'), findsOneWidget);

    await tester.pump(const Duration(seconds: 2));
    expect(polls, 2);
    expect(changes, ['flight']);

    for (final entry in {
      'fps': 'FPS',
      'turret': 'TURRET',
      'mining': 'MINING',
      'something-else': 'UNKNOWN',
    }.entries) {
      mode = entry.key;
      await tester.pump(const Duration(seconds: 2));
      await tester.pump();
      expect(find.text(entry.value), findsOneWidget);
    }
    expect(changes, ['flight', 'fps', 'turret', 'mining', 'unknown']);

    mode = 'flight';
    await tester.pump(const Duration(seconds: 2));
    offline = true;
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(find.text('UNKNOWN'), findsOneWidget);
    offline = false;
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(find.text('FLIGHT'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
    final stopped = polls;
    await tester.pump(const Duration(seconds: 6));
    expect(polls, stopped);
    expect(tester.takeException(), isNull);
  });

  group('GroupPanel', () {
    late List<http.Request> requests;
    late Map<String, dynamic> group;
    late bool member;
    late String? configured;

    HubApi makeApi() {
      requests = [];
      member = false;
      group = {
        'code': 'AB234',
        'name': 'Salvage',
        'leader': 'Configured Pilot',
        'members': ['Configured Pilot'],
        'private': true,
      };
      return HubApi(
          baseUrl: 'http://groups.test',
          client: MockClient((request) async {
            requests.add(request);
            final path = request.url.path;
            if (path == '/api/config/') {
              return jsonResponse(
                  configured == null ? {} : {'member_name': configured});
            }
            if (path.startsWith('/api/groups/mine/')) {
              return jsonResponse({
                'groups': member ? [group] : [],
                'source': 'central',
              });
            }
            if (path == '/api/groups/AB234') {
              return jsonResponse({...group, 'source': 'local'});
            }
            if (path == '/api/groups/create' || path == '/api/groups/join') {
              if (path == '/api/groups/join' &&
                  jsonDecode(request.body)['code'] != 'AB234') {
                return jsonResponse({'detail': 'Group not found'}, 404);
              }
              member = true;
              return jsonResponse({
                path.endsWith('create') ? 'created' : 'joined': true,
                'code': 'AB234',
                'group': group,
                'source': 'central',
              });
            }
            if (path == '/api/groups/leave') {
              member = false;
              return jsonResponse({
                'left': true,
                'code': 'AB234',
                'group': {...group, 'members': []},
                'source': 'local',
              });
            }
            return jsonResponse({}, 404);
          }));
    }

    Future<void> show(WidgetTester tester, HubApi api) async {
      await tester.pumpWidget(MaterialApp(
        theme: MongrelTheme.dark,
        home: Scaffold(
            body: SingleChildScrollView(
                child: SizedBox(height: 460, child: GroupPanel(api: api)))),
      ));
      await tester.pumpAndSettle();
    }

    final key = GroupPanel.storageKey('http://groups.test');

    setUp(() => configured = 'Configured Pilot');

    testWidgets('creates a group, restores it and leaves', (tester) async {
      final api = makeApi();
      await show(tester, api);
      expect(find.text('OP GROUP'), findsOneWidget);
      expect(find.text('MEMBER  //  Configured Pilot'), findsOneWidget);
      expect(find.text('No active group'), findsOneWidget);
      expect(find.byKey(const ValueKey('group-leave')), findsNothing);

      await tester.enterText(
          find.byKey(const ValueKey('group-name-field')), 'Salvage');
      await tester.tap(find.byKey(const ValueKey('group-create')));
      await tester.pumpAndSettle();
      final create =
          requests.lastWhere((r) => r.url.path == '/api/groups/create');
      expect(jsonDecode(create.body),
          {'name': 'Salvage', 'leader': 'Configured Pilot'});
      expect(find.byKey(const ValueKey('group-active-code')), findsOneWidget);
      expect(find.text('Group created · Central hub'), findsOneWidget);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString(key), 'AB234');

      await tester.pumpWidget(const SizedBox());
      await show(tester, api);
      expect(find.byKey(const ValueKey('group-active-code')), findsOneWidget);
      expect(find.text('Active · Local backup'), findsOneWidget);

      await tester.tap(find.byKey(const ValueKey('group-leave')));
      await tester.pumpAndSettle();
      final leave =
          requests.lastWhere((r) => r.url.path == '/api/groups/leave');
      expect(jsonDecode(leave.body),
          {'code': 'AB234', 'member': 'Configured Pilot'});
      expect(find.byKey(const ValueKey('group-active-code')), findsNothing);
      expect(prefs.getString(key), isNull);
      expect(find.text('Left group AB234 · Local backup'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('joins with a fallback member and shows join errors',
        (tester) async {
      configured = null;
      final api = makeApi();
      await show(tester, api);
      expect(find.text('MEMBER  //  Mongrel'), findsOneWidget);

      await tester.enterText(
          find.byKey(const ValueKey('group-code-field')), 'ZZZZZ');
      await tester.tap(find.byKey(const ValueKey('group-join')));
      await tester.pumpAndSettle();
      expect(find.text('Group not found'), findsOneWidget);
      expect(find.byKey(const ValueKey('group-leave')), findsNothing);

      await tester.enterText(
          find.byKey(const ValueKey('group-code-field')), 'ab234');
      await tester.tap(find.byKey(const ValueKey('group-join')));
      await tester.pumpAndSettle();
      final join = requests.lastWhere((r) => r.url.path == '/api/groups/join');
      expect(jsonDecode(join.body), {'code': 'AB234', 'member': 'Mongrel'});
      expect(find.text('Joined group · Central hub'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    });
  });

  testWidgets('dashboard integrates groups and non-disruptive mode switching',
      (tester) async {
    var mode = 'flight';
    final api = HubApi(client: MockClient((request) async {
      final path = request.url.path;
      if (path == '/api/mode/current') return jsonResponse({'mode': mode});
      if (path.startsWith('/api/hologram/')) return http.Response('', 404);
      return jsonResponse({});
    }));
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
        MaterialApp(theme: MongrelTheme.dark, home: DashboardScreen(api: api)));
    await tester.pump();
    await tester.pump();

    Future<void> tick() async {
      await tester.pump(const Duration(seconds: 2));
      await tester.pump(const Duration(milliseconds: 200));
    }

    Color? tabColor(String tab) {
      final container = tester.widget<AnimatedContainer>(
          find.byKey(ValueKey('dashboard-tab-$tab')));
      return (container.decoration! as BoxDecoration).color;
    }

    mode = 'mining';
    await tick();
    expect(tabColor('MINING'), MongrelTheme.accent.withValues(alpha: .12));
    expect(find.byKey(const ValueKey('mode-indicator')), findsOneWidget);

    await tester.tap(find.text('ORG'));
    await tester.pump();
    await tester.pump();
    expect(find.byType(GroupPanel), findsOneWidget);

    mode = 'fps';
    await tick();
    expect(tabColor('ORG'), MongrelTheme.accent.withValues(alpha: .12));
    expect(tabColor('ON FOOT'), MongrelTheme.statusWarn.withValues(alpha: .10));

    await tester.pump(const Duration(seconds: 13));
    mode = 'unknown';
    await tick();
    expect(tabColor('ORG'), MongrelTheme.accent.withValues(alpha: .12));

    mode = 'turret';
    await tick();
    expect(tabColor('FLIGHT'), MongrelTheme.accent.withValues(alpha: .12));
    expect(find.widgetWithText(HudPill, 'TURRET'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });
}
