import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../models/blueprint_farmer.dart';
import '../services/hub_api.dart';
import '../theme/mongrel_theme.dart';
import '../widgets/cockpit_panel.dart';
import '../widgets/blueprint_primitives.dart';

part 'blueprint_farmer_details.dart';

class BlueprintFarmerScreen extends StatefulWidget {
  final HubApi api;
  final bool active;
  const BlueprintFarmerScreen(
      {super.key, required this.api, this.active = true});

  @override
  State<BlueprintFarmerScreen> createState() => _BlueprintFarmerScreenState();
}

class _BlueprintFarmerScreenState extends State<BlueprintFarmerScreen>
    with WidgetsBindingObserver {
  HubApi get api => widget.api;
  final _search = TextEditingController();
  final _searchFocus = FocusNode();
  final _detailScroll = ScrollController();
  final _narrowScroll = ScrollController();
  final _planKey = GlobalKey();

  BlueprintCatalog? catalog;
  BlueprintPlan? plan;
  BpMap? guidance;
  BlueprintSession? session;
  List<BpMap> suggestions = [];
  List<BpMap> reputation = [];
  BpMap? history;
  String? selected;
  String category = '';
  String ownership = '';
  String system = '';
  String section = 'planner';
  String repSearch = '';
  String? error;
  String? notice;
  int offset = 0;
  int sourceLimit = 20;
  int suggestionIndex = -1;
  int _catalogSeq = 0, _planSeq = 0, _searchSeq = 0, _sessionSeq = 0;
  int _repSeq = 0, _historySeq = 0;
  bool catalogLoading = false, planLoading = false;
  bool repLoading = false, historyLoading = false;
  bool mutating = false;
  String? busyAction;
  bool _polling = false;
  bool _foreground = true;
  int _pollFailures = 0;
  String? _signature;
  String? _lastSessionJson;
  Timer? _pollTimer, _debounce, _noticeTimer;
  bool _pendingLiveChange = false;

  bool get _visible => mounted && widget.active && _foreground;

  bool _isForeground(AppLifecycleState? s) =>
      s == null ||
      s == AppLifecycleState.resumed ||
      (s == AppLifecycleState.inactive &&
          !kIsWeb &&
          (defaultTargetPlatform == TargetPlatform.linux ||
              defaultTargetPlatform == TargetPlatform.windows ||
              defaultTargetPlatform == TargetPlatform.macOS));

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _foreground = _isForeground(WidgetsBinding.instance.lifecycleState);
    unawaited(_initialLoad());
    _schedule();
  }

  Future<void> _initialLoad() async {
    await Future.wait([_loadCatalog(), _loadSession()]);
    if (!mounted) return;
    final target = session?.target['id'];
    if (selected == null && target != null) {
      await _select('$target', scroll: false);
    }
  }

  @override
  void didUpdateWidget(covariant BlueprintFarmerScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.active != widget.active) {
      _schedule();
      if (_visible) unawaited(_loadSession());
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final before = _visible;
    _foreground = _isForeground(state);
    _schedule();
    if (!before && _visible) unawaited(_loadSession());
  }

  void _schedule() {
    _pollTimer?.cancel();
    _pollTimer = null;
    if (!_visible) return;
    final seconds = _pollFailures == 0
        ? 5
        : (5 * (1 << _pollFailures.clamp(0, 3))).clamp(5, 40);
    _pollTimer = Timer(Duration(seconds: seconds), () async {
      _pollTimer = null;
      try {
        if (_visible) await _loadSession(quiet: true);
      } finally {
        if (mounted) _schedule();
      }
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _pollTimer?.cancel();
    _debounce?.cancel();
    _noticeTimer?.cancel();
    _search.dispose();
    _searchFocus.dispose();
    _detailScroll.dispose();
    _narrowScroll.dispose();
    super.dispose();
  }

  void _error(Object e) {
    if (mounted) setState(() => error = '$e');
  }

  void _notice(String message) {
    if (!mounted) return;
    _noticeTimer?.cancel();
    setState(() => notice = message);
    _noticeTimer = Timer(const Duration(seconds: 4), () {
      if (mounted) setState(() => notice = null);
    });
  }

  Future<void> _loadCatalog() async {
    final seq = ++_catalogSeq;
    setState(() => catalogLoading = true);
    try {
      final d = await api.blueprintCatalog(
          query: _search.text,
          category: category,
          ownership: ownership,
          offset: offset);
      if (!mounted || seq != _catalogSeq) return;
      if (offset > 0 && offset >= d.total) {
        offset = d.total == 0 ? 0 : ((d.total - 1) ~/ 40) * 40;
        await _loadCatalog();
        return;
      }
      setState(() {
        catalog = d;
        catalogLoading = false;
      });
    } catch (e) {
      if (!mounted || seq != _catalogSeq) return;
      setState(() {
        catalogLoading = false;
        error = '$e';
      });
    }
  }

  void _searchChanged(String value) {
    _debounce?.cancel();
    final seq = ++_searchSeq;
    // Invalidate in-flight catalog results immediately.
    ++_catalogSeq;
    setState(() {
      offset = 0;
      suggestions = [];
      suggestionIndex = -1;
    });
    _debounce = Timer(const Duration(milliseconds: 180), () async {
      unawaited(_loadCatalog());
      if (value.trim().isEmpty) return;
      try {
        final d = await api.blueprintCatalog(query: value.trim(), limit: 12);
        if (!mounted || seq != _searchSeq) return;
        if (_searchFocus.hasFocus) {
          setState(() => suggestions = d.items);
        }
      } catch (e) {
        if (seq == _searchSeq) _error(e);
      }
    });
  }

  void _closeSuggestions() {
    ++_searchSeq;
    if (suggestions.isNotEmpty) {
      setState(() {
        suggestions = [];
        suggestionIndex = -1;
      });
    }
  }

  Future<void> _select(String id, {bool scroll = true}) async {
    _closeSuggestions();
    _searchFocus.unfocus();
    setState(() {
      if (selected != id) plan = null;
      selected = id;
      sourceLimit = 20;
      section = 'planner';
      error = null;
    });
    await _loadPlan();
    if (!mounted || selected != id || !scroll) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      if (_detailScroll.hasClients) _detailScroll.jumpTo(0);
      if (_narrowScroll.hasClients) {
        final ctx = _planKey.currentContext;
        if (ctx != null) {
          unawaited(Scrollable.ensureVisible(ctx,
              duration: const Duration(milliseconds: 200)));
        }
      }
    });
  }

  Future<void> _loadPlan() async {
    final id = selected;
    if (id == null) return;
    final seq = ++_planSeq;
    setState(() => planLoading = true);
    try {
      final p = await api.blueprintPlan(id, system: system);
      if (!mounted || seq != _planSeq) return;
      setState(() {
        plan = p;
        planLoading = false;
      });
      unawaited(_loadGuidance(id, seq));
    } catch (e) {
      if (!mounted || seq != _planSeq) return;
      setState(() {
        planLoading = false;
        error = '$e';
      });
    }
  }

  Future<void> _loadGuidance(String id, int seq) async {
    try {
      final g = await api.blueprintGuidance(id, system: system);
      if (!mounted || seq != _planSeq || selected != id) return;
      setState(() => guidance = g);
    } catch (_) {
      if (!mounted || seq != _planSeq) return;
      setState(() => guidance = null);
    }
  }

  void _applySession(BlueprintSession d) {
    if (!mounted) return;
    final previousTarget = session?.target['id'];
    final signature = d.signature;
    final changed = _signature != null && _signature != signature;
    _signature = signature;
    final encoded = jsonEncode(d.data);
    if (_lastSessionJson != encoded) {
      _lastSessionJson = encoded;
      setState(() => session = d);
      if (previousTarget != d.target['id'] &&
          d.target['id'] != null &&
          selected == null) {
        unawaited(_select('${d.target['id']}', scroll: false));
      }
    }
    if (changed) _pendingLiveChange = true;
    if (_pendingLiveChange && !mutating) {
      _pendingLiveChange = false;
      unawaited(_loadCatalog());
      unawaited(_loadPlan());
      if (section == 'reputation') unawaited(_loadReputation());
      if (section == 'history') unawaited(_loadHistory());
    }
  }

  Future<void> _loadSession({bool quiet = false}) async {
    if (quiet && (_polling || mutating)) return;
    final seq = ++_sessionSeq;
    _polling = true;
    try {
      final d = await api.blueprintSession();
      if (!mounted || seq != _sessionSeq) return;
      final recovered = _pollFailures > 0;
      _pollFailures = 0;
      _applySession(d);
      if (recovered && catalog == null) unawaited(_loadCatalog());
    } catch (e) {
      if (!mounted || seq != _sessionSeq) return;
      _pollFailures++;
      if (!quiet) _error(e);
    } finally {
      if (seq == _sessionSeq) _polling = false;
    }
  }

  Future<void> _loadReputation() async {
    final seq = ++_repSeq;
    setState(() => repLoading = true);
    try {
      final d = await api.blueprintReputation();
      if (!mounted || seq != _repSeq) return;
      setState(() {
        reputation = d;
        repLoading = false;
      });
    } catch (e) {
      if (!mounted || seq != _repSeq) return;
      setState(() => repLoading = false);
      _error(e);
    }
  }

  Future<void> _loadHistory() async {
    final seq = ++_historySeq;
    setState(() => historyLoading = true);
    try {
      final d = await api.blueprintHistory(limit: 150);
      if (!mounted || seq != _historySeq) return;
      setState(() {
        history = d;
        historyLoading = false;
      });
    } catch (e) {
      if (!mounted || seq != _historySeq) return;
      setState(() => historyLoading = false);
      _error(e);
    }
  }

  void _showSection(String value) {
    _closeSuggestions();
    setState(() => section = value);
    if (value == 'reputation') unawaited(_loadReputation());
    if (value == 'history') unawaited(_loadHistory());
  }

  Future<void> _reloadAll() async {
    await Future.wait([
      _loadCatalog(),
      _loadPlan(),
      _loadSession(),
      if (section == 'reputation') _loadReputation(),
      if (section == 'history') _loadHistory(),
    ]);
  }

  Future<void> _mutate(String action, Future<void> Function() run,
      {String? success, bool reload = true}) async {
    if (mutating) return;
    setState(() {
      mutating = true;
      busyAction = action;
      error = null;
    });
    // Discard session polls that started before this change.
    ++_sessionSeq;
    _polling = false;
    try {
      await run();
      if (!mounted) return;
      if (reload) await _reloadAll();
      if (success != null) _notice(success);
    } catch (e) {
      if (mounted) {
        _error(e);
        if (reload) await _reloadAll();
      }
    } finally {
      if (mounted) {
        setState(() {
          mutating = false;
          busyAction = null;
        });
      }
    }
  }

  void _setOwned(String id, bool owned) {
    unawaited(_mutate('owned', () async {
      await api.setBlueprintOwned(id, owned);
    }));
  }

  Future<void> _sync() => _mutate('sync', () async {
        final d = await api.syncBlueprintLogs();
        if (mounted) _applySession(d);
      }, success: 'Game logs synchronized');

  Future<void> _refreshCatalog() => _mutate('refresh', () async {
        final d = await api.refreshBlueprintCatalog();
        if (d['refreshed'] != true) {
          throw BlueprintApiException(
              'Refresh failed; continuing with the cached catalog. ${d['error'] ?? ''}');
        }
      }, success: 'SCMDB catalog refreshed');

  Future<void> _track(String? id) => _mutate('track', () async {
        await api.trackBlueprint(id, includeCurrentGameSession: true);
        await _loadSession();
      },
          success: id == null
              ? 'Stopped tracking blueprint'
              : 'Now tracking this blueprint',
          reload: false);

  void updateView(VoidCallback fn) => setState(fn);

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(builder: (context, c) {
      final wide = c.maxWidth >= 900;
      if (!wide) {
        return SingleChildScrollView(
          key: const ValueKey('bp-narrow'),
          controller: _narrowScroll,
          padding: const EdgeInsets.only(bottom: 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _top(),
              const SizedBox(height: 10),
              if (section == 'planner') ...[
                _catalogPanel(bounded: false),
                const SizedBox(height: 10),
                KeyedSubtree(key: _planKey, child: _planView()),
                const SizedBox(height: 10),
                _sessionPanel(),
              ] else if (section == 'reputation')
                _reputationView()
              else
                _historyView(),
              _footer(),
            ],
          ),
        );
      }
      return Column(
        key: const ValueKey('bp-wide'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          ConstrainedBox(
            constraints: BoxConstraints(maxHeight: c.maxHeight * .65),
            child: SingleChildScrollView(child: _top()),
          ),
          const SizedBox(height: 10),
          Expanded(
            child: section == 'planner'
                ? Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      SizedBox(
                        width: c.maxWidth >= 1400 ? 390 : 330,
                        child: ListView(
                          padding: EdgeInsets.zero,
                          children: [
                            _catalogPanel(bounded: true),
                            const SizedBox(height: 10),
                            _sessionPanel(),
                          ],
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: SingleChildScrollView(
                          controller: _detailScroll,
                          padding: const EdgeInsets.only(bottom: 16),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              KeyedSubtree(key: _planKey, child: _planView()),
                              _footer(),
                            ],
                          ),
                        ),
                      ),
                    ],
                  )
                : SingleChildScrollView(
                    padding: const EdgeInsets.only(bottom: 16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (section == 'reputation')
                          _reputationView()
                        else
                          _historyView(),
                        _footer(),
                      ],
                    ),
                  ),
          ),
        ],
      );
    });
  }

  Widget _top() {
    final s = session?.session ?? <String, dynamic>{};
    final target = session?.target ?? <String, dynamic>{};
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 16,
          runSpacing: 8,
          children: [
            Row(mainAxisSize: MainAxisSize.min, children: [
              Container(
                width: 38,
                height: 38,
                decoration: const ShapeDecoration(
                  color: Color(0xFF102D39),
                  shape: BeveledRectangleBorder(
                      borderRadius: BorderRadius.all(Radius.circular(8))),
                ),
                child: const Icon(Icons.architecture,
                    color: MongrelTheme.accent, size: 23),
              ),
              const SizedBox(width: 10),
              Flexible(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('BLUEPRINT FARMER',
                        style: MongrelTheme.monoStyle(
                            size: 19,
                            color: MongrelTheme.textPrimary,
                            weight: FontWeight.w700,
                            spacing: 1.5)),
                    const SizedBox(height: 4),
                    _muted(
                        'Find the missions that award a blueprint and the shortest way to unlock them.'),
                  ],
                ),
              ),
            ]),
            Wrap(spacing: 8, runSpacing: 6, children: [
              _button(busyAction == 'sync' ? 'SYNCING…' : 'SYNC GAME.LOG',
                  Icons.sync, mutating ? null : _sync,
                  key: const ValueKey('bp-sync')),
              _button(
                  busyAction == 'refresh' ? 'REFRESHING…' : 'REFRESH SCMDB',
                  Icons.cloud_download_outlined,
                  mutating ? null : _refreshCatalog,
                  key: const ValueKey('bp-refresh')),
            ]),
          ],
        ),
        const SizedBox(height: 12),
        LayoutBuilder(builder: (context, c) {
          final search = _searchBox();
          final tabs = _sectionTabs();
          if (c.maxWidth >= 1100) {
            return Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
              Expanded(child: search),
              const SizedBox(width: 16),
              tabs,
            ]);
          }
          return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                search,
                const SizedBox(height: 8),
                Align(alignment: Alignment.centerLeft, child: tabs),
              ]);
        }),
        if (suggestions.isNotEmpty)
          TextFieldTapRegion(
              child: Container(
            margin: const EdgeInsets.only(top: 4),
            constraints: const BoxConstraints(maxHeight: 220),
            decoration: BoxDecoration(
              color: MongrelTheme.panel,
              border: Border.all(color: MongrelTheme.accentDim),
            ),
            child: ListView(
              shrinkWrap: true,
              padding: EdgeInsets.zero,
              children: [
                for (var i = 0; i < suggestions.length; i++)
                  InkWell(
                    onTap: () => _select('${suggestions[i]['id']}'),
                    child: Container(
                      color: i == suggestionIndex
                          ? MongrelTheme.accent.withValues(alpha: .12)
                          : null,
                      padding: const EdgeInsets.symmetric(
                          horizontal: 12, vertical: 9),
                      child: Row(children: [
                        Expanded(child: _primary('${suggestions[i]['name']}')),
                        const SizedBox(width: 8),
                        _muted(
                            '${suggestions[i]['owned'] == true ? 'Owned · ' : ''}${suggestions[i]['source_count'] ?? 0} missions'),
                      ]),
                    ),
                  ),
              ],
            ),
          )),
        if (error != null)
          _banner(error!, MongrelTheme.statusCrit,
              onClose: () => setState(() => error = null),
              action: TextButton(
                  onPressed: () {
                    setState(() => error = null);
                    unawaited(_reloadAll());
                  },
                  child: const Text('RETRY'))),
        if (notice != null)
          _banner(notice!, MongrelTheme.accent,
              onClose: () => setState(() => notice = null)),
        if (s['target_received'] == true && s['target_drop'] != null)
          _banner(
              'Blueprint received: ${target['name']} — ${bpDate(bpMap(s['target_drop'])['time'])}',
              MongrelTheme.statusOk),
      ],
    );
  }

  Widget _searchBox() => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text('I want to farm the blueprint for...',
              style: MongrelTheme.monoStyle(
                  size: 11, color: MongrelTheme.accent, spacing: .4)),
          const SizedBox(height: 5),
          Focus(
            canRequestFocus: false,
            onKeyEvent: (node, event) {
              if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
                return KeyEventResult.ignored;
              }
              if (event.logicalKey == LogicalKeyboardKey.escape) {
                _closeSuggestions();
                return KeyEventResult.handled;
              }
              if (suggestions.isEmpty) return KeyEventResult.ignored;
              if (event.logicalKey == LogicalKeyboardKey.arrowDown) {
                setState(() => suggestionIndex =
                    (suggestionIndex + 1) % suggestions.length);
                return KeyEventResult.handled;
              }
              if (event.logicalKey == LogicalKeyboardKey.arrowUp) {
                setState(() => suggestionIndex = suggestionIndex <= 0
                    ? suggestions.length - 1
                    : suggestionIndex - 1);
                return KeyEventResult.handled;
              }
              return KeyEventResult.ignored;
            },
            child: TextField(
              key: const ValueKey('bp-search'),
              controller: _search,
              focusNode: _searchFocus,
              onChanged: _searchChanged,
              onSubmitted: (_) {
                if (_search.text.trim().isEmpty) return;
                final items = suggestions.isNotEmpty
                    ? suggestions
                    : (catalog?.items ?? <BpMap>[]);
                if (items.isEmpty) return;
                final i = suggestions.isNotEmpty && suggestionIndex >= 0
                    ? suggestionIndex
                    : 0;
                unawaited(_select('${items[i]['id']}'));
              },
              onTapOutside: (_) => _closeSuggestions(),
              style: const TextStyle(
                  color: MongrelTheme.textPrimary, fontSize: 14),
              decoration:
                  _input('Search weapons, armor, ship components…').copyWith(
                prefixIcon: const Icon(Icons.search,
                    size: 19, color: MongrelTheme.accent),
                suffixIcon: _search.text.isEmpty
                    ? null
                    : IconButton(
                        tooltip: 'Clear search',
                        icon: const Icon(Icons.close, size: 17),
                        onPressed: () {
                          _search.clear();
                          _searchChanged('');
                        }),
              ),
            ),
          ),
        ],
      );

  Widget _sectionTabs() => Wrap(spacing: 5, runSpacing: 5, children: [
        for (final t in const {
          'planner': 'PLANNER',
          'reputation': 'FACTION REPUTATION',
          'history': 'MISSION HISTORY',
        }.entries)
          _choice(t.value, section == t.key, () => _showSection(t.key),
              key: ValueKey('bp-section-${t.key}')),
      ]);

  Widget _catalogPanel({required bool bounded}) {
    final c = catalog;
    final items = c?.items ?? <BpMap>[];
    final categories = <String>{...?c?.categories};
    if (category.isNotEmpty) categories.add(category);
    final rows = <Widget>[
      for (final b in items) _catalogRow(b),
    ];
    Widget list;
    if (c == null) {
      list = Padding(
        padding: const EdgeInsets.all(20),
        child: Center(
            child: _muted(catalogLoading
                ? 'Loading catalog…'
                : 'Catalog unavailable. Retry to reconnect.')),
      );
    } else if (items.isEmpty) {
      list = Padding(
          padding: const EdgeInsets.all(20),
          child: _muted('No matching blueprints.'));
    } else if (bounded) {
      list = ConstrainedBox(
        constraints: const BoxConstraints(maxHeight: 570),
        child: ListView.builder(
          key: const ValueKey('bp-catalog-list'),
          shrinkWrap: true,
          padding: EdgeInsets.zero,
          itemCount: items.length,
          itemBuilder: (_, i) => _catalogRow(items[i]),
        ),
      );
    } else {
      list = ConstrainedBox(
        constraints: const BoxConstraints(maxHeight: 320),
        child: ListView(
          shrinkWrap: true,
          padding: EdgeInsets.zero,
          children: rows,
        ),
      );
    }
    return CockpitPanel(
      title: 'Blueprint catalog',
      shrinkWrap: true,
      status: c == null
          ? null
          : '${c.ownedCount} / ${bpMap(c.metadata['counts'])['blueprints'] ?? c.total} OWNED',
      padding: const EdgeInsets.all(10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(children: [
            Expanded(
              child: _dropdown(
                value: category,
                items: {
                  '': 'All categories',
                  for (final x in categories) x: x,
                },
                onChanged: (v) {
                  setState(() {
                    category = v;
                    offset = 0;
                  });
                  unawaited(_loadCatalog());
                },
                key: const ValueKey('bp-category'),
              ),
            ),
            const SizedBox(width: 6),
            Expanded(
              child: _dropdown(
                value: ownership,
                items: const {
                  '': 'All blueprints',
                  'farmable': 'Missing, with missions',
                  'missing': 'Missing',
                  'owned': 'Owned',
                },
                onChanged: (v) {
                  setState(() {
                    ownership = v;
                    offset = 0;
                  });
                  unawaited(_loadCatalog());
                },
                key: const ValueKey('bp-ownership'),
              ),
            ),
          ]),
          SizedBox(
            height: 3,
            child: catalogLoading
                ? const LinearProgressIndicator(
                    minHeight: 2, color: MongrelTheme.accent)
                : null,
          ),
          list,
          const SizedBox(height: 6),
          Row(children: [
            IconButton(
              tooltip: 'Previous page',
              key: const ValueKey('bp-prev'),
              onPressed: c == null || c.offset == 0 || catalogLoading
                  ? null
                  : () {
                      offset = (c.offset - 40).clamp(0, c.total);
                      unawaited(_loadCatalog());
                    },
              icon: const Icon(Icons.chevron_left),
            ),
            Expanded(
              child: Center(
                child: _muted(c == null || c.total == 0
                    ? '0'
                    : '${c.offset + 1}–${(c.offset + c.limit).clamp(0, c.total)} of ${c.total}'),
              ),
            ),
            IconButton(
              tooltip: 'Next page',
              key: const ValueKey('bp-next'),
              onPressed:
                  c == null || c.offset + c.limit >= c.total || catalogLoading
                      ? null
                      : () {
                          offset = c.offset + c.limit;
                          unawaited(_loadCatalog());
                        },
              icon: const Icon(Icons.chevron_right),
            ),
          ]),
        ],
      ),
    );
  }

  Widget _catalogRow(BpMap b) {
    final id = '${b['id']}';
    final active = selected == id;
    final owned = b['owned'] == true;
    final count = bpInt(b['source_count']);
    return Container(
      margin: const EdgeInsets.only(bottom: 4),
      decoration: BoxDecoration(
        color: active
            ? MongrelTheme.accent.withValues(alpha: .12)
            : const Color(0xFF061017),
        border: Border(
            left: BorderSide(
                color: active ? MongrelTheme.accent : Colors.transparent,
                width: 2)),
      ),
      child: Row(children: [
        Tooltip(
          message: owned ? 'Mark as missing' : 'Mark as owned',
          child: Checkbox(
            key: ValueKey('bp-owned-$id'),
            value: owned,
            visualDensity: VisualDensity.compact,
            onChanged: mutating ? null : (v) => _setOwned(id, v ?? false),
          ),
        ),
        Expanded(
          child: InkWell(
            key: ValueKey('bp-pick-$id'),
            onTap: () => _select(id),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(2, 9, 8, 9),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(bpText(b['name']),
                      style: TextStyle(
                          color: active
                              ? MongrelTheme.accent
                              : MongrelTheme.textPrimary,
                          fontSize: 13,
                          fontWeight:
                              active ? FontWeight.w700 : FontWeight.w500)),
                  const SizedBox(height: 5),
                  Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      _muted(
                          '${bpText(b['category'])} · $count mission${count == 1 ? '' : 's'}'),
                      HudPill(owned ? 'OWNED' : 'MISSING',
                          color: owned
                              ? MongrelTheme.statusOk
                              : MongrelTheme.textSecondary),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      ]),
    );
  }

  Widget _sessionPanel() {
    final d = session;
    if (d == null) {
      return _panel(
          'Live farming session', _muted('Waiting for farming session data…'));
    }
    final s = d.session, sync = d.sync;
    final target = d.target;
    final drops = bpList(s['drops']);
    final completed = bpList(s['completed']);
    final active = bpList(s['active']);
    final h = bpMap(sync['history']);
    final watcher = sync['watcher'];
    final watcherOnline = watcher != null && watcher != false;
    return CockpitPanel(
      title: 'Live farming session',
      shrinkWrap: true,
      accentColor: MongrelTheme.statusOk,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(children: [
            Icon(Icons.circle,
                size: 7,
                color: _pollFailures > 0
                    ? MongrelTheme.statusWarn
                    : MongrelTheme.statusOk),
            const SizedBox(width: 6),
            Expanded(
                child: _muted(_pollFailures > 0
                    ? 'Connection lost — retrying'
                    : watcherOnline
                        ? 'SCMDB watcher online'
                        : 'Reading Game.log')),
          ]),
          const SizedBox(height: 10),
          if (target.isNotEmpty)
            InkWell(
              onTap: () => _select('${target['id']}'),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('TRACKED TARGET',
                      style: MongrelTheme.monoStyle(size: 9)),
                  const SizedBox(height: 4),
                  Text(bpText(target['name']),
                      style: const TextStyle(
                          color: MongrelTheme.accent,
                          fontSize: 15,
                          fontWeight: FontWeight.w600)),
                ],
              ),
            )
          else
            _muted('Select a blueprint and choose “Track this blueprint”.'),
          const SizedBox(height: 10),
          Wrap(spacing: 6, runSpacing: 6, children: [
            _metric(bpNum(s['target_runs'] ?? 0), 'Target runs'),
            _metric(bpNum(s['completed_runs'] ?? 0), 'All runs'),
            _metric('${drops.length}', 'Blueprints received'),
          ]),
          if (s['target_received'] == true) ...[
            const SizedBox(height: 10),
            const Text('Target blueprint received!',
                style: TextStyle(
                    color: MongrelTheme.statusOk, fontWeight: FontWeight.w700)),
          ],
          if (active.isNotEmpty) ...[
            const SizedBox(height: 12),
            _primary('Active contracts'),
            for (final a in active)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    _muted(bpText(a['title'])),
                    if (a['target_source'] == true)
                      const HudPill('TARGET', color: MongrelTheme.statusOk),
                  ],
                ),
              ),
          ],
          if (completed.isNotEmpty || drops.isNotEmpty)
            _Disclosure(
              key: const ValueKey('bp-session-activity'),
              title: 'Session activity',
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (final x in drops)
                    _line(
                        'Blueprint: ${bpText(x['name'])} · ${bpDate(x['time'])}',
                        color: MongrelTheme.statusOk),
                  for (final x in completed)
                    _line('${bpText(x['title'])} · ${bpDate(x['ended'])}'),
                ],
              ),
            ),
          const SizedBox(height: 10),
          Wrap(spacing: 6, runSpacing: 6, children: [
            _button(
                'RESET COUNTER',
                Icons.restart_alt,
                mutating
                    ? null
                    : () => _mutate('reset-session', () async {
                          await api.resetBlueprintSession();
                          await _loadSession();
                        }, reload: false)),
            if (target.isNotEmpty)
              _button('STOP TRACKING', Icons.stop_circle_outlined,
                  mutating ? null : () => _track(null)),
          ]),
          const SizedBox(height: 10),
          _muted((h['running'] == true
                  ? 'Importing log history: ${h['done']} / ${h['total']} files'
                  : '${bpNum(sync['game_files'])} game logs and ${bpNum(sync['watcher_files'])} watcher logs read') +
              (sync['game_log_available'] == true
                  ? ''
                  : ' · Game.log not found')),
          if (bpMap(s['location']).isNotEmpty) ...[
            const SizedBox(height: 4),
            _muted(
                'Last logged location: ${bpText(bpMap(s['location'])['location'])}'),
          ],
        ],
      ),
    );
  }

  Widget _reputationView() {
    final q = repSearch.toLowerCase();
    final items = reputation
        .where((r) => bpText(r['label']).toLowerCase().contains(q))
        .toList();
    return _panel(
      'Faction reputation',
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _muted(
              "Star Citizen's log does not report your exact reputation. Inferred ranks are lower bounds based on contracts you accepted or completed yourself; shared contracts are excluded. Set a rank to override the inference. Selecting a rank estimates progress from the beginning of that rank; enter an exact value for a closer estimate."),
          const SizedBox(height: 12),
          TextField(
            key: const ValueKey('bp-rep-search'),
            onChanged: (v) => setState(() => repSearch = v),
            style: const TextStyle(color: MongrelTheme.textPrimary),
            decoration: _input('Filter factions…')
                .copyWith(prefixIcon: const Icon(Icons.search, size: 18)),
          ),
          const SizedBox(height: 12),
          if (repLoading && reputation.isEmpty)
            _muted('Loading faction reputation…')
          else if (items.isEmpty)
            _muted('No matching factions.')
          else
            _repGrid(items, 'all'),
        ],
      ),
    );
  }

  Widget _repGrid(List<BpMap> items, String prefix) =>
      LayoutBuilder(builder: (context, c) {
        final columns = c.maxWidth >= 1200
            ? 3
            : c.maxWidth >= 620
                ? 2
                : 1;
        final width = (c.maxWidth - (columns - 1) * 10) / columns;
        return Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            for (final r in items)
              SizedBox(
                width: width,
                child: _ReputationCard(
                  key: ValueKey('$prefix-rep-${r['id']}'),
                  rep: r,
                  parent: this,
                ),
              ),
          ],
        );
      });

  Widget _historyView() {
    final h = history;
    final items = bpList(h?['items']);
    return _panel(
      'Mission history',
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (h == null)
            _muted(historyLoading
                ? 'Loading mission history…'
                : 'Mission history unavailable.')
          else ...[
            _muted(
                '${bpNum(h['total'])} contracts found in logs. Showing the latest ${items.length}.'),
            const SizedBox(height: 12),
            if (items.isEmpty) _muted('No logged contracts.'),
            for (final r in items)
              Container(
                padding: const EdgeInsets.symmetric(vertical: 10),
                decoration: const BoxDecoration(
                    border: Border(
                        bottom: BorderSide(color: MongrelTheme.panelBorder))),
                child: LayoutBuilder(builder: (context, c) {
                  final result = bpText(r['result'], 'Active / no end logged');
                  final color = result == 'Complete'
                      ? MongrelTheme.statusOk
                      : (result == 'Failed' || result == 'Abandoned')
                          ? MongrelTheme.statusCrit
                          : MongrelTheme.textSecondary;
                  final title = Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _primary(bpText(r['name'])),
                      if (r['shared'] == true) _muted('Shared contract'),
                    ],
                  );
                  final time = _muted(bpDate(bpText(r['ended']).isNotEmpty
                      ? r['ended']
                      : r['accepted']));
                  if (c.maxWidth < 600) {
                    return Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        title,
                        const SizedBox(height: 5),
                        Wrap(spacing: 10, runSpacing: 5, children: [
                          time,
                          _badge(result, color),
                        ]),
                      ],
                    );
                  }
                  return Row(children: [
                    SizedBox(width: 190, child: time),
                    Expanded(child: title),
                    const SizedBox(width: 10),
                    Flexible(
                        flex: 0,
                        child: ConstrainedBox(
                            constraints: const BoxConstraints(maxWidth: 190),
                            child: _badge(result, color))),
                  ]);
                }),
              ),
          ],
        ],
      ),
    );
  }

  Widget _footer() {
    final c = catalog?.metadata;
    if (c == null) return const SizedBox.shrink();
    final counts = bpMap(c['counts']);
    final url = bpText(bpMap(c['source'])['url']);
    return Padding(
      padding: const EdgeInsets.only(top: 12, bottom: 4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _muted(
              'Data: SCMDB public data mirror · ${bpText(c['version'])} · ${bpNum(counts['blueprints'])} blueprints · ${bpNum(counts['missions'])} missions · ${bpNum(counts['factions'])} factions · cached ${bpDate(c['fetched_at'])}. Game logs are read-only.'),
          if (url.isNotEmpty)
            InkWell(
              onTap: () {
                Clipboard.setData(ClipboardData(text: url));
                _notice('SCMDB data source link copied');
              },
              child: Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(url,
                    style: const TextStyle(
                        color: MongrelTheme.accent, fontSize: 11)),
              ),
            ),
        ],
      ),
    );
  }
}
