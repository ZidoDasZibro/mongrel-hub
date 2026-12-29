import 'dart:async';
import 'package:flutter/material.dart';
import '../services/hub_api.dart';
import '../theme/mongrel_theme.dart';
import 'cockpit_panel.dart';

/// Live gameplay mode from hub telemetry.
class ModeIndicator extends StatefulWidget {
  final HubApi api;
  final ValueChanged<String>? onMode;
  const ModeIndicator({super.key, required this.api, this.onMode});

  static String normalize(dynamic value) {
    final mode = value is String ? value.trim().toLowerCase() : '';
    return const ['flight', 'fps', 'turret', 'mining'].contains(mode)
        ? mode
        : 'unknown';
  }

  @override
  State<ModeIndicator> createState() => _ModeIndicatorState();
}

class _ModeIndicatorState extends State<ModeIndicator> {
  Timer? _timer;
  String _mode = 'unknown';
  bool _inFlight = false;
  bool _offline = false;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _start();
  }

  void _start() {
    _timer?.cancel();
    _generation++;
    _inFlight = false;
    unawaited(_poll());
    _timer = Timer.periodic(const Duration(seconds: 2), (_) {
      unawaited(_poll());
    });
  }

  @override
  void didUpdateWidget(covariant ModeIndicator oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.api, widget.api)) {
      _mode = 'unknown';
      _offline = false;
      _start();
    }
  }

  Future<void> _poll() async {
    if (_inFlight || !mounted) return;
    _inFlight = true;
    final generation = _generation;
    var next = 'unknown';
    var offline = true;
    try {
      final data = await widget.api.currentMode();
      if (data['error'] == null) {
        offline = false;
        next = ModeIndicator.normalize(data['mode']);
      }
    } catch (_) {
      // Keep polling; the next request will retry.
    }
    if (!mounted || generation != _generation) return;
    _inFlight = false;
    final changed = next != _mode;
    if (changed || offline != _offline) {
      setState(() {
        _mode = next;
        _offline = offline;
      });
    }
    if (changed) widget.onMode?.call(next);
  }

  @override
  void dispose() {
    _timer?.cancel();
    _timer = null;
    _generation++;
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final color = _mode == 'unknown'
        ? MongrelTheme.textSecondary
        : _mode == 'turret'
            ? MongrelTheme.statusWarn
            : MongrelTheme.accent;
    return Tooltip(
      message: _offline
          ? 'Gameplay mode unavailable'
          : 'Gameplay mode: ${_mode.toUpperCase()}',
      child: HudPill(_mode.toUpperCase(),
          key: const ValueKey('mode-indicator'), color: color),
    );
  }
}
