import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mongrel_hub/services/hub_api.dart';

void main() {
  test('getResult returns ok on 200 JSON map and list', () async {
    final client = MockClient((req) async {
      if (req.url.path == '/api/map') return http.Response('{"ok":true}', 200);
      if (req.url.path == '/api/list') return http.Response('[1,2]', 200);
      return http.Response('{"detail":"Not authorized"}', 401);
    });
    final api = HubApi(baseUrl: 'http://127.0.0.1', client: client);
    final okMap = await api.getResult('/api/map');
    expect(okMap.isOk, isTrue);
    expect(okMap.requireData['ok'], isTrue);

    final okList = await api.getResult('/api/list');
    expect(okList.isOk, isTrue);
    expect(okList.requireData['items'], [1, 2]);

    final unauth = await api.getResult('/api/secret');
    expect(unauth.isOk, isFalse);
    expect(unauth.error!.isUnauthorized, isTrue);
    expect(unauth.error!.detail, 'Not authorized');
    expect(unauth.error!.toLegacyMap(), {'error': 401, 'detail': 'Not authorized'});

    // Legacy get() preserves exact map error shape
    final legacy = await api.get('/api/secret');
    expect(legacy['error'], 401);
  });

  test('postResult handles 2xx empty body, error detail, and closed client', () async {
    final client = MockClient((req) async {
      if (req.url.path == '/api/empty') return http.Response('', 204);
      return http.Response('{"detail":"Bad input"}', 400);
    });
    final api = HubApi(baseUrl: 'http://127.0.0.1', client: client);
    final empty = await api.postResult('/api/empty');
    expect(empty.isOk, isTrue);
    expect(empty.requireData, isEmpty);

    final bad = await api.postResult('/api/bad', {'x': 1});
    expect(bad.isOk, isFalse);
    expect(bad.error!.statusCode, 400);
    expect(bad.error!.detail, 'Bad input');

    api.close();
    final closed = await api.getResult('/api/empty');
    expect(closed.isOk, isFalse);
    expect(closed.error!.message, 'Client closed');
  });
}
