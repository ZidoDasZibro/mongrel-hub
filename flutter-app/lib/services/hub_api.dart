import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;
import '../models/blueprint_farmer.dart';

/// Talks to the local Mongrel Hub FastAPI backend (or central hub).
class HubApi {
  final String baseUrl;
  final http.Client _client;
  bool _closed = false;

  HubApi({this.baseUrl = 'http://127.0.0.1', http.Client? client})
      : _client = client ?? http.Client();

  Future<Map<String, dynamic>> get(String path) async {
    if (_closed) return {'error': 'Client closed'};
    try {
      final r = await _client
          .get(Uri.parse('$baseUrl$path'))
          .timeout(const Duration(seconds: 4));
      if (r.statusCode == 200) {
        final data = jsonDecode(r.body);
        if (data is Map<String, dynamic>) return data;
        if (data is List) return {'items': data};
        return {'error': 'Unexpected response'};
      }
      return {'error': r.statusCode};
    } catch (e) {
      return {'error': e.toString()};
    }
  }

  Future<Map<String, dynamic>> hologramMesh(String name) async {
    if (_closed) return {'status': 'unavailable', 'error': 'Client closed'};
    try {
      final encoded = Uri.encodeComponent(name);
      final r = await _client
          .get(Uri.parse('$baseUrl/api/hologram/mesh/$encoded'))
          .timeout(const Duration(seconds: 8));
      if (r.statusCode == 202) return {'status': 'pending'};
      if (r.statusCode == 200) {
        if (r.bodyBytes.length > 8 * 1024 * 1024) {
          return {'status': 'unavailable', 'error': 'Mesh too large'};
        }
        final data = jsonDecode(r.body);
        if (data is Map<String, dynamic>) return data;
      }
      return {
        'status': 'unavailable',
        'error': r.statusCode,
        'transient': r.statusCode >= 500 || r.statusCode == 429,
      };
    } catch (e) {
      return {
        'status': 'unavailable',
        'error': e.toString(),
        'transient': e is! FormatException,
      };
    }
  }

  /// Full ship hologram catalog (all Fleetyards ships with cache status).
  Future<Map<String, dynamic>> hologramCatalog() async {
    if (_closed) return {'error': 'Client closed'};
    try {
      final r = await _client
          .get(Uri.parse('$baseUrl/api/hologram/catalog'))
          .timeout(const Duration(seconds: 8));
      if (r.statusCode == 200) {
        final data = jsonDecode(utf8.decode(r.bodyBytes));
        if (data is Map<String, dynamic>) return data;
        return {'error': 'Unexpected response'};
      }
      return {'error': r.statusCode};
    } catch (e) {
      return {'error': e.toString()};
    }
  }

  Future<Map<String, dynamic>> _blueprintRequest(String path,
      {Map<String, String>? query,
      Map<String, dynamic>? body,
      bool post = false,
      Duration timeout = const Duration(seconds: 20)}) async {
    if (_closed) throw const BlueprintApiException('Client closed');
    try {
      var uri = Uri.parse('$baseUrl/api/blueprint-farmer$path');
      if (query != null) uri = uri.replace(queryParameters: query);
      final r = await (post
              ? _client.post(uri,
                  headers: {'Content-Type': 'application/json'},
                  body: jsonEncode(body ?? <String, dynamic>{}))
              : _client.get(uri))
          .timeout(timeout);
      dynamic data;
      try {
        data = jsonDecode(utf8.decode(r.bodyBytes));
      } catch (_) {
        throw BlueprintApiException(
            'Unexpected server response (${r.statusCode})');
      }
      if (r.statusCode < 200 || r.statusCode >= 300) {
        final detail = data is Map ? data['detail'] : null;
        final message = detail is String
            ? detail
            : detail is Map && detail['message'] != null
                ? '${detail['message']}'
                : 'Request failed (${r.statusCode})';
        throw BlueprintApiException(message);
      }
      if (data is! Map<String, dynamic>) {
        throw const BlueprintApiException('Unexpected server response');
      }
      return data;
    } on BlueprintApiException {
      rethrow;
    } on TimeoutException {
      throw const BlueprintApiException(
          'The hub took too long to respond. Please try again.');
    } catch (e) {
      throw BlueprintApiException('Could not reach Mongrel Hub: $e');
    }
  }

