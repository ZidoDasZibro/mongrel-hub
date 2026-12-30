import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;
import '../models/blueprint_farmer.dart';
import 'hub_api_result.dart';

export 'hub_api_result.dart';

/// Talks to the local Mongrel Hub FastAPI backend (or central hub).
class HubApi {
  final String baseUrl;
  final http.Client _client;
  bool _closed = false;

  /// Discord session token, sent as the X-Mongrel-Token header when set.
  String? token;

  HubApi({this.baseUrl = 'http://127.0.0.1', http.Client? client, this.token})
      : _client = client ?? http.Client();

  Map<String, String>? get _authHeaders {
    final t = token;
    if (t == null || t.isEmpty) return null;
    return {'X-Mongrel-Token': t};
  }

  Map<String, String> _jsonHeaders() => {
        'Content-Type': 'application/json',
        ...?_authHeaders,
      };

  /// Shared JSON GET returning a typed [HubApiResult].
  Future<HubApiResult<Map<String, dynamic>>> getResult(
    String path, {
    Map<String, String>? query,
    Duration timeout = const Duration(seconds: 4),
  }) async {
    if (_closed) return const HubApiResult.fail(HubApiError('Client closed'));
    try {
      var uri = Uri.parse('$baseUrl$path');
      if (query != null && query.isNotEmpty) {
        uri = uri.replace(queryParameters: query);
      }
      final r = await _client.get(uri, headers: _authHeaders).timeout(timeout);
      dynamic data;
      try {
        data = jsonDecode(utf8.decode(r.bodyBytes));
      } catch (_) {
        data = null;
      }
      if (r.statusCode == 200) {
        if (data is Map<String, dynamic>) return HubApiResult.ok(data);
        if (data is List) return HubApiResult.ok({'items': data});
        return const HubApiResult.fail(HubApiError('Unexpected response'));
      }
      final rawDetail = data is Map ? data['detail'] : null;
      final detail = rawDetail is String
          ? rawDetail
          : rawDetail is Map && rawDetail['message'] != null
              ? '${rawDetail['message']}'
              : null;
      return HubApiResult.fail(HubApiError(
        detail ?? 'Request failed (${r.statusCode})',
        statusCode: r.statusCode,
        detail: detail,
      ));
    } catch (e) {
      return HubApiResult.fail(HubApiError(e.toString()));
    }
  }

  /// Shared JSON POST returning a typed [HubApiResult].
  Future<HubApiResult<Map<String, dynamic>>> postResult(
    String path, [
    Map<String, dynamic>? body,
    Duration timeout = const Duration(seconds: 15),
  ]) async {
    if (_closed) return const HubApiResult.fail(HubApiError('Client closed'));
    try {
      final r = await _client
          .post(Uri.parse('$baseUrl$path'),
              headers: _jsonHeaders(),
              body: jsonEncode(body ?? <String, dynamic>{}))
          .timeout(timeout);
      dynamic data;
      try {
        data = jsonDecode(utf8.decode(r.bodyBytes));
      } catch (_) {
        data = null;
      }
      if (r.statusCode >= 200 && r.statusCode < 300) {
        if (data is Map<String, dynamic>) return HubApiResult.ok(data);
        if (data is List) return HubApiResult.ok({'items': data});
        if (r.bodyBytes.isEmpty) return HubApiResult.ok(<String, dynamic>{});
        return const HubApiResult.fail(HubApiError('Unexpected response'));
      }
      final rawDetail = data is Map ? data['detail'] : null;
      final detail = rawDetail is String
          ? rawDetail
          : rawDetail is Map && rawDetail['message'] != null
              ? '${rawDetail['message']}'
              : null;
      return HubApiResult.fail(HubApiError(
        detail ?? 'Request failed (${r.statusCode})',
        statusCode: r.statusCode,
        detail: detail,
      ));
    } catch (e) {
      return HubApiResult.fail(HubApiError(e.toString()));
    }
  }

  Future<Map<String, dynamic>> get(String path) async {
    final res = await getResult(path);
    return res.isOk ? res.data! : res.error!.toLegacyMap();
  }

