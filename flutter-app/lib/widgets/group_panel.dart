import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../services/hub_api.dart';
import '../theme/mongrel_theme.dart';
import 'cockpit_panel.dart';

class GroupPanel extends StatefulWidget {
  final HubApi api;
  final ValueChanged<String?>? onChanged;
  const GroupPanel({super.key, required this.api, this.onChanged});

  static const String prefsKey = 'mongrel_hub_active_group';
  static String storageKey(String baseUrl) => '$prefsKey|$baseUrl';

  @override
  State<GroupPanel> createState() => _GroupPanelState();
}

class _GroupPanelState extends State<GroupPanel> {
  final _codeController = TextEditingController();
  final _nameController = TextEditingController();
  Timer? _timer;
  bool _busy = true;
  bool _refreshing = false;
  bool _configured = false;
  bool _isError = false;
  int _version = 0;
  String _member = 'Mongrel';
  String? _code;
  String? _source;
  Map<String, dynamic> _group = {};
  List<Map<String, dynamic>> _mine = [];
  String _status = 'Loading groups…';

  HubApi get _api => widget.api;
  String get _storage => GroupPanel.storageKey(_api.baseUrl);

  @override
  void initState() {
    super.initState();
    unawaited(_init());
    _timer = Timer.periodic(const Duration(seconds: 15), (_) {
      unawaited(_refresh());
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _codeController.dispose();
    _nameController.dispose();
    super.dispose();
  }

  Future<void> _loadMember() async {
    try {
      final config = await _api.get('/api/config/');
      if (!mounted || config['error'] != null) return;
      final name = config['member_name'];
      if (name is String && name.trim().isNotEmpty) {
        _member = name.trim();
        _configured = true;
      }
    } catch (_) {
      // Use the previous or default member name.
    }
  }

  static Map<String, dynamic> _extract(Map<String, dynamic> data) {
    final group = data['group'];
    return group is Map ? Map<String, dynamic>.from(group) : data;
  }

  static String _error(Map<String, dynamic> data) {
    final detail = data['detail'];
    if (detail is String && detail.isNotEmpty) return detail;
    final error = data['error'];
    if (error == 404) return 'Group not found';
    if (error is int) return 'Hub request failed ($error)';
    return 'Could not reach Mongrel Hub';
  }

  static String _sourceLabel(String? source) => switch (source) {
        'central' => 'Central hub',
        'local' => 'Local backup',
        _ => '',
      };

  String _withSource(String text) {
    final label = _sourceLabel(_source);
    return label.isEmpty ? text : '$text · $label';
  }

  Future<void> _init() async {
    String? savedMember;
    try {
      final prefs = await SharedPreferences.getInstance();
      final saved = prefs.getString(_storage);
      if (saved != null && saved.trim().isNotEmpty) {
        _code = saved.trim().toUpperCase();
        savedMember = prefs.getString('$_storage|member');
      }
    } catch (_) {
      // The panel still works without local preferences.
    }
    if (!mounted) return;
    await _loadMember();
    if (!mounted) return;
    if (_code != null && savedMember != null && savedMember.trim().isNotEmpty) {
      _member = savedMember.trim();
    }
    setState(() {
      _busy = false;
      _status = _code == null ? 'No active group' : 'Restoring group…';
    });
    await _refresh();
  }

  Future<void> _save(String storage, String? code, String member) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (code == null) {
        await prefs.remove(storage);
        await prefs.remove('$storage|member');
      } else {
        await prefs.setString('$storage|member', member);
        await prefs.setString(storage, code);
      }
    } catch (_) {
      // Keep the active group in memory if persisting fails.
    }
  }

  bool _containsMember(Map<String, dynamic> group) {
    final members = group['members'];
    if (members is! List) return true;
    return members
        .any((m) => m.toString().trim().toLowerCase() == _member.toLowerCase());
  }

  Future<List<Map<String, dynamic>>?> _fetchMine() async {
    final data = await _api.myGroups(_member);
    if (data['error'] != null) return null;
    final groups = data['groups'];
    if (groups is! List) return [];
    return [
      for (final g in groups)
        if (g is Map && g['code'] != null) Map<String, dynamic>.from(g),
    ];
  }

