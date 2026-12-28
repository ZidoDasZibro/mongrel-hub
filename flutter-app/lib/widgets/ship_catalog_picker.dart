import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../services/hub_api.dart';
import '../theme/mongrel_theme.dart';

/// One entry of the hub's full ship hologram catalog (/api/hologram/catalog).
class HologramCatalogShip {
  final String key;
  final String displayName;
  final String manufacturer;
  final bool cached;
  final int? triangles;
  final List<String> aliases;
  final String _search;

  HologramCatalogShip({
    required this.key,
    required this.displayName,
    required this.manufacturer,
    required this.cached,
    this.triangles,
    this.aliases = const [],
  }) : _search = _normalize(
            '$displayName $manufacturer $key ${aliases.join(' ')}');

  static String _normalize(String s) =>
      s.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), ' ').trim();

  /// Every whitespace separated term must appear somewhere in the ship data.
  bool matches(String query) {
    final terms = _normalize(query).split(' ').where((t) => t.isNotEmpty);
    return terms.every(_search.contains);
  }

  factory HologramCatalogShip.fromJson(Map<String, dynamic> j) {
    final key = (j['key'] ?? j['class_name'] ?? '').toString();
    final name = (j['display_name'] ?? j['name'] ?? key).toString();
    return HologramCatalogShip(
      key: key,
      displayName: name,
      manufacturer: (j['manufacturer'] ?? '').toString(),
      cached: j['cached'] == true,
      triangles: j['triangles'] is num ? (j['triangles'] as num).toInt() : null,
      aliases: j['aliases'] is List
          ? (j['aliases'] as List).map((a) => a.toString()).toList()
          : const [],
    );
  }
}

class HologramCatalog {
  final List<HologramCatalogShip> ships;
  final bool fallback;
  final String? error;
  const HologramCatalog(this.ships, {this.fallback = false, this.error});

  int get cachedCount => ships.where((s) => s.cached).length;

  List<String> get manufacturers {
    final set = ships
        .map((s) => s.manufacturer)
        .where((m) => m.isNotEmpty)
        .toSet()
        .toList()
      ..sort((a, b) => a.toLowerCase().compareTo(b.toLowerCase()));
    return set;
  }
}

/// Built-in list used when the hub catalog cannot be reached.
const fallbackHologramShips = <MapEntry<String, String>>[
  MapEntry('MISC_Razor_EX', 'MISC Razor EX'),
  MapEntry('ESPR_Prowler_Utility', 'Esperia Prowler'),
  MapEntry('ANVL_Hornet_F7A_Mk2', 'Anvil Hornet F7A Mk II'),
  MapEntry('DRAK_Cutlass_Black', 'Drake Cutlass Black'),
  MapEntry('RSI_Constellation_Andromeda', 'RSI Constellation Andromeda'),
  MapEntry('ANVL_Arrow', 'Anvil Arrow'),
  MapEntry('ANVL_Vanguard', 'Anvil Vanguard'),
  MapEntry('ANVL_Valkyrie', 'Anvil Valkyrie'),
  MapEntry('DRAK_Caterpillar', 'Drake Caterpillar'),
  MapEntry('MISC_Prospector', 'MISC Prospector'),
  MapEntry('RSI_Polaris', 'RSI Polaris'),
];

HologramCatalog fallbackHologramCatalog([String? error]) => HologramCatalog([
      for (final e in fallbackHologramShips)
        HologramCatalogShip(
          key: e.key,
          displayName: e.value,
          manufacturer: e.value.split(' ').first,
          cached: false,
        ),
    ], fallback: true, error: error);

HologramCatalog parseHologramCatalog(Map<String, dynamic> data) {
  final raw = data['ships'];
  if (data['error'] != null || raw is! List) {
    return fallbackHologramCatalog(data['error']?.toString() ?? 'bad response');
  }
  final ships = <HologramCatalogShip>[];
  for (final item in raw) {
    if (item is Map) {
      final ship = HologramCatalogShip.fromJson(Map<String, dynamic>.from(item));
      if (ship.key.isNotEmpty) ships.add(ship);
    }
  }
  if (ships.isEmpty) return fallbackHologramCatalog('empty catalog');
  ships.sort((a, b) =>
      a.displayName.toLowerCase().compareTo(b.displayName.toLowerCase()));
  return HologramCatalog(ships);
}