  /// Sends a JSON POST to the configured hub. Errors match [get].
  Future<Map<String, dynamic>> post(String path,
      [Map<String, dynamic>? body]) async {
    final res = await postResult(path, body);
    return res.isOk ? res.data! : res.error!.toLegacyMap();
  }

  /// Group and beacon reads may wait for the central hub before falling back.
  Future<Map<String, dynamic>> _getShared(String path,
      [Map<String, String>? query]) async {
    final res = await getResult(path,
        query: query, timeout: const Duration(seconds: 15));
    return res.isOk ? res.data! : res.error!.toLegacyMap();
  }

  Future<Map<String, dynamic>> createGroup(String name, String leader) =>
      post('/api/groups/create', {'name': name, 'leader': leader});

  Future<Map<String, dynamic>> joinGroup(String code, String member) => post(
      '/api/groups/join',
      {'code': code.trim().toUpperCase(), 'member': member});

  Future<Map<String, dynamic>> leaveGroup(String code, String member) => post(
      '/api/groups/leave',
      {'code': code.trim().toUpperCase(), 'member': member});

  Future<Map<String, dynamic>> groupDetails(String code) => _getShared(
      '/api/groups/${Uri.encodeComponent(code.trim().toUpperCase())}');

  Future<Map<String, dynamic>> myGroups(String member) =>
      _getShared('/api/groups/mine/${Uri.encodeComponent(member.trim())}');

  Future<Map<String, dynamic>> beacons({String system = '', String? group}) =>
      _getShared('/api/beacons/list', {
        if (system.trim().isNotEmpty) 'system': system.trim(),
        if (group != null && group.trim().isNotEmpty)
          'group': group.trim().toUpperCase(),
      });

  Future<Map<String, dynamic>> dropBeacon({
    required String kind,
    num x = 0,
    num y = 0,
    num z = 0,
    String label = '',
    String system = '',
    num ttlS = 900,
    String? member,
    String? group,
  }) =>
      post('/api/beacons/create', {
        'kind': kind,
        'x': x,
        'y': y,
        'z': z,
        'label': label,
        'system': system,
        'ttl_s': ttlS,
        if (member != null && member.isNotEmpty) 'member': member,
        if (group != null && group.trim().isNotEmpty)
          'group': group.trim().toUpperCase(),
      });

  Future<Map<String, dynamic>> currentMode() => get('/api/mode/current');

  Future<Map<String, dynamic>> layout() => get('/api/layout/');

  Future<Map<String, dynamic>> saveLayout(List<String> panels) =>
      post('/api/layout/', {'panels': panels});

  Future<Map<String, dynamic>> hologramMesh(String name) async {
    if (_closed) return {'status': 'unavailable', 'error': 'Client closed'};
    try {
      final encoded = Uri.encodeComponent(name);
      final r = await _client
          .get(Uri.parse('$baseUrl/api/hologram/mesh/$encoded'),
              headers: _authHeaders)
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
          .get(Uri.parse('$baseUrl/api/hologram/catalog'),
              headers: _authHeaders)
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
                  headers: _jsonHeaders(),
                  body: jsonEncode(body ?? <String, dynamic>{}))
              : _client.get(uri, headers: _authHeaders))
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
        throw BlueprintApiException(message, apiError: HubApiError(message, statusCode: r.statusCode, detail: message));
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

  /// Reputation guidance checklist for a blueprint (current/required rank + steps).
  Future<Map<String, dynamic>> blueprintGuidance(String blueprint,
          {String system = ''}) =>
      _blueprintRequest('/guidance', query: {
        'blueprint': blueprint,
        if (system.isNotEmpty) 'system': system,
      });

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
  Future<Map<String, dynamic>> lookup(String q) =>
      get('/api/lookup?q=${Uri.encodeComponent(q)}');
}

class BlueprintApiException implements Exception {
  final String message;
  final HubApiError? apiError;
  const BlueprintApiException(this.message, {this.apiError});
  @override
  String toString() => message;
}
