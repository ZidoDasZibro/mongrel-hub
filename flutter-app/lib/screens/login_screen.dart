import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/hub_api.dart';
import '../services/hub_settings.dart';
import '../widgets/hub_connection_dialog.dart';
import '../theme/mongrel_theme.dart';

/// Creates a random URL-safe nonce (32 characters) for one Discord login attempt.
String generateLoginNonce([Random? random]) {
  final rng = random ?? Random.secure();
  final bytes = List<int>.generate(24, (_) => rng.nextInt(256));
  return base64Url.encode(bytes).replaceAll('=', '');
}

/// Discord login for the app. Opens the browser, then polls the hub for the
/// session token that belongs to this attempt's nonce.
class LoginScreen extends StatefulWidget {
  /// Called with the session token after a successful Discord login.
  final void Function(String token) onLoggedIn;

  /// Called when the user chooses to use the app without logging in.
  final VoidCallback onSkip;

  /// Called with a new hub URL chosen through "Second screen / connect to another hub".
  final void Function(String url)? onHubChanged;

  /// Hub base URL (saved setting or platform default).
  final String? hubUrl;

  /// Optional pre-configured HubApi (used in widget tests).
  final HubApi? api;

  /// Test seam for opening the browser.
  final Future<bool> Function(Uri uri)? launcher;

  final Duration pollInterval;
  final int maxPolls;

  const LoginScreen({
    super.key,
    required this.onLoggedIn,
    required this.onSkip,
    this.onHubChanged,
    this.hubUrl,
    this.api,
    this.launcher,
    this.pollInterval = const Duration(seconds: 2),
    this.maxPolls = 30,
  });

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  late HubApi api =
      widget.api ?? HubApi(baseUrl: widget.hubUrl ?? defaultHubUrl());
  late final bool _ownsApi = widget.api == null;
  bool waiting = false;
  bool _cancelled = false;
  String? error;
  String? versionNotice;

  @override
  void initState() {
    super.initState();
    unawaited(_checkVersion());
  }

  Future<void> _checkVersion() async {
    try {
      final status = await api.hubStatus();
      final notice = hubVersionNotice(status['version']?.toString());
      if (mounted && notice != versionNotice) {
        setState(() => versionNotice = notice);
      }
    } catch (_) {
      // Hub unreachable: the login attempt shows its own error.
    }
  }

  Future<void> _connectToAnotherHub() async {
    final chosen = await showHubConnectionDialog(context, api.baseUrl);
    if (chosen == null || !mounted || chosen == api.baseUrl) return;
    await HubSettings.save(chosen);
    if (!mounted) return;
    if (_ownsApi) api.close();
    setState(() {
      api = HubApi(baseUrl: chosen);
      error = null;
      versionNotice = null;
    });
    widget.onHubChanged?.call(chosen);
    unawaited(_checkVersion());
  }

  @override
  void dispose() {
    _cancelled = true;
    if (_ownsApi) {
      api.close();
    }
    super.dispose();
  }