  Future<void> _refresh() async {
    if (!mounted || _busy || _refreshing) return;
    _refreshing = true;
    final version = _version;
    try {
      if (_code == null && !_configured) await _loadMember();
      if (!mounted || version != _version) return;
      final code = _code;
      Map<String, dynamic>? detail;
      if (code != null) detail = await _api.groupDetails(code);
      if (!mounted || version != _version) return;
      final mine = await _fetchMine();
      if (!mounted || version != _version) return;
      setState(() {
        if (mine != null) _mine = mine;
        if (detail != null && code != null) {
          if (detail['error'] != null) {
            _source = null;
            _isError = true;
            _status = _error(detail);
          } else {
            _group = _extract(detail);
            _source = detail['source']?.toString();
            _isError = !_containsMember(_group);
            _status = _withSource(_isError
                ? 'You are no longer a member of this group'
                : 'Active');
          }
        }
      });
    } catch (_) {
      if (mounted && version == _version) {
        setState(() {
          _source = null;
          _isError = true;
          _status = 'Could not reach Mongrel Hub';
        });
      }
    } finally {
      _refreshing = false;
    }
  }

  void _startAction() {
    _version++;
    setState(() {
      _busy = true;
      _isError = false;
      _status = 'Contacting hub…';
    });
  }

  void _fail(String message) {
    if (!mounted) return;
    setState(() {
      _busy = false;
      _isError = true;
      _status = message;
    });
  }

  Future<void> _join([String? selected]) async {
    if (_busy) return;
    final code = (selected ?? _codeController.text).trim().toUpperCase();
    if (!RegExp(r'^[A-Z0-9]{5}$').hasMatch(code)) {
      _fail('Enter a 5-character group code');
      return;
    }
    if (code == _code) {
      _fail('This group is already active');
      return;
    }
    await _enter(create: false, code: code);
  }

  Future<void> _enter({required bool create, String code = ''}) async {
    if (_busy) return;
    _startAction();
    final api = _api;
    final storage = _storage;
    try {
      if (!_configured) await _loadMember();
      if (!mounted) return;
      final effectiveMember = _member;
      final requestedName = _nameController.text.trim();
      final name =
          requestedName.isNotEmpty ? requestedName : '$effectiveMember OP';
      final data = create
          ? await api.createGroup(name, effectiveMember)
          : await api.joinGroup(code, effectiveMember);
      if (data['error'] != null) {
        _fail(_error(data));
        return;
      }
      final group = _extract(data);
      final resultCode =
          (data['code'] ?? group['code'] ?? '').toString().trim().toUpperCase();
      if (resultCode.isEmpty) {
        _fail('The hub did not return a group code');
        return;
      }
      await _save(storage, resultCode, effectiveMember);
      if (!mounted) return;
      setState(() {
        _code = resultCode;
        _member = effectiveMember;
        _group = group;
        _source = data['source']?.toString();
        _mine = [
          group,
          ..._mine
              .where((g) => g['code'].toString().toUpperCase() != resultCode),
        ];
        _codeController.clear();
        _nameController.clear();
        _busy = false;
        _isError = false;
        _status = _withSource(create ? 'Group created' : 'Joined group');
      });
      widget.onChanged?.call(resultCode);
    } catch (_) {
      _fail('Could not reach Mongrel Hub');
    }
  }

  Future<void> _leave() async {
    final code = _code;
    if (_busy || code == null) return;
    _startAction();
    final storage = _storage;
    try {
      final data = await _api.leaveGroup(code, _member);
      if (data['error'] != null && data['error'] != 404) {
        _fail(_error(data));
        return;
      }
      await _save(storage, null, _member);
      if (!mounted) return;
      setState(() {
        _code = null;
        _group = {};
        _source = data['source']?.toString();
        _mine = _mine
            .where((g) => g['code'].toString().toUpperCase() != code)
            .toList();
        _busy = false;
        _isError = false;
        _status = data['error'] == 404
            ? 'Group no longer exists'
            : _withSource('Left group $code');
      });
      widget.onChanged?.call(null);
      await _loadMember();
      if (mounted) setState(() {});
    } catch (_) {
      _fail('Could not reach Mongrel Hub');
    }
  }

  Future<void> _copy() async {
    final code = _code;
    if (code == null) return;
    try {
      await Clipboard.setData(ClipboardData(text: code));
    } catch (_) {
      return;
    }
    if (!mounted) return;
    setState(() {
      _isError = false;
      _status = _withSource('Code copied');
    });
  }