/// Shared, short-lived cache so reopening the picker is instant.
class HologramCatalogCache {
  static HologramCatalog? last;
  static DateTime? _at;
  static String? _base;

  static Future<HologramCatalog> load(HubApi? api, {bool force = false}) async {
    final now = DateTime.now();
    final cached = last;
    if (!force &&
        cached != null &&
        !cached.fallback &&
        _base == api?.baseUrl &&
        _at != null &&
        now.difference(_at!) < const Duration(minutes: 10)) {
      return cached;
    }
    if (api == null) return fallbackHologramCatalog('no hub connection');
    Map<String, dynamic> data;
    try {
      data = await api.hologramCatalog();
    } catch (e) {
      data = {'error': e.toString()};
    }
    final result = parseHologramCatalog(data);
    if (!result.fallback) {
      last = result;
      _at = now;
      _base = api.baseUrl;
    }
    return result;
  }
}

/// Result of the picker: null when dismissed, '' for follow live ship,
/// otherwise the catalog key of the chosen ship.
class HologramPick {
  final String key;
  final HologramCatalogShip? ship;
  const HologramPick(this.key, [this.ship]);
}

Future<HologramPick?> showHologramCatalogPicker(
  BuildContext context, {
  required HubApi? api,
  String? current,
}) {
  return showDialog<HologramPick>(
    context: context,
    barrierColor: Colors.black.withValues(alpha: .7),
    builder: (_) => HologramCatalogDialog(api: api, current: current),
  );
}

class HologramCatalogDialog extends StatefulWidget {
  final HubApi? api;
  final String? current;
  const HologramCatalogDialog({super.key, this.api, this.current});

  @override
  State<HologramCatalogDialog> createState() => _HologramCatalogDialogState();
}

class _HologramCatalogDialogState extends State<HologramCatalogDialog> {
  final TextEditingController _search = TextEditingController();
  final FocusNode _searchFocus = FocusNode();
  final ScrollController _scroll = ScrollController();
  HologramCatalog? _catalog;
  bool _loading = true;
  String _manufacturer = '';
  int _highlight = 0;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load({bool force = false}) async {
    setState(() => _loading = true);
    final catalog = await HologramCatalogCache.load(widget.api, force: force);
    if (!mounted) return;
    setState(() {
      _catalog = catalog;
      _loading = false;
      _highlight = 0;
    });
  }

  @override
  void dispose() {
    _search.dispose();
    _searchFocus.dispose();
    _scroll.dispose();
    super.dispose();
  }

  List<HologramCatalogShip> get _visible {
    final ships = _catalog?.ships ?? const <HologramCatalogShip>[];
    return ships
        .where((s) =>
            (_manufacturer.isEmpty || s.manufacturer == _manufacturer) &&
            s.matches(_search.text))
        .toList();
  }

