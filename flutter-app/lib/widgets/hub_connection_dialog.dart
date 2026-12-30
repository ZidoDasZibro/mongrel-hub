import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import '../services/hub_settings.dart';
import '../theme/mongrel_theme.dart';

/// Lets the user view, edit and test the Mongrel Hub URL.
class HubConnectionDialog extends StatefulWidget {
  final String currentUrl;
  final http.Client? client;
  const HubConnectionDialog({super.key, required this.currentUrl, this.client});

  @override
  State<HubConnectionDialog> createState() => _HubConnectionDialogState();
}

class _HubConnectionDialogState extends State<HubConnectionDialog> {
  late final TextEditingController _controller =
      TextEditingController(text: widget.currentUrl);
  String? _result;
  bool _ok = false;
  bool _testing = false;
  String? _error;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _test() async {
    final url = normalizeHubUrl(_controller.text);
    if (url == null) {
      setState(() {
        _error = 'Enter a valid address, e.g. http://192.168.178.31';
        _result = null;
      });
      return;
    }
    setState(() {
      _testing = true;
      _error = null;
      _result = null;
    });
    final client = widget.client ?? http.Client();
    final sw = Stopwatch()..start();
    String message;
    bool ok = false;
    try {
      final r = await client
          .get(Uri.parse('$url/api/telemetry/latest'))
          .timeout(const Duration(seconds: 5));
      if (r.statusCode == 200) {
        ok = true;
        String ship = '';
        try {
          final data = jsonDecode(utf8.decode(r.bodyBytes));
          if (data is Map && data['ship'] is Map) {
            final name = (data['ship'] as Map)['name'];
            if (name != null && '$name'.isNotEmpty) ship = ' · ship: $name';
          }
        } catch (_) {}
        message = 'Connected (${sw.elapsedMilliseconds} ms)$ship';
      } else {
        message = 'Hub answered with HTTP ${r.statusCode}';
      }
    } on TimeoutException {
      message = 'Timed out. Check Wi-Fi and that the hub is running.';
    } catch (e) {
      message = 'Could not reach $url';
    } finally {
      if (widget.client == null) client.close();
    }
    if (!mounted) return;
    setState(() {
      _testing = false;
      _ok = ok;
      _result = message;
    });
  }

  Future<void> _autoDetect() async {
    setState(() {
      _testing = true;
      _error = null;
      _result = null;
    });
    final found = await discoverLocalHubUrl(client: widget.client);
    if (!mounted) return;
    setState(() {
      _testing = false;
      if (found != null) {
        _controller.text = found;
        _ok = true;
        _result = 'Found local hub at $found';
      } else {
        _ok = false;
        _result = 'No local hub found on ports 80 or 8000–8005.';
      }
    });
  }

  void _save() {
    final url = normalizeHubUrl(_controller.text);
    if (url == null) {
      setState(
          () => _error = 'Enter a valid address, e.g. http://192.168.178.31');
      return;
    }
    Navigator.of(context).pop(url);
  }

  @override
  Widget build(BuildContext context) {
    final size = MediaQuery.sizeOf(context);
    return AlertDialog(
      backgroundColor: const Color(0xFF07131B),
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 16),
      title: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text('HUB CONNECTION',
              style: MongrelTheme.monoStyle(
                  size: 14,
                  color: MongrelTheme.accent,
                  weight: FontWeight.w700,
                  spacing: 1.5)),
          Text('v$appVersion',
              key: const ValueKey('hub-app-version'),
              style: MongrelTheme.monoStyle(
                  size: 11, color: MongrelTheme.textSecondary)),
        ],
      ),
      content: SizedBox(
        width: size.width < 480 ? size.width : 440,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                "Address of the Mongrel Hub on your PC (e.g. http://127.0.0.1 or http://127.0.0.1:8000). On a tablet or phone use the PC's LAN address.",
                style: MongrelTheme.monoStyle(
                    size: 11, color: MongrelTheme.textSecondary),
              ),
              const SizedBox(height: 12),
              TextField(
                key: const ValueKey('hub-url-field'),
                controller: _controller,
                keyboardType: TextInputType.url,
                autocorrect: false,
                style: MongrelTheme.monoStyle(
                    size: 13, color: MongrelTheme.textPrimary),
                decoration: InputDecoration(
                  labelText: 'Hub URL',
                  hintText: lanHubIpUrl,
                  errorText: _error,
                  isDense: true,
                  border: const OutlineInputBorder(),
                ),
                onSubmitted: (_) => _save(),
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [
                  for (final (label, url) in hubUrlPresets)
                    ActionChip(
                      key: ValueKey('hub-preset-$url'),
                      label: Text('$label\n$url',
                          style: MongrelTheme.monoStyle(size: 10)),
                      onPressed: () => setState(() {
                        _controller.text = url;
                        _result = null;
                        _error = null;
                      }),
                    ),
                ],
              ),
              if (_result != null) ...[
                const SizedBox(height: 10),
                Row(children: [
                  Icon(_ok ? Icons.check_circle : Icons.error_outline,
                      size: 16,
                      color: _ok
                          ? MongrelTheme.statusOk
                          : MongrelTheme.statusWarn),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(_result!,
                        key: const ValueKey('hub-test-result'),
                        style: MongrelTheme.monoStyle(
                            size: 11,
                            color: _ok
                                ? MongrelTheme.statusOk
                                : MongrelTheme.statusWarn)),
                  ),
                ]),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          key: const ValueKey('hub-auto-detect'),
          onPressed: _testing ? null : _autoDetect,
          child: const Text('AUTO-DETECT'),
        ),
        TextButton(
          onPressed: _testing ? null : _test,
          child: _testing
              ? const SizedBox(
                  width: 14,
                  height: 14,
                  child: CircularProgressIndicator(strokeWidth: 2))
              : const Text('TEST'),
        ),
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('CANCEL'),
        ),
        FilledButton(
          key: const ValueKey('hub-url-save'),
          onPressed: _save,
          child: const Text('SAVE & CONNECT'),
        ),
      ],
    );
  }
}

Future<String?> showHubConnectionDialog(BuildContext context, String currentUrl,
        {http.Client? client}) =>
    showDialog<String>(
      context: context,
      builder: (_) =>
          HubConnectionDialog(currentUrl: currentUrl, client: client),
    );