  @override
  Widget build(BuildContext context) {
    final code = _code;
    final members = _group['members'] is List
        ? (_group['members'] as List).map((m) => m.toString()).toList()
        : <String>[];
    final others = _mine
        .where((g) => g['code'].toString().toUpperCase() != code)
        .take(8)
        .toList();
    return CockpitPanel(
      title: 'OP GROUP',
      status: code == null ? 'STANDBY' : 'ACTIVE',
      statusColor:
          code == null ? MongrelTheme.textSecondary : MongrelTheme.statusOk,
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('MEMBER  //  $_member',
                style: MongrelTheme.monoStyle(size: 10)),
            const SizedBox(height: 10),
            if (code != null) ...[
              Row(children: [
                Expanded(
                  child: SelectableText(code,
                      key: const ValueKey('group-active-code'),
                      style: MongrelTheme.monoStyle(
                          size: 26,
                          color: MongrelTheme.accent,
                          weight: FontWeight.w700,
                          spacing: 4)),
                ),
                IconButton(
                  tooltip: 'Copy group code',
                  onPressed: _copy,
                  icon: const Icon(Icons.copy,
                      size: 17, color: MongrelTheme.textSecondary),
                ),
                IconButton(
                  tooltip: 'Refresh group',
                  onPressed: _busy ? null : () => unawaited(_refresh()),
                  icon: const Icon(Icons.refresh,
                      size: 18, color: MongrelTheme.textSecondary),
                ),
              ]),
              if (_group['name'] != null)
                Text(_group['name'].toString(),
                    style: const TextStyle(color: MongrelTheme.textPrimary)),
              if (members.isNotEmpty) ...[
                const SizedBox(height: 8),
                Wrap(spacing: 5, runSpacing: 5, children: [
                  for (final member in members)
                    HudPill(member,
                        color: member == _group['leader']
                            ? MongrelTheme.accent
                            : MongrelTheme.textSecondary),
                ]),
              ],
            ] else ...[
              Row(children: [
                Expanded(
                  child: TextField(
                    key: const ValueKey('group-code-field'),
                    controller: _codeController,
                    enabled: !_busy,
                    maxLength: 5,
                    textCapitalization: TextCapitalization.characters,
                    textInputAction: TextInputAction.go,
                    onSubmitted: (_) => unawaited(_join()),
                    style: MongrelTheme.monoStyle(
                        size: 14, color: MongrelTheme.textPrimary, spacing: 2),
                    decoration: const InputDecoration(
                      labelText: 'Group code',
                      hintText: 'ABCDE',
                      counterText: '',
                      isDense: true,
                      border: OutlineInputBorder(),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                OutlinedButton(
                  key: const ValueKey('group-join'),
                  onPressed: _busy ? null : () => unawaited(_join()),
                  child: const Text('JOIN'),
                ),
              ]),
              const SizedBox(height: 12),
              TextField(
                key: const ValueKey('group-name-field'),
                controller: _nameController,
                enabled: !_busy,
                maxLength: 80,
                style: const TextStyle(
                    fontSize: 13, color: MongrelTheme.textPrimary),
                decoration: const InputDecoration(
                  labelText: 'New group name (optional)',
                  counterText: '',
                  isDense: true,
                  border: OutlineInputBorder(),
                ),
                onSubmitted: (_) => unawaited(_enter(create: true)),
              ),
              const SizedBox(height: 8),
              FilledButton.icon(
                key: const ValueKey('group-create'),
                onPressed: _busy ? null : () => unawaited(_enter(create: true)),
                icon: const Icon(Icons.group_add, size: 17),
                label: const Text('CREATE GROUP'),
              ),
            ],
            const SizedBox(height: 10),
            Text(_status,
                key: const ValueKey('group-status'),
                style: MongrelTheme.monoStyle(
                    size: 10,
                    spacing: .2,
                    color: _isError
                        ? MongrelTheme.statusWarn
                        : MongrelTheme.textSecondary)),
            if (code != null) ...[
              const SizedBox(height: 10),
              OutlinedButton.icon(
                key: const ValueKey('group-leave'),
                onPressed: _busy ? null : () => unawaited(_leave()),
                style: OutlinedButton.styleFrom(
                    foregroundColor: MongrelTheme.statusCrit),
                icon: const Icon(Icons.logout, size: 16),
                label: const Text('LEAVE GROUP'),
              ),
            ],
            if (code == null && others.isNotEmpty) ...[
              const SizedBox(height: 14),
              Text('YOUR GROUPS',
                  style: MongrelTheme.monoStyle(
                      size: 10, color: MongrelTheme.accent)),
              const SizedBox(height: 4),
              for (final g in others)
                InkWell(
                  onTap: _busy
                      ? null
                      : () => unawaited(_join(g['code'].toString())),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 7),
                    child: Row(children: [
                      HudPill(g['code'].toString()),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text((g['name'] ?? 'OP group').toString(),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                                fontSize: 12, color: MongrelTheme.textPrimary)),
                      ),
                      const Icon(Icons.chevron_right,
                          size: 16, color: MongrelTheme.textSecondary),
                    ]),
                  ),
                ),
            ],
          ],
        ),
      ),
    );
  }
}
