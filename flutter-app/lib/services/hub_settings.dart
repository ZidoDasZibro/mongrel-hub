import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

/// Current Mongrel Hub release version shown to testers.
const String appVersion = '1.18.0';

/// Hub URL configuration shared by the desktop and mobile builds.
const String desktopHubUrl = 'http://127.0.0.1';

/// Candidate localhost URLs probed when auto-detecting a local hub
/// (port 80 first, then the automatic fallback ports 8000-8005).
const List<String> localHubCandidates = [
  'http://127.0.0.1',
  'http://127.0.0.1:8000',
  'http://127.0.0.1:8001',
  'http://127.0.0.1:8002',
  'http://127.0.0.1:8003',
  'http://127.0.0.1:8004',
  'http://127.0.0.1:8005',
];
const String lanHubIpUrl = 'http://192.168.178.31';
const String lanHubNameUrl = 'http://mongrel-hub.local';

/// Quick presets offered in the Hub connection dialog.
const List<(String, String)> hubUrlPresets = [
  ('PC on LAN (IP)', lanHubIpUrl),
  ('PC on LAN (name)', lanHubNameUrl),
  ('This device', desktopHubUrl),
];

/// Desktop builds talk to the hub on the same machine; phones/tablets reach
/// the Nobara PC over the LAN.
String defaultHubUrl({TargetPlatform? platform}) {
  if (kIsWeb) return desktopHubUrl;
  switch (platform ?? defaultTargetPlatform) {
    case TargetPlatform.android:
    case TargetPlatform.iOS:
      return lanHubIpUrl;
    default:
      return desktopHubUrl;
  }
}

/// Normalizes user input into a hub base URL, or returns null if invalid.
/// Accepts "192.168.178.31", "mongrel-hub.local:80", "http://host/".
String? normalizeHubUrl(String input) {
  var value = input.trim();
  if (value.isEmpty) return null;
  if (!value.contains('://')) value = 'http://$value';
  final uri = Uri.tryParse(value);
  if (uri == null || uri.host.isEmpty) return null;
  final scheme = uri.scheme.toLowerCase();
  if (scheme != 'http' && scheme != 'https') return null;
  var path = uri.path;
  while (path.endsWith('/')) {
    path = path.substring(0, path.length - 1);
  }
  final port = uri.hasPort ? ':${uri.port}' : '';
  return '$scheme://${uri.host}$port$path';
}

/// Probes localhost ports 80 and 8000-8005 for a running Mongrel Hub
/// (`/api/health` returning HTTP 200 with `status == 'ok'`).
Future<String?> discoverLocalHubUrl({
  http.Client? client,
  Duration timeout = const Duration(milliseconds: 600),
}) async {
  final ownClient = client == null;
  final c = client ?? http.Client();
  try {
    for (final base in localHubCandidates) {
      try {
        final r = await c.get(Uri.parse('$base/api/health')).timeout(timeout);
        if (r.statusCode == 200) {
          final data = jsonDecode(utf8.decode(r.bodyBytes));
          if (data is Map && (data['ok'] == true || data['status'] == 'ok')) {
            return base;
          }
        }
      } catch (_) {
        // Port not running a hub; try next candidate.
      }
    }
    return null;
  } finally {
    if (ownClient) c.close();
  }
}

/// Second-screen mode: the launcher stores this device's second-screen hub
/// address in its own file and passes the file path in this environment
/// variable, so the normal local hub address stays unchanged.
const String secondScreenPrefsEnv = 'MONGREL_SECOND_SCREEN_PREFS';

String? _secondScreenPrefsOverride;

/// Test seam for the second-screen settings file.
void debugSetSecondScreenPrefsPath(String? path) {
  _secondScreenPrefsOverride = path;
}

String? secondScreenPrefsPath() {
  if (_secondScreenPrefsOverride != null) return _secondScreenPrefsOverride;
  if (kIsWeb) return null;
  try {
    final value = Platform.environment[secondScreenPrefsEnv]?.trim();
    return (value == null || value.isEmpty) ? null : value;
  } catch (_) {
    return null;
  }
}