  Future<bool> _open(Uri uri) {
    final launcher = widget.launcher;
    if (launcher != null) return launcher(uri);
    return launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  Future<void> _login() async {
    setState(() {
      waiting = true;
      error = null;
      _cancelled = false;
    });
    final nonce = generateLoginNonce();
    final uri = Uri.parse(
        '${api.baseUrl}/api/org/login?client=flutter&nonce=${Uri.encodeQueryComponent(nonce)}');
    try {
      final status = await api.orgStatus();
      if (!mounted || _cancelled) return;
      if (status['error'] != null && status['central_reachable'] != false && status['auth_configured'] != true) {
        setState(() => error =
            'Could not check Discord login status: ${status['error']}. You can continue without login.');
        return;
      }
      if (status['central_reachable'] == false) {
        setState(() => error =
            'Central login server is unreachable. Check your internet connection or continue without login.');
        return;
      }
      if (status['auth_configured'] != true) {
        setState(() => error =
            'Discord login is not available right now. You can continue without login.');
        return;
      }
      final ok = await _open(uri);
      if (!mounted || _cancelled) return;
      if (!ok) {
        setState(() => error = 'Could not open the browser.');
        return;
      }
      // Poll for the token bound to this nonce (every 2 s, up to 60 s).
      for (var i = 0; i < widget.maxPolls; i++) {
        await Future<void>.delayed(widget.pollInterval);
        if (!mounted || _cancelled) return;
        final r = await api.get(
            '/api/org/flutter-token?nonce=${Uri.encodeQueryComponent(nonce)}');
        if (!mounted || _cancelled) return;
        final token = r['token'];
        if (token is String && token.isNotEmpty) {
          widget.onLoggedIn(token);
          return;
        }
        final pollStatus = r['status']?.toString();
        if (pollStatus == 'not_member') {
          setState(() => error =
              r['error']?.toString() ??
                  'This app is only for members of our Discord server.');
          return;
        }
        if (pollStatus == 'cancelled') {
          setState(() => error = 'Discord login was cancelled.');
          return;
        }
        if (pollStatus == 'expired') {
          setState(() => error = 'Login session expired. Try again.');
          return;
        }
        if (pollStatus == 'central_unreachable') {
          setState(() => error =
              'Central login server is unreachable. Check your internet connection and try again.');
          return;
        }
        if (pollStatus == 'error') {
          setState(() =>
              error = r['error']?.toString() ?? 'Discord login failed. Try again.');
          return;
        }
      }
      setState(() => error = 'Login timed out. Try again.');
    } catch (e) {
      if (mounted) setState(() => error = 'Could not reach Mongrel Hub: $e');
    } finally {
      if (mounted) setState(() => waiting = false);
    }
  }

  void _cancel() {
    setState(() {
      _cancelled = true;
      waiting = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text(
                  'MONGREL HUB',
                  style: TextStyle(
                    fontSize: 28,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 2,
                    color: MongrelTheme.accent,
                  ),
                ),
                const SizedBox(height: 8),
                const Text(
                  'Login with Discord to continue',
                  style: TextStyle(color: MongrelTheme.textSecondary),
                ),
                const SizedBox(height: 32),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton.icon(
                    key: const Key('discord-login-button'),
                    onPressed: waiting ? null : _login,
                    icon: waiting
                        ? const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.login),
                    label: Text(
                        waiting ? 'Waiting for Discord…' : 'Login with Discord'),
                  ),
                ),
                const SizedBox(height: 12),
                if (waiting)
                  TextButton(
                    onPressed: _cancel,
                    child: const Text('Cancel'),
                  ),
                TextButton.icon(
                  key: const Key('second-screen-connect'),
                  onPressed: waiting ? null : _connectToAnotherHub,
                  icon: const Icon(Icons.devices_other, size: 18),
                  label: const Text('Second screen / connect to another hub'),
                ),
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: Text(
                    'Hub: ' + api.baseUrl,
                    key: const Key('login-hub-url'),
                    style: const TextStyle(
                        color: MongrelTheme.textSecondary, fontSize: 11),
                  ),
                ),
                TextButton(
                  key: const Key('continue-without-login'),
                  onPressed: waiting ? null : widget.onSkip,
                  child: const Text(
                    'Continue without login',
                    style: TextStyle(color: MongrelTheme.textSecondary),
                  ),
                ),
                if (versionNotice != null) ...[
                  const SizedBox(height: 16),
                  Text(
                    versionNotice!,
                    key: const Key('login-version-notice'),
                    textAlign: TextAlign.center,
                    style: const TextStyle(color: MongrelTheme.statusWarn),
                  ),
                ],
                if (error != null) ...[
                  const SizedBox(height: 16),
                  Text(
                    error!,
                    key: const Key('login-error-text'),
                    textAlign: TextAlign.center,
                    style: const TextStyle(color: Colors.redAccent),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

