import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:mongrel_hub/screens/login_screen.dart';
import 'package:mongrel_hub/services/hub_api.dart';

Widget _wrap(Widget child) => MaterialApp(home: child);

void main() {
  testWidgets('does not open browser when central login server is unreachable',
      (tester) async {
    var launched = false;
    final api = HubApi(
      baseUrl: 'http://127.0.0.1:8000',
      client: MockClient((req) async {
        if (req.url.path == '/api/org/status') {
          return http.Response(
            jsonEncode({
              'auth_configured': false,
              'central_reachable': false,
              'error': 'Central login server is unreachable.',
            }),
            200,
          );
        }
        return http.Response('{}', 404);
      }),
    );

    await tester.pumpWidget(_wrap(LoginScreen(
      api: api,
      onLoggedIn: (_) {},
      onSkip: () {},
      launcher: (_) async {
        launched = true;
        return true;
      },
      pollInterval: const Duration(milliseconds: 10),
    )));

    await tester.tap(find.byKey(const Key('discord-login-button')));
    await tester.pumpAndSettle();

    expect(launched, isFalse);
    expect(find.textContaining('Central login server is unreachable'),
        findsOneWidget);
  });

  testWidgets('does not open browser when status check fails', (tester) async {
    var launched = false;
    final api = HubApi(
      baseUrl: 'http://127.0.0.1:8000',
      client: MockClient((req) async {
        return http.Response('Service Unavailable', 503);
      }),
    );

    await tester.pumpWidget(_wrap(LoginScreen(
      api: api,
      onLoggedIn: (_) {},
      onSkip: () {},
      launcher: (_) async {
        launched = true;
        return true;
      },
      pollInterval: const Duration(milliseconds: 10),
    )));

    await tester.tap(find.byKey(const Key('discord-login-button')));
    await tester.pumpAndSettle();

    expect(launched, isFalse);
    expect(find.byKey(const Key('login-error-text')), findsOneWidget);
  });

  testWidgets('shows not-member error immediately during polling',
      (tester) async {
    var launched = false;
    final api = HubApi(
      baseUrl: 'http://127.0.0.1:8000',
      client: MockClient((req) async {
        if (req.url.path == '/api/org/status') {
          return http.Response(
            jsonEncode({'auth_configured': true, 'central_reachable': true}),
            200,
          );
        }
        if (req.url.path == '/api/org/flutter-token') {
          return http.Response(
            jsonEncode({
              'token': null,
              'status': 'not_member',
              'error': 'This app is only for members of our Discord server.',
            }),
            200,
          );
        }
        return http.Response('{}', 404);
      }),
    );

    await tester.pumpWidget(_wrap(LoginScreen(
      api: api,
      onLoggedIn: (_) {},
      onSkip: () {},
      launcher: (_) async {
        launched = true;
        return true;
      },
      pollInterval: const Duration(milliseconds: 10),
      maxPolls: 5,
    )));

    await tester.tap(find.byKey(const Key('discord-login-button')));
    await tester.pumpAndSettle();

    expect(launched, isTrue);
    expect(find.textContaining('only for members of our Discord server'),
        findsOneWidget);
  });

  testWidgets('completes login when token is returned', (tester) async {
    String? receivedToken;
    final api = HubApi(
      baseUrl: 'http://127.0.0.1:8000',
      client: MockClient((req) async {
        if (req.url.path == '/api/org/status') {
          return http.Response(
            jsonEncode({'auth_configured': true, 'central_reachable': true}),
            200,
          );
        }
        if (req.url.path == '/api/org/flutter-token') {
          return http.Response(
            jsonEncode({'token': 'session-xyz', 'username': 'zibro', 'status': 'ready'}),
            200,
          );
        }
        return http.Response('{}', 404);
      }),
    );

    await tester.pumpWidget(_wrap(LoginScreen(
      api: api,
      onLoggedIn: (t) => receivedToken = t,
      onSkip: () {},
      launcher: (_) async => true,
      pollInterval: const Duration(milliseconds: 10),
      maxPolls: 5,
    )));

    await tester.tap(find.byKey(const Key('discord-login-button')));
    await tester.pumpAndSettle();

    expect(receivedToken, equals('session-xyz'));
  });
}