bool get secondScreenMode => secondScreenPrefsPath() != null;

Future<String?> _loadSecondScreenUrl() async {
  final path = secondScreenPrefsPath();
  if (path == null) return null;
  try {
    final data = jsonDecode(await File(path).readAsString());
    if (data is Map && data['hub_url'] is String) {
      return normalizeHubUrl(data['hub_url'] as String);
    }
  } catch (_) {
    // Missing or unreadable file: fall back to the normal settings.
  }
  return null;
}

Future<bool> _saveSecondScreenUrl(String url) async {
  final path = secondScreenPrefsPath();
  if (path == null) return false;
  try {
    final file = File(path);
    Map<String, dynamic> data = {};
    try {
      final loaded = jsonDecode(await file.readAsString());
      if (loaded is Map) data = Map<String, dynamic>.from(loaded);
    } catch (_) {}
    data['hub_url'] = url;
    await file.parent.create(recursive: true);
    await file.writeAsString(jsonEncode(data));
    return true;
  } catch (_) {
    return false;
  }
}

/// Compares this app's version with the hub it is connected to.
/// Returns a notice when they differ, otherwise null.
String? hubVersionNotice(String? hubVersion, {String ownVersion = appVersion}) {
  final remote = (hubVersion ?? '').trim();
  if (remote.isEmpty || remote == ownVersion) return null;
  List<int> parts(String v) => RegExp(r'\d+')
      .allMatches(v)
      .take(3)
      .map((m) => int.parse(m.group(0)!))
      .toList();
  final a = parts(remote);
  final b = parts(ownVersion);
  var newer = false;
  for (var i = 0; i < 3; i++) {
    final x = i < a.length ? a[i] : 0;
    final y = i < b.length ? b[i] : 0;
    if (x != y) {
      newer = x > y;
      break;
    }
  }
  if (newer) {
    return 'Update available: this app is Mongrel Hub ' + ownVersion + ', but the connected hub is ' + remote + '. Update this app so both match.';
  }
  return 'Version mismatch: this app is Mongrel Hub ' + ownVersion + ', but the connected hub is ' + remote + '. Update the hub so both match.';
}

class HubSettings {
  static const String prefsKey = 'mongrel_hub_base_url';

  /// Saved hub URL, or the platform default when nothing valid is stored.
  static Future<String> load({TargetPlatform? platform}) async {
    final second = await _loadSecondScreenUrl();
    if (second != null) return second;
    try {
      final prefs = await SharedPreferences.getInstance();
      final saved = prefs.getString(prefsKey);
      final normalized = saved == null ? null : normalizeHubUrl(saved);
      if (normalized != null) return normalized;
    } catch (_) {
      // Preferences unavailable (e.g. tests without a mock); use the default.
    }
    return defaultHubUrl(platform: platform);
  }

  /// Loads the saved URL if present; on desktop with no saved URL, probes
  /// local ports 80 and 8000-8005 before falling back to [defaultHubUrl].
  static Future<String> loadOrDiscover({
    TargetPlatform? platform,
    http.Client? client,
  }) async {
    final second = await _loadSecondScreenUrl();
    if (second != null) return second;
    try {
      final prefs = await SharedPreferences.getInstance();
      final saved = prefs.getString(prefsKey);
      final normalized = saved == null ? null : normalizeHubUrl(saved);
      if (normalized != null) return normalized;
    } catch (_) {}
    final target = platform ?? defaultTargetPlatform;
    final isMobile =
        !kIsWeb && (target == TargetPlatform.android || target == TargetPlatform.iOS);
    if (!isMobile) {
      final found = await discoverLocalHubUrl(client: client);
      if (found != null) return found;
    }
    return defaultHubUrl(platform: platform);
  }

  static Future<void> save(String url) async {
    if (secondScreenMode) {
      if (await _saveSecondScreenUrl(url)) return;
    }
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(prefsKey, url);
    } catch (_) {
      // Keep the in-memory URL even if persisting fails.
    }
  }
}