  Future<BlueprintCatalog> blueprintCatalog(
          {String query = '',
          String category = '',
          String ownership = '',
          int limit = 40,
          int offset = 0}) async =>
      BlueprintCatalog(await _blueprintRequest('/catalog', query: {
        'q': query,
        'category': category,
        'ownership': ownership,
        'limit': '$limit',
        'offset': '$offset',
      }));

  Future<BlueprintPlan> blueprintPlan(String blueprint,
          {String system = ''}) async =>
      BlueprintPlan(await _blueprintRequest('/plan', query: {
        'blueprint': blueprint,
        if (system.isNotEmpty) 'system': system,
      }));

  Future<Map<String, dynamic>> blueprintMission(String id) =>
      _blueprintRequest('/missions/${Uri.encodeComponent(id)}');

  Future<Map<String, dynamic>> blueprintProfile() =>
      _blueprintRequest('/profile');

  Future<List<Map<String, dynamic>>> blueprintReputation() async =>
      bpList((await _blueprintRequest('/reputation'))['items']);

  Future<Map<String, dynamic>> blueprintReputationFarm(String track,
          {num? target}) =>
      _blueprintRequest('/reputation/farm', query: {
        'track': track,
        if (target != null) 'target': '$target',
      });

  Future<Map<String, dynamic>> setBlueprintReputationRank(
          String track, String rank) =>
      _blueprintRequest('/reputation',
          post: true, body: {'track': track, 'rank': rank});

  Future<Map<String, dynamic>> setBlueprintReputationValue(
          String track, num value) =>
      _blueprintRequest('/reputation',
          post: true, body: {'track': track, 'value': value});

  Future<Map<String, dynamic>> resetBlueprintReputation(String track) =>
      _blueprintRequest('/reputation',
          post: true, body: {'track': track, 'reset': true});

  Future<Map<String, dynamic>> setBlueprintOwned(
          String blueprint, bool owned) =>
      _blueprintRequest('/owned',
          post: true, body: {'blueprint': blueprint, 'owned': owned});

  Future<Map<String, dynamic>> resetBlueprintOwned(String blueprint) =>
      _blueprintRequest('/owned',
          post: true, body: {'blueprint': blueprint, 'reset': true});

  Future<BlueprintSession> syncBlueprintLogs() async =>
      BlueprintSession(await _blueprintRequest('/sync',
          post: true, timeout: const Duration(minutes: 2)));

  Future<Map<String, dynamic>> refreshBlueprintCatalog() =>
      _blueprintRequest('/refresh',
          post: true, timeout: const Duration(minutes: 5));

  Future<BlueprintSession> blueprintSession() async =>
      BlueprintSession(await _blueprintRequest('/session'));

  Future<Map<String, dynamic>> trackBlueprint(String? blueprint,
          {bool includeCurrentGameSession = true}) =>
      _blueprintRequest('/session', post: true, body: {
        'blueprint': blueprint,
        if (blueprint != null)
          'include_current_game_session': includeCurrentGameSession,
      });

  Future<Map<String, dynamic>> resetBlueprintSession() =>
      _blueprintRequest('/session', post: true, body: {'reset': true});

  Future<Map<String, dynamic>> blueprintHistory({int limit = 150}) =>
      _blueprintRequest('/history', query: {'limit': '$limit'});

  void close() {
    if (_closed) return;
    _closed = true;
    _client.close();
  }

  Future<Map<String, dynamic>> telemetryStatus() =>
      get('/api/telemetry/status');
  Future<Map<String, dynamic>> telemetryLatest() =>
      get('/api/telemetry/latest');
  Future<Map<String, dynamic>> fleet() => get('/api/fleet/personal');
  Future<Map<String, dynamic>> orgFleet() => get('/api/fleet/org');
  Future<Map<String, dynamic>> inventory() => get('/api/inventory/org');
  Future<Map<String, dynamic>> inventoryStatus() =>
      get('/api/inventory/status');
  Future<Map<String, dynamic>> orgStatus() => get('/api/org/status');
  Future<Map<String, dynamic>> hubStatus() => get('/api/status');
}

class BlueprintApiException implements Exception {
  final String message;
  const BlueprintApiException(this.message);
  @override
  String toString() => message;
}
