import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';

import '../services/hub_api.dart';
import '../theme/mongrel_theme.dart';
import 'cockpit_panel.dart';

class LookupPanel extends StatefulWidget {
  final HubApi api;
  const LookupPanel({super.key, required this.api});

  @override
  State<LookupPanel> createState() => _LookupPanelState();
}

class _LookupPanelState extends State<LookupPanel> {
  final _controller = TextEditingController();
  bool _loading = false;
  String? _error;
  String? _hint;
  Map<String, dynamic>? _data;
  String _query = '';
  int _seq = 0;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  static String _value(dynamic v) {
    if (v == null || v == '') return '—';
    if (v is List) return v.isEmpty ? '—' : v.map(_value).join(', ');
    if (v is Map) return jsonEncode(v);
    return v.toString();
  }

  static List<dynamic> _list(dynamic v) =>
      v is List ? v.where((x) => x != null).toList() : <dynamic>[];

  static String _systems(dynamic v) {
    const names = {'S': 'Stanton', 'P': 'Pyro', 'N': 'Nyx'};
    if (v is String && RegExp(r'^[SPN]+$').hasMatch(v)) {
      return v.split('').map((c) => names[c]!).join(', ');
    }
    return _value(v);
  }

  Future<void> _search() async {
    final q = _controller.text.trim();
    final seq = ++_seq;
    if (q.isEmpty) {
      setState(() {
        _loading = false;
        _error = null;
        _data = null;
        _hint = 'Enter an ore or commodity name.';
      });
      return;
    }
    setState(() {
      _loading = true;
      _error = null;
      _hint = null;
      _data = null;
      _query = q;
    });
    try {
      final d = await widget.api.lookup(q);
      if (!mounted || seq != _seq) return;
      setState(() {
        _loading = false;
        if (d.containsKey('error')) {
          final e = d['error'];
          if (e == 401) {
            _error =
                'Lookup failed (HTTP 401): Log in with Discord to see this';
          } else if (e is int) {
            _error = 'Lookup failed (HTTP $e)';
          } else if (e == 'Unexpected response') {
            _error = 'Lookup failed: unexpected response from the hub.';
          } else {
            _error = 'Lookup failed: could not reach the hub.';
          }
        } else if (d.containsKey('items')) {
          _error = 'Lookup failed: unexpected response from the hub.';
        } else {
          _data = d;
        }
      });
    } catch (_) {
      if (!mounted || seq != _seq) return;
      setState(() {
        _loading = false;
        _error = 'Lookup failed: could not reach the hub.';
      });
    }
  }

  Widget _heading(String text) => Padding(
        padding: const EdgeInsets.only(top: 14, bottom: 6),
        child: Text(
          text.toUpperCase(),
          style: MongrelTheme.monoStyle(
            size: 11,
            color: MongrelTheme.accent,
            weight: FontWeight.w600,
          ),
        ),
      );

  Widget _text(String text, {bool primary = false}) => Text(
        text,
        style: TextStyle(
          fontSize: 13,
          color:
              primary ? MongrelTheme.textPrimary : MongrelTheme.textSecondary,
        ),
      );

  List<Widget> _results(Map<String, dynamic> d) {
    final ores = _list(d['matching_ores']).whereType<Map>().toList();
    final crafts = _list(d['crafts_into']);
    final inventory = _list(d['inventory_matches']).whereType<Map>().toList();
    final price = d['price'];
    final hasPrice = price != null && price != '';
    final note = d['note'];
    final out = <Widget>[const SizedBox(height: 14)];

    if (ores.isEmpty && crafts.isEmpty && inventory.isEmpty && !hasPrice) {
      out.add(_text('No results', primary: true));
    } else {
      final q = d['query'];
      out.add(
        _text('Results for ${_value(q == null || q == '' ? _query : q)}'),
      );
      if (ores.isNotEmpty) {
        out.add(_heading('Ore info'));
        for (final o in ores) {
          out.add(
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _text(_value(o['ore']), primary: true),
                  _text(
                    'Signal: ${_value(o['base_signal'])} · Systems: ${_systems(o['systems'])}',
                  ),
                ],
              ),
            ),
          );
        }
      }
      out.add(_heading('Price'));
      if (!hasPrice) {
        out.add(_text('No price available'));
      } else if (price is Map) {
        final name = price['name'];
        out.add(
          _text(
            '${name == null || name == '' ? 'Price' : _value(name)}: ${_value(price['value'])}',
            primary: true,
          ),
        );
      } else {
        out.add(_text(_value(price), primary: true));
      }
      if (crafts.isNotEmpty) {
        out.add(_heading('Crafts into'));
        out.add(_text(crafts.map(_value).join(', '), primary: true));
      }
      if (inventory.isNotEmpty) {
        out.add(_heading('Inventory matches'));
        for (final i in inventory) {
          out.add(
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _text(_value(i['name']), primary: true),
                  _text(
                    'Quantity: ${_value(i['quantity'])} · Location: ${_value(i['location'])} · Quality: ${_value(i['quality'])}',
                  ),
                ],
              ),
            ),
          );
        }
      }
    }
    if (note != null && note != '') {
      out.add(const SizedBox(height: 12));
      out.add(
        Text(
          _value(note),
          style: const TextStyle(
            fontSize: 12,
            color: MongrelTheme.textSecondary,
          ),
        ),
      );
    }
    return out;
  }

  @override
  Widget build(BuildContext context) {
    return CockpitPanel(
      title: 'Lookup',
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: TextField(
                    key: const ValueKey('lookup-input'),
                    controller: _controller,
                    textInputAction: TextInputAction.search,
                    onSubmitted: (_) => unawaited(_search()),
                    style: const TextStyle(
                      fontSize: 14,
                      color: MongrelTheme.textPrimary,
                    ),
                    decoration: const InputDecoration(
                      hintText: 'Ore or commodity (e.g. Quantanium)',
                      isDense: true,
                      border: OutlineInputBorder(),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                OutlinedButton(
                  key: const ValueKey('lookup-submit'),
                  onPressed: () => unawaited(_search()),
                  child: const Text('SEARCH'),
                ),
              ],
            ),
            if (_loading) ...[
              const SizedBox(height: 14),
              const LinearProgressIndicator(
                minHeight: 2,
                color: MongrelTheme.accent,
              ),
              const SizedBox(height: 8),
              _text('Loading…'),
            ],
            if (_hint != null) ...[const SizedBox(height: 14), _text(_hint!)],
            if (_error != null) ...[
              const SizedBox(height: 14),
              Text(
                _error!,
                style: const TextStyle(
                  fontSize: 13,
                  color: MongrelTheme.statusCrit,
                ),
              ),
            ],
            if (_data != null) ..._results(_data!),
          ],
        ),
      ),
    );
  }
}
