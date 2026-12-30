import 'dart:io';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mongrel_hub/screens/dashboard_screen.dart';
import 'package:mongrel_hub/services/hub_settings.dart';
import 'package:mongrel_hub/widgets/hub_connection_dialog.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('hub URL defaults and normalization', () {
    test('desktop defaults to localhost, mobile to the LAN PC', () {
      expect(defaultHubUrl(platform: TargetPlatform.linux), desktopHubUrl);
      expect(defaultHubUrl(platform: TargetPlatform.windows), desktopHubUrl);
      expect(defaultHubUrl(platform: TargetPlatform.macOS), desktopHubUrl);
      expect(defaultHubUrl(platform: TargetPlatform.android), lanHubIpUrl);
      expect(defaultHubUrl(platform: TargetPlatform.iOS), lanHubIpUrl);
      expect(lanHubIpUrl, 'http://192.168.178.31');
    });

    test('normalizes user input', () {
      expect(normalizeHubUrl('192.168.178.31'), 'http://192.168.178.31');
      expect(normalizeHubUrl('  http://mongrel-hub.local/ '),
          'http://mongrel-hub.local');
      expect(normalizeHubUrl('https://hub.example:8443/'),
          'https://hub.example:8443');
      expect(normalizeHubUrl(''), isNull);
      expect(normalizeHubUrl('   '), isNull);
      expect(normalizeHubUrl('ftp://host'), isNull);
      expect(normalizeHubUrl('http://'), isNull);
    });

    test('loads saved URL and falls back to the platform default', () async {
      SharedPreferences.setMockInitialValues({});
      expect(await HubSettings.load(platform: TargetPlatform.linux),
          'http://127.0.0.1');
      expect(await HubSettings.load(platform: TargetPlatform.android),
          'http://192.168.178.31');
      await HubSettings.save('http://mongrel-hub.local');
      expect(await HubSettings.load(platform: TargetPlatform.android),
          'http://mongrel-hub.local');
      expect(await HubSettings.load(platform: TargetPlatform.linux),
          'http://mongrel-hub.local');
      SharedPreferences.setMockInitialValues(
          {HubSettings.prefsKey: 'not a url ::'});
      expect(await HubSettings.load(platform: TargetPlatform.android),
          'http://192.168.178.31');
    });
  });

  testWidgets('connection dialog tests presets and returns a normalized URL',
      (tester) async {
    tester.view.physicalSize = const Size(627, 1004);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final hits = <String>[];
    final client = MockClient((req) async {
      hits.add(req.url.toString());
      return http.Response(
          jsonEncode({
            'status': 'live',
            'ship': {'name': 'A1 Spirit'}
          }),
          200);
    });
    String? result;
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async {
            result = await showHubConnectionDialog(
                context, 'http://192.168.178.31',
                client: client);
          },
          child: const Text('open'),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('HUB CONNECTION'), findsOneWidget);
    await tester
        .tap(find.byKey(const ValueKey('hub-preset-http://mongrel-hub.local')));
    await tester.pump();
    await tester.tap(find.text('TEST'));
    await tester.pumpAndSettle();
    expect(hits, ['http://mongrel-hub.local/api/telemetry/latest']);
    expect(find.textContaining('Connected'), findsOneWidget);
    await tester.enterText(
        find.byKey(const ValueKey('hub-url-field')), 'mongrel-hub.local/');
    await tester.tap(find.byKey(const ValueKey('hub-url-save')));
    await tester.pumpAndSettle();
    expect(result, 'http://mongrel-hub.local');
    expect(tester.takeException(), isNull);
  });

  for (final size in [const Size(627, 1004), const Size(1004, 627)]) {
    testWidgets('dashboard hub connection button switches and saves URL $size',
        (tester) async {
      SharedPreferences.setMockInitialValues({});
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
          const MaterialApp(home: DashboardScreen(hubUrl: 'http://127.0.0.1')));
      await tester.pump(const Duration(milliseconds: 100));
      final button = find.byKey(const ValueKey('hub-connection-button'));
      expect(button, findsOneWidget);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text('HUB CONNECTION'), findsOneWidget);
      expect(
          tester
              .widget<TextField>(find.byKey(const ValueKey('hub-url-field')))
              .controller!
              .text,
          'http://127.0.0.1');
      await tester
          .tap(find.byKey(const ValueKey('hub-preset-http://192.168.178.31')));
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('hub-url-save')));
      await tester.pumpAndSettle();
      expect(find.text('HUB CONNECTION'), findsNothing);
      final tooltip = tester.widget<Tooltip>(
          find.ancestor(of: button, matching: find.byType(Tooltip)));
      expect(tooltip.message, 'Hub connection: http://192.168.178.31');
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString(HubSettings.prefsKey), 'http://192.168.178.31');
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 11));
    });
  }

  test('discoverLocalHubUrl finds fallback port 8000 when port 80 is closed',
      () async {
    final client = MockClient((req) async {
      if (req.url.toString() == 'http://127.0.0.1:8000/api/health') {
        return http.Response('{"ok":true,"version":"1.16.0"}', 200);
      }
      return http.Response('offline', 503);
    });
    final found = await discoverLocalHubUrl(client: client);
    expect(found, 'http://127.0.0.1:8000');
  });

  test('discoverLocalHubUrl returns null when no local hub answers', () async {
    final client = MockClient((_) async => http.Response('nope', 503));
    expect(await discoverLocalHubUrl(client: client), isNull);
  });

  testWidgets('HubConnectionDialog shows version and auto-detects fallback port',
      (tester) async {
    final client = MockClient((req) async {
      if (req.url.toString() == 'http://127.0.0.1:8002/api/health') {
        return http.Response('{"ok":true,"version":"1.16.0"}', 200);
      }
      return http.Response('offline', 503);
    });
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: HubConnectionDialog(
          currentUrl: 'http://127.0.0.1',
          client: client,
        ),
      ),
    ));
    expect(find.byKey(const ValueKey('hub-app-version')), findsOneWidget);
    expect(find.text('v$appVersion'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('hub-auto-detect')));
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<TextField>(find.byKey(const ValueKey('hub-url-field')))
          .controller!
          .text,
      'http://127.0.0.1:8002',
    );
    expect(find.text('Found local hub at http://127.0.0.1:8002'), findsOneWidget);
  });

  test('appVersion matches pubspec.yaml version', () {
    final pubspec = File('pubspec.yaml').readAsStringSync();
    final match = RegExp(r'^version:\s*([^+\s]+)', multiLine: true).firstMatch(pubspec);
    expect(match, isNotNull);
    expect(appVersion, match!.group(1));
  });
}