  void _choose(HologramCatalogShip ship) =>
      Navigator.of(context).pop(HologramPick(ship.key, ship));

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
      return KeyEventResult.ignored;
    }
    final visible = _visible;
    if (event.logicalKey == LogicalKeyboardKey.arrowDown ||
        event.logicalKey == LogicalKeyboardKey.arrowUp) {
      if (visible.isEmpty) return KeyEventResult.handled;
      final delta =
          event.logicalKey == LogicalKeyboardKey.arrowDown ? 1 : -1;
      setState(() =>
          _highlight = (_highlight + delta).clamp(0, visible.length - 1));
      if (_scroll.hasClients) {
        final target = (_highlight * _rowHeight - 80)
            .clamp(0.0, _scroll.position.maxScrollExtent);
        _scroll.jumpTo(target);
      }
      return KeyEventResult.handled;
    }
    if (event.logicalKey == LogicalKeyboardKey.enter ||
        event.logicalKey == LogicalKeyboardKey.numpadEnter) {
      if (visible.isNotEmpty) {
        _choose(visible[_highlight.clamp(0, visible.length - 1)]);
      }
      return KeyEventResult.handled;
    }
    return KeyEventResult.ignored;
  }

  static const double _rowHeight = 40;

  @override
  Widget build(BuildContext context) {
    final catalog = _catalog;
    final visible = _visible;
    final size = MediaQuery.sizeOf(context);
    final width = size.width < 560 ? size.width - 24 : 520.0;
    final height = (size.height - 48).clamp(280.0, 680.0);
    const mono = MongrelTheme.monoStyle;
    return Dialog(
      backgroundColor: MongrelTheme.panel,
      insetPadding: const EdgeInsets.all(12),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.zero,
        side: BorderSide(color: MongrelTheme.accent.withValues(alpha: .35)),
      ),
      child: SizedBox(
        width: width,
        height: height,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(14, 12, 6, 6),
              child: Row(children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('SHIP HOLOGRAM CATALOG',
                          style: mono(
                              size: 13,
                              color: MongrelTheme.textPrimary,
                              spacing: 1.6)),
                      const SizedBox(height: 3),
                      Text(
                        _loading && catalog == null
                            ? 'LOADING CATALOG…'
                            : catalog == null
                                ? ''
                                : catalog.fallback
                                    ? 'HUB CATALOG UNREACHABLE · SHOWING ${catalog.ships.length} BUILT-IN SHIPS'
                                    : '${catalog.ships.length} SHIPS · ${catalog.cachedCount} MODELS CACHED',
                        key: const ValueKey('catalog-status'),
                        style: mono(
                            size: 9,
                            color: catalog?.fallback == true
                                ? MongrelTheme.statusWarn
                                : MongrelTheme.accent),
                      ),
                    ],
                  ),
                ),
                if (catalog?.fallback == true)
                  IconButton(
                    tooltip: 'Retry loading catalog',
                    icon: const Icon(Icons.refresh,
                        size: 18, color: MongrelTheme.statusWarn),
                    onPressed: () => _load(force: true),
                  ),
                IconButton(
                  tooltip: 'Close',
                  icon: const Icon(Icons.close,
                      size: 18, color: MongrelTheme.textSecondary),
                  onPressed: () => Navigator.of(context).pop(),
                ),
              ]),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14),
              child: Focus(
                onKeyEvent: _onKey,
                child: TextField(
                  key: const ValueKey('catalog-search'),
                  controller: _search,
                  focusNode: _searchFocus,
                  autofocus: true,
                  style: mono(size: 12, color: MongrelTheme.textPrimary),
                  cursorColor: MongrelTheme.accent,
                  decoration: InputDecoration(
                    isDense: true,
                    hintText: 'Search ship, manufacturer or class name…',
                    hintStyle: mono(size: 11),
                    prefixIcon: const Icon(Icons.search,
                        size: 18, color: MongrelTheme.textSecondary),
                    suffixIcon: _search.text.isEmpty
                        ? null
                        : IconButton(
                            tooltip: 'Clear search',
                            icon: const Icon(Icons.clear,
                                size: 16, color: MongrelTheme.textSecondary),
                            onPressed: () => setState(() {
                              _search.clear();
                              _highlight = 0;
                            }),
                          ),
                    filled: true,
                    fillColor: MongrelTheme.background,
                    enabledBorder: const OutlineInputBorder(
                        borderRadius: BorderRadius.zero,
                        borderSide:
                            BorderSide(color: MongrelTheme.panelBorder)),
                    focusedBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.zero,
                        borderSide: BorderSide(
                            color:
                                MongrelTheme.accent.withValues(alpha: .6))),
                  ),
                  onChanged: (_) => setState(() => _highlight = 0),
                ),
              ),
            ),
            if (catalog != null && catalog.manufacturers.length > 1)
              SizedBox(
                height: 38,
                child: ListView(
                  scrollDirection: Axis.horizontal,
                  padding:
                      const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                  children: [
                    for (final maker in ['', ...catalog.manufacturers])
                      Padding(
                        padding: const EdgeInsets.only(right: 6),
                        child: _chip(
                          maker.isEmpty ? 'ALL' : maker.toUpperCase(),
                          _manufacturer == maker,
                          () => setState(() {
                            _manufacturer = maker;
                            _highlight = 0;
                          }),
                        ),
                      ),
                  ],
                ),
              ),
            const Divider(height: 1, color: MongrelTheme.panelBorder),
            _liveRow(),
            const Divider(height: 1, color: MongrelTheme.panelBorder),
            Expanded(
              child: _loading && catalog == null
                  ? const Center(
                      child: SizedBox(
                          width: 22,
                          height: 22,
                          child: CircularProgressIndicator(strokeWidth: 2)))
                  : visible.isEmpty
                      ? Center(
                          child: Text('NO SHIPS MATCH YOUR SEARCH',
                              style: mono(size: 11)))
                      : Scrollbar(
                          controller: _scroll,
                          child: ListView.builder(
                            controller: _scroll,
                            itemExtent: _rowHeight,
                            itemCount: visible.length,
                            itemBuilder: (context, i) =>
                                _shipRow(visible[i], i == _highlight),
                          ),
                        ),
            ),
            const Divider(height: 1, color: MongrelTheme.panelBorder),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
              child: Text(
                  '${visible.length} SHOWN  ·  ↑↓ SELECT  ·  ENTER PREVIEW  ·  ESC CLOSE',
                  style: mono(size: 8, spacing: .6)),
            ),
          ],
        ),
      ),
    );
  }

  Widget _chip(String label, bool active, VoidCallback onTap) => InkWell(
        onTap: onTap,
        child: Container(
          alignment: Alignment.center,
          padding: const EdgeInsets.symmetric(horizontal: 8),
          decoration: BoxDecoration(
            color: active
                ? MongrelTheme.accent.withValues(alpha: .14)
                : Colors.transparent,
            border: Border.all(
                color: active
                    ? MongrelTheme.accent.withValues(alpha: .6)
                    : MongrelTheme.panelBorder),
          ),
          child: Text(label,
              style: MongrelTheme.monoStyle(
                  size: 9,
                  color: active
                      ? MongrelTheme.accent
                      : MongrelTheme.textSecondary)),
        ),
      );

  Widget _liveRow() {
    final active = widget.current == null;
    return InkWell(
      key: const ValueKey('catalog-follow-live'),
      onTap: () => Navigator.of(context).pop(const HologramPick('')),
      child: Container(
        height: 40,
        padding: const EdgeInsets.symmetric(horizontal: 14),
        color: active ? MongrelTheme.accent.withValues(alpha: .08) : null,
        child: Row(children: [
          Icon(Icons.sensors,
              size: 16,
              color:
                  active ? MongrelTheme.accent : MongrelTheme.textSecondary),
          const SizedBox(width: 10),
          Expanded(
            child: Text('FOLLOW LIVE SHIP',
                style: MongrelTheme.monoStyle(
                    size: 11,
                    color: active
                        ? MongrelTheme.accent
                        : MongrelTheme.textPrimary,
                    spacing: 1.2)),
          ),
          if (active)
            Text('ACTIVE',
                style: MongrelTheme.monoStyle(
                    size: 8, color: MongrelTheme.accent)),
        ]),
      ),
    );
  }

  Widget _shipRow(HologramCatalogShip ship, bool highlighted) {
    final active = widget.current != null &&
        widget.current!.toLowerCase() == ship.key.toLowerCase();
    return InkWell(
      key: ValueKey('catalog-ship-${ship.key}'),
      onTap: () => _choose(ship),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14),
        decoration: BoxDecoration(
          color: active
              ? MongrelTheme.statusWarn.withValues(alpha: .08)
              : highlighted
                  ? MongrelTheme.accent.withValues(alpha: .05)
                  : null,
          border: Border(
              left: BorderSide(
                  width: 2,
                  color: highlighted
                      ? MongrelTheme.accent.withValues(alpha: .7)
                      : Colors.transparent)),
        ),
        child: Row(children: [
          Expanded(
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(ship.displayName,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                        color: active
                            ? MongrelTheme.statusWarn
                            : MongrelTheme.textPrimary,
                        fontSize: 13)),
                Text(
                    [
                      if (ship.manufacturer.isNotEmpty)
                        ship.manufacturer.toUpperCase(),
                      ship.key.toUpperCase(),
                    ].join('  ·  '),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: MongrelTheme.monoStyle(size: 8, spacing: .5)),
              ],
            ),
          ),
          const SizedBox(width: 8),
          if (active)
            Text('PREVIEWING',
                style: MongrelTheme.monoStyle(
                    size: 8, color: MongrelTheme.statusWarn))
          else if (!_catalog!.fallback)
            Text(ship.cached ? 'CACHED' : 'NOT CACHED',
                style: MongrelTheme.monoStyle(
                    size: 8,
                    color: ship.cached
                        ? MongrelTheme.statusOk
                        : MongrelTheme.textSecondary)),
        ]),
      ),
    );
  }
}
