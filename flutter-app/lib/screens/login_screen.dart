
import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/hub_api.dart';
import '../services/hub_settings.dart';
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

  /// Hub base URL (saved setting or platform default).
  final String? hubUrl;

  /// Test seam for opening the browser.
  final Future<bool> Function(Uri uri)? launcher;

  final Duration pollInterval;
  final int maxPolls;

  const LoginScreen({
    super.key,
    required this.onLoggedIn,
    required this.onSkip,
    this.hubUrl,
    this.launcher,
    this.pollInterval = const Duration(seconds: 2),
    this.maxPolls = 30,
  });

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  late final HubApi api =
      HubApi(baseUrl: widget.hubUrl ?? defaultHubUrl());
  bool waiting = false;
  bool _cancelled = false;
  String? error;

  @override
  void dispose() {
    _cancelled = true;
    api.close();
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
      if (status['auth_configured'] == false) {
        setState(() => error =
            'Discord login is not set up on this hub. You can continue without login.');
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
      }
      setState(() => error = 'Login timed out. Try again.');
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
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
                TextButton(
                  key: const Key('continue-without-login'),
                  onPressed: waiting ? null : widget.onSkip,
                  child: const Text(
                    'Continue without login',
                    style: TextStyle(color: MongrelTheme.textSecondary),
                  ),
                ),
                if (error != null) ...[
                  const SizedBox(height: 16),
                  Text(
                    error!,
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
