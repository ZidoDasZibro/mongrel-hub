import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

/// Current Mongrel Hub release version shown to testers.
const String appVersion = '1.17.1';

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

class HubSettings {
  static const String prefsKey = 'mongrel_hub_base_url';

  /// Saved hub URL, or the platform default when nothing valid is stored.
  static Future<String> load({TargetPlatform? platform}) async {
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
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(prefsKey, url);
    } catch (_) {
      // Keep the in-memory URL even if persisting fails.
    }
  }
}
